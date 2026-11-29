// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {Script, console} from "forge-std/Script.sol";
import {AegisVault} from "../src/AegisVault.sol";

/// @notice Deploy AegisVault to HSK testnet (chain 133).
/// @dev Usage:
///   forge script script/Deploy.s.sol --rpc-url https://testnet.hsk.xyz --broadcast
///   Env: DEPLOYER_PRIVATE_KEY, AEGIS_AGENT (agent address, defaults to deployer)
contract Deploy is Script {
    address constant ROUTER = 0xa6914E66690c6794244B5f66a09eAEbf66254237;
    address constant POOL = 0xff2b7E501C870980Bf5641B4a70D0F9fb0f6f6ab;

    function run() external {
        uint256 pk = vm.envUint("DEPLOYER_PRIVATE_KEY");
        address deployer = vm.addr(pk);
        address agent = vm.envOr("AEGIS_AGENT", deployer);

        vm.startBroadcast(pk);
        AegisVault vault = new AegisVault(ROUTER, POOL, deployer);
        vault.setAgent(agent);
        vm.stopBroadcast();

        console.log("AegisVault deployed:", address(vault));
        console.log("owner:", deployer);
        console.log("agent:", agent);
        console.log("token0:", address(vault.token0()));
        console.log("token1:", address(vault.token1()));
        console.log("poolFee:", vault.poolFee());
        console.log("");
        console.log("Next: fund the vault, then run the agent:");
        console.log("  export AEGIS_VAULT=", address(vault));
        console.log("  export AEGIS_AGENT_KEY=<agent private key>");
        console.log("  python3 agent/aegis.py --loop");
    }
}
