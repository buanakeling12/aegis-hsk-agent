// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {Test} from "forge-std/Test.sol";
import {IERC20} from "@openzeppelin/token/ERC20/IERC20.sol";
import {AegisVault} from "../src/AegisVault.sol";

/// @notice Read-only fork checks against HSK testnet (chain 133).
/// @dev Run: forge test --match-contract ForkLiveTest --fork-url https://testnet.hsk.xyz
contract ForkLiveTest is Test {
    address constant ROUTER = 0xa6914E66690c6794244B5f66a09eAEbf66254237;
    address constant POOL = 0xff2b7E501C870980Bf5641B4a70D0F9fb0f6f6ab;
    address constant USDT = 0x98B6173A8B7DFc52ce8bc88f1184a918A1CCaa4F;
    address constant WHSK = 0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6;

    function testForkRouterAndPoolExist() public {
        uint256 routerCode;
        uint256 poolCode;
        address r = ROUTER;
        address p = POOL;
        assembly {
            routerCode := extcodesize(r)
            poolCode := extcodesize(p)
        }
        assertGt(routerCode, 0, "router has no code");
        assertGt(poolCode, 0, "pool has no code");
    }

    function testForkVaultReadsLivePool() public {
        AegisVault vault = new AegisVault(ROUTER, POOL, address(this));
        assertEq(address(vault.token0()), USDT);
        assertEq(address(vault.token1()), WHSK);
        assertEq(vault.poolFee(), 500);
        uint256 q = vault.quoteFromSpot(USDT, 100e18);
        assertGt(q, 0, "quote is zero");
        emit log_named_uint("quote 100 USDT -> WHSK", q);
        emit log_named_uint("vaultValue (empty)", vault.vaultValue());
    }

    /// @notice REGRESSION: executes a REAL swap through the live router.
    /// @dev Catches router-interface mismatches (e.g. the swap-router-contracts
    ///      SwapRouter02 has NO `deadline` in ExactInputSingleParams — an 8-field
    ///      struct reverts with empty data because the selector doesn't exist).
    function testForkVaultExecutesRealSwap() public {
        AegisVault vault = new AegisVault(ROUTER, POOL, address(this));
        vault.setAgent(address(this));

        // Fund the vault with real testnet tokens (deal works on the fork).
        deal(USDT, address(this), 100e18);
        deal(WHSK, address(this), 1e18);
        IERC20(USDT).approve(address(vault), type(uint256).max);
        IERC20(WHSK).approve(address(vault), type(uint256).max);
        vault.deposit(USDT, 10e18);
        vault.deposit(WHSK, 0.1e18);

        // Sell 0.5 USDT -> WHSK through the live router.
        uint256 out1 = vault.executeSwap(USDT, 0.5e18, 0);
        assertGt(out1, 0, "swap 1 produced zero output");
        emit log_named_uint("swap 0.5 USDT -> WHSK out", out1);

        // After the 60s cooldown, sell 0.005 WHSK -> USDT.
        vm.warp(block.timestamp + 61);
        uint256 out2 = vault.executeSwap(WHSK, 0.005e18, 0);
        assertGt(out2, 0, "swap 2 produced zero output");
        emit log_named_uint("swap 0.005 WHSK -> USDT out", out2);
        assertGt(vault.vaultValue(), 0, "vault value is zero");
    }
}
