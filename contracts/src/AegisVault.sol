// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {IERC20} from "@openzeppelin/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/token/ERC20/utils/SafeERC20.sol";
import {ReentrancyGuard} from "@openzeppelin/utils/ReentrancyGuard.sol";
import {Ownable} from "@openzeppelin/access/Ownable.sol";
import {Math} from "@openzeppelin/utils/math/Math.sol";
import {IUniswapV3Pool} from "./interfaces/IUniswapV3Pool.sol";
import {ISwapRouter02} from "./interfaces/ISwapRouter02.sol";

/// @title AegisVault
/// @notice Guarded trading vault for the HSK Chain Horizon Hackathon (Track 1: AI Agent Trading).
/// @dev The vault holds WHSK/USDT and lets ONE authorized agent execute swaps on HSKSwap
///      (a Uniswap V3 fork) — but every trade must pass hard on-chain risk rules:
///      allowlisted pool + tokens, max trade size, cooldown, daily trade cap,
///      spot-price slippage bound, and a drawdown circuit breaker.
///      The owner (human) funds/withdraws, pauses, tunes params and can revoke the agent.
///      No funds ever leave the vault except to the owner or via a guarded swap.
contract AegisVault is Ownable, ReentrancyGuard {
    using SafeERC20 for IERC20;
    using Math for uint256;

    ISwapRouter02 public immutable router;
    IUniswapV3Pool public immutable pool;
    IERC20 public immutable token0; // USDT (testnet)
    IERC20 public immutable token1; // WHSK (testnet)
    uint24 public immutable poolFee;

    address public agent;
    bool public paused;

    // ---- Risk params (owner-tunable) ----
    uint256 public maxTradeBps = 1000; // 10% of input-token balance per trade
    uint256 public cooldownSeconds = 60;
    uint256 public maxTradesPerDay = 24;
    uint256 public maxSlippageBps = 500; // 5% vs spot-implied output
    uint256 public maxDrawdownBps = 1000; // 10% from peak value -> halt

    // ---- Risk state ----
    uint256 public lastTradeAt;
    uint256 public tradesToday;
    uint256 public dayStart; // UTC day number of `tradesToday`
    uint256 public peakValue; // peak vault value, denominated in token0 (USDT), 18 decimals

    event TradeExecuted(
        address indexed tokenIn,
        address indexed tokenOut,
        uint256 amountIn,
        uint256 amountOut,
        uint256 valueAfter
    );
    event AgentSet(address indexed agent);
    event Paused(bool paused);
    event ParamsUpdated(string param, uint256 value);
    event PeakReset(uint256 peakValue);
    event CircuitBreakerTripped(uint256 value, uint256 peakValue);

    error NotAgent();
    error IsPaused();
    error BadToken();
    error ZeroAmount();
    error TradeTooBig();
    error CooldownActive();
    error DailyTradeCap();
    error SlippageTooHigh();
    error DrawdownHalted();

    constructor(address _router, address _pool, address _owner) Ownable(_owner) {
        router = ISwapRouter02(_router);
        pool = IUniswapV3Pool(_pool);
        token0 = IERC20(pool.token0());
        token1 = IERC20(pool.token1());
        poolFee = pool.fee();
    }

    // ============================ Owner functions ============================

    function setAgent(address _agent) external onlyOwner {
        agent = _agent;
        emit AgentSet(_agent);
    }

    function setPaused(bool _paused) external onlyOwner {
        paused = _paused;
        emit Paused(_paused);
    }

    function setMaxTradeBps(uint256 v) external onlyOwner {
        require(v > 0 && v <= 10_000, "bps");
        maxTradeBps = v;
        emit ParamsUpdated("maxTradeBps", v);
    }

    function setCooldownSeconds(uint256 v) external onlyOwner {
        cooldownSeconds = v;
        emit ParamsUpdated("cooldownSeconds", v);
    }

    function setMaxTradesPerDay(uint256 v) external onlyOwner {
        maxTradesPerDay = v;
        emit ParamsUpdated("maxTradesPerDay", v);
    }

    function setMaxSlippageBps(uint256 v) external onlyOwner {
        require(v <= 10_000, "bps");
        maxSlippageBps = v;
        emit ParamsUpdated("maxSlippageBps", v);
    }

    function setMaxDrawdownBps(uint256 v) external onlyOwner {
        require(v > 0 && v <= 10_000, "bps");
        maxDrawdownBps = v;
        emit ParamsUpdated("maxDrawdownBps", v);
    }

    /// @notice Re-seed the peak after a halt (e.g. after topping up or accepting the new level).
    function resetPeak() external onlyOwner {
        peakValue = vaultValue();
        emit PeakReset(peakValue);
    }

    /// @notice Owner funds the vault.
    function deposit(address token, uint256 amount) external onlyOwner {
        IERC20(token).safeTransferFrom(msg.sender, address(this), amount);
        if (peakValue == 0) peakValue = vaultValue();
    }

    /// @notice Owner withdraws any token.
    function withdraw(address token, uint256 amount) external onlyOwner {
        IERC20(token).safeTransfer(msg.sender, amount);
    }

    // ============================ Trading ============================

    /// @notice Execute one guarded swap through HSKSwap. Only the agent.
    /// @param tokenIn Token to sell (must be token0 or token1).
    /// @param amountIn Exact input amount.
    /// @param agentMinOut Agent's own minimum output (defense in depth; the vault
    ///        also enforces its own spot-implied minimum, and the larger wins).
    function executeSwap(address tokenIn, uint256 amountIn, uint256 agentMinOut)
        external
        nonReentrant
        returns (uint256 amountOut)
    {
        if (msg.sender != agent) revert NotAgent();
        if (paused) revert IsPaused();
        if (tokenIn != address(token0) && tokenIn != address(token1)) revert BadToken();
        if (amountIn == 0) revert ZeroAmount();

        // --- Size guard: at most maxTradeBps of the vault's balance of tokenIn.
        uint256 balanceIn = IERC20(tokenIn).balanceOf(address(this));
        if (amountIn > balanceIn.mulDiv(maxTradeBps, 10_000)) revert TradeTooBig();

        // --- Cooldown guard (skipped before the first trade).
        if (lastTradeAt != 0 && block.timestamp < lastTradeAt + cooldownSeconds) revert CooldownActive();

        // --- Daily trade cap (UTC days).
        uint256 today = block.timestamp / 1 days;
        if (today != dayStart) {
            dayStart = today;
            tradesToday = 0;
        }
        if (tradesToday >= maxTradesPerDay) revert DailyTradeCap();

        // --- Drawdown circuit breaker (value BEFORE the trade).
        uint256 valueBefore = vaultValue();
        if (peakValue > 0 && valueBefore < peakValue - peakValue.mulDiv(maxDrawdownBps, 10_000)) {
            emit CircuitBreakerTripped(valueBefore, peakValue);
            revert DrawdownHalted();
        }
        if (valueBefore > peakValue) peakValue = valueBefore;

        // --- Slippage guard: vault-implied minimum from spot price.
        address tokenOut = tokenIn == address(token0) ? address(token1) : address(token0);
        uint256 expectedOut = quoteFromSpot(tokenIn, amountIn);
        uint256 vaultMinOut = expectedOut.mulDiv(10_000 - maxSlippageBps, 10_000);
        uint256 minOut = agentMinOut > vaultMinOut ? agentMinOut : vaultMinOut;

        // --- Execute via the router; output stays in the vault.
        IERC20(tokenIn).forceApprove(address(router), amountIn);
        amountOut = router.exactInputSingle(
            ISwapRouter02.ExactInputSingleParams({
                tokenIn: tokenIn,
                tokenOut: tokenOut,
                fee: poolFee,
                recipient: address(this),
                amountIn: amountIn,
                amountOutMinimum: minOut,
                sqrtPriceLimitX96: 0
            })
        );
        if (amountOut < minOut) revert SlippageTooHigh();

        lastTradeAt = block.timestamp;
        tradesToday += 1;

        uint256 valueAfter = vaultValue();
        if (valueAfter > peakValue) peakValue = valueAfter;
        emit TradeExecuted(tokenIn, tokenOut, amountIn, amountOut, valueAfter);
    }

    // ============================ Views ============================

    /// @notice Vault value denominated in token0 (USDT), both tokens 18 decimals.
    function vaultValue() public view returns (uint256) {
        uint256 bal0 = token0.balanceOf(address(this));
        uint256 bal1 = token1.balanceOf(address(this));
        if (bal1 == 0) return bal0;
        // value of token1 in token0 terms, from spot price.
        uint256 token1Value = quoteFromSpot(address(token1), bal1);
        return bal0 + token1Value;
    }

    /// @notice Expected output for an exact input, from the pool's CURRENT spot price.
    /// @dev Single-tick approximation (no tick crossing, fee applied). Used as a
    ///      sanity bound for the slippage guard — not as the execution price.
    function quoteFromSpot(address tokenIn, uint256 amountIn) public view returns (uint256) {
        (uint160 sqrtPriceX96,,,,,,) = pool.slot0();
        require(sqrtPriceX96 > 0, "no price");
        uint256 feeFactor = 1_000_000 - uint256(poolFee);
        if (tokenIn == address(token0)) {
            // token0 -> token1: out = amountIn * price * (1 - fee), price = sqrtP^2 / 2^192
            uint256 out = amountIn.mulDiv(sqrtPriceX96, 1 << 96);
            out = out.mulDiv(sqrtPriceX96, 1 << 96);
            return out.mulDiv(feeFactor, 1_000_000);
        } else {
            // token1 -> token0: out = amountIn / price * (1 - fee)
            uint256 out = amountIn.mulDiv(1 << 96, sqrtPriceX96);
            out = out.mulDiv(1 << 96, sqrtPriceX96);
            return out.mulDiv(feeFactor, 1_000_000);
        }
    }
}
