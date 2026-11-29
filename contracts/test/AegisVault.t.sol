// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {Test, console} from "forge-std/Test.sol";
import {ERC20} from "@openzeppelin/token/ERC20/ERC20.sol";
import {AegisVault} from "../src/AegisVault.sol";
import {IUniswapV3Pool} from "../src/interfaces/IUniswapV3Pool.sol";
import {ISwapRouter02} from "../src/interfaces/ISwapRouter02.sol";

contract MockERC20 is ERC20 {
    constructor(string memory n, string memory s) ERC20(n, s) {}
    function mint(address to, uint256 amt) external {
        _mint(to, amt);
    }
}

contract MockPool is IUniswapV3Pool {
    address public t0;
    address public t1;
    uint24 public f;
    uint160 public sqrtP;
    uint128 public liq;

    function setTokens(address _t0, address _t1) external {
        t0 = _t0;
        t1 = _t1;
    }
    function setFee(uint24 _f) external {
        f = _f;
    }
    function setSqrtPrice(uint160 _p) external {
        sqrtP = _p;
    }
    function setLiquidity(uint128 _l) external {
        liq = _l;
    }

    function slot0()
        external
        view
        returns (uint160, int24, uint16, uint16, uint16, uint8, bool)
    {
        return (sqrtP, 0, 0, 0, 0, 0, true);
    }
    function token0() external view returns (address) {
        return t0;
    }
    function token1() external view returns (address) {
        return t1;
    }
    function fee() external view returns (uint24) {
        return f;
    }
    function liquidity() external view returns (uint128) {
        return liq;
    }
}

/// @notice Mock router: swaps at the mock pool's spot price, enforces amountOutMinimum.
/// @dev `haircutBps` simulates a bad fill: output is reduced by that many bps.
contract MockRouter is ISwapRouter02 {
    MockPool public pool;
    uint256 public constant Q96 = 1 << 96;
    uint256 public haircutBps;

    constructor(address _pool) {
        pool = MockPool(_pool);
    }

    function setHaircutBps(uint256 v) external {
        haircutBps = v;
    }

    function factory() external view returns (address) {
        return address(0);
    }
    function WETH9() external view returns (address) {
        return pool.token1();
    }

    function exactInputSingle(ExactInputSingleParams calldata p) external payable returns (uint256 amountOut) {
        (uint160 sqrtP,,,,,,) = pool.slot0();
        uint256 feeFactor = 1_000_000 - uint256(p.fee);
        if (p.tokenIn == pool.token0()) {
            amountOut = p.amountIn * sqrtP / Q96;
            amountOut = amountOut * sqrtP / Q96;
        } else {
            amountOut = p.amountIn * Q96 / sqrtP;
            amountOut = amountOut * Q96 / sqrtP;
        }
        amountOut = amountOut * feeFactor / 1_000_000;
        amountOut = amountOut * (10_000 - haircutBps) / 10_000;
        require(amountOut >= p.amountOutMinimum, "router: too little out");
        // Pull input, pay output.
        ERC20(p.tokenIn).transferFrom(msg.sender, address(this), p.amountIn);
        ERC20(p.tokenOut).transfer(p.recipient, amountOut);
    }
}

contract AegisVaultTest is Test {
    MockERC20 usdt;
    MockERC20 whsk;
    MockPool pool;
    MockRouter router;
    AegisVault vault;

    address owner = address(0xA11CE);
    address agent = address(0xA6E17);
    address stranger = address(0xBEEF);

    // sqrtPrice for price = 1 (token1 per token0): sqrt(1) * 2^96
    uint160 constant SQRT_1 = uint160(1 << 96);
    // sqrtPrice for price = 4: sqrt(4) * 2^96 = 2 * 2^96
    uint160 constant SQRT_4 = uint160(2 << 96);

    function setUp() public {
        usdt = new MockERC20("Test USDT", "USDT");
        whsk = new MockERC20("Test WHSK", "WHSK");
        pool = new MockPool();
        pool.setTokens(address(usdt), address(whsk));
        pool.setFee(500);
        pool.setSqrtPrice(SQRT_1);
        pool.setLiquidity(1e24);
        router = new MockRouter(address(pool));

        vm.prank(owner);
        vault = new AegisVault(address(router), address(pool), owner);

        // Fund vault: 10,000 USDT + 1,000 WHSK. Price 1 => value 11,000 USDT.
        usdt.mint(owner, 10_000e18);
        whsk.mint(owner, 1_000e18);
        vm.startPrank(owner);
        usdt.approve(address(vault), type(uint256).max);
        whsk.approve(address(vault), type(uint256).max);
        vault.deposit(address(usdt), 10_000e18);
        vault.deposit(address(whsk), 1_000e18);
        vault.setAgent(agent);
        vm.stopPrank();

        // Fund the mock router so it can pay out swaps.
        usdt.mint(address(router), 1_000_000e18);
        whsk.mint(address(router), 1_000_000e18);
    }

    function testOnlyAgentCanTrade() public {
        vm.prank(stranger);
        vm.expectRevert(AegisVault.NotAgent.selector);
        vault.executeSwap(address(usdt), 100e18, 0);
    }

    function testTradeWithinLimitsSucceeds() public {
        vm.prank(agent);
        uint256 out = vault.executeSwap(address(usdt), 100e18, 0);
        // price 1, fee 500 (0.05%): out ~= 100 * 0.9995 = 99.95
        assertApproxEqAbs(out, 99.95e18, 0.01e18);
        assertEq(usdt.balanceOf(address(vault)), 10_000e18 - 100e18);
        assertEq(whsk.balanceOf(address(vault)), 1_000e18 + out);
    }

    function testTradeTooBigReverts() public {
        vm.prank(agent);
        // 10% of 10,000 = 1,000 max; try 1,001
        vm.expectRevert(AegisVault.TradeTooBig.selector);
        vault.executeSwap(address(usdt), 1_001e18, 0);
    }

    function testCooldownEnforced() public {
        vm.prank(agent);
        vault.executeSwap(address(usdt), 100e18, 0);
        vm.prank(agent);
        vm.expectRevert(AegisVault.CooldownActive.selector);
        vault.executeSwap(address(usdt), 100e18, 0);
        // After cooldown passes, works again.
        vm.warp(block.timestamp + 61);
        vm.prank(agent);
        vault.executeSwap(address(usdt), 100e18, 0);
    }

    function testSlippageGuardBlocksBadPrice() public {
        // Agent asks for an absurd minOut; the router enforces it and reverts.
        vm.prank(agent);
        vm.expectRevert("router: too little out");
        vault.executeSwap(address(usdt), 100e18, 200e18);
    }

    function testVaultSpotGuardBlocksHaircutFill() public {
        // Router fills 10% below spot; vault's own guard allows only 5% -> reverts.
        // (The router enforces minOut, so the revert comes from the router call.)
        router.setHaircutBps(1000);
        vm.prank(agent);
        vm.expectRevert("router: too little out");
        vault.executeSwap(address(usdt), 100e18, 0);
        // With a 4% haircut (inside the 5% guard) the trade goes through.
        router.setHaircutBps(400);
        vm.prank(agent);
        vault.executeSwap(address(usdt), 100e18, 0);
    }

    function testCircuitBreakerHaltsAfterDrawdown() public {
        // NOTE on price direction: price = WHSK per USDT. A HIGH price means WHSK is
        // cheap in USDT terms, so the vault's WHSK loses value.
        // Seed the peak with a first trade at price 1 (value ~10,999.5).
        vm.prank(agent);
        vault.executeSwap(address(usdt), 100e18, 0);
        // Tighten the drawdown limit to 1%, then crash WHSK's value (price 100 ->
        // 1 WHSK = 0.01 USDT, vault value ~9,911 < 10,999.5 * 0.99 = 10,889.5).
        vm.prank(owner);
        vault.setMaxDrawdownBps(100); // 1%
        pool.setSqrtPrice(uint160(10 << 96)); // price = 100
        vm.warp(block.timestamp + 61); // move past the cooldown so the breaker is what trips
        vm.prank(agent);
        vm.expectRevert(AegisVault.DrawdownHalted.selector);
        vault.executeSwap(address(usdt), 100e18, 0);
        // Owner resets peak, trading resumes.
        vm.prank(owner);
        vault.resetPeak();
        vm.warp(block.timestamp + 61);
        vm.prank(agent);
        vault.executeSwap(address(usdt), 100e18, 0);
    }

    function testPauseBlocksTrades() public {
        vm.prank(owner);
        vault.setPaused(true);
        vm.prank(agent);
        vm.expectRevert(AegisVault.IsPaused.selector);
        vault.executeSwap(address(usdt), 100e18, 0);
    }

    function testBadTokenReverts() public {
        MockERC20 other = new MockERC20("Other", "OTH");
        vm.prank(agent);
        vm.expectRevert(AegisVault.BadToken.selector);
        vault.executeSwap(address(other), 100e18, 0);
    }

    function testDailyCapEnforced() public {
        vm.prank(owner);
        vault.setMaxTradesPerDay(1);
        vm.prank(agent);
        vault.executeSwap(address(usdt), 10e18, 0);
        vm.warp(block.timestamp + 61);
        vm.prank(agent);
        vm.expectRevert(AegisVault.DailyTradeCap.selector);
        vault.executeSwap(address(usdt), 10e18, 0);
    }

    function testQuoteFromSpotBothDirections() public {
        // price 1: 100 USDT -> ~99.95 WHSK (fee 0.05%)
        uint256 out1 = vault.quoteFromSpot(address(usdt), 100e18);
        assertApproxEqAbs(out1, 99.95e18, 0.01e18);
        // price 1: 100 WHSK -> ~99.95 USDT
        uint256 out2 = vault.quoteFromSpot(address(whsk), 100e18);
        assertApproxEqAbs(out2, 99.95e18, 0.01e18);
        // price 4 (1 USDT = 4 WHSK): 100 USDT -> ~399.8 WHSK
        pool.setSqrtPrice(SQRT_4);
        uint256 out3 = vault.quoteFromSpot(address(usdt), 100e18);
        assertApproxEqAbs(out3, 399.8e18, 0.05e18);
        // and 100 WHSK -> ~24.9875 USDT
        uint256 out4 = vault.quoteFromSpot(address(whsk), 100e18);
        assertApproxEqAbs(out4, 24.9875e18, 0.01e18);
    }

    function testVaultValue() public {
        // 10,000 USDT + 1,000 WHSK @ price 1 = 11,000, minus the 0.05% quote fee
        // on the WHSK leg (999.5) = 10,999.5
        assertApproxEqAbs(vault.vaultValue(), 10_999.5e18, 0.01e18);
        // price 4 (WHSK worth 0.25 USDT each): 10,000 + 249.875 = 10,249.875
        pool.setSqrtPrice(SQRT_4);
        assertApproxEqAbs(vault.vaultValue(), 10_249.875e18, 0.01e18);
    }
}
