"""Aegis — chain constants for HSK Chain (verified on-chain 2026-11-27)."""
import os

RPC_URL = os.environ.get("HSK_RPC_URL", "https://testnet.hsk.xyz")
CHAIN_ID = 133

# HSKSwap testnet (Uniswap V3 fork) — verified via cast + Blockscout.
ROUTER = "0xa6914E66690c6794244B5f66a09eAEbf66254237"  # SwapRouter02
FACTORY = "0x2dC2c21D1049F786C535bF9d45F999dB5474f3A0"  # HSKSwap testnet V3 factory
POOL = "0xff2b7E501C870980Bf5641B4a70D0F9fb0f6f6ab"  # USDT/WHSK, fee 500 (0.05%)
USDT = "0x98B6173A8B7DFc52ce8bc88f1184a918A1CCaa4F"  # test USDT, 18 decimals
WHSK = "0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6"  # test WHSK (wrapped HSK), 18 decimals
POOL_FEE = 500

# HSKSwap mainnet (chain 177) — for the prize-claim deploy only, NOT used now.
MAINNET_ROUTER = "0x2c16f75b95Cf1390c328aB70e2CEE7f4b80bD8F3"
MAINNET_FACTORY = "0x972cA9D1662F5e029cD18327D29026532E84c742"
MAINNET_WHSK = "0xB210D2120d57b758EE163cFfb43e73728c471Cf1"

# AegisVault address on HSK testnet — set after deploy (empty = paper mode).
VAULT_ADDRESS = os.environ.get("AEGIS_VAULT", "")

# Strategy defaults (tunable via dashboard chat commands).
DEVIATION_THRESHOLD_BPS = int(os.environ.get("AEGIS_DEVIATION_BPS", "200"))  # 2%
TRADE_SIZE_BPS = int(os.environ.get("AEGIS_TRADE_SIZE_BPS", "200"))  # 2% of balance
TWAP_WINDOW_SECONDS = int(os.environ.get("AEGIS_TWAP_WINDOW", "1800"))  # 30 min
POLL_SECONDS = int(os.environ.get("AEGIS_POLL_SECONDS", "60"))

STATE_FILE = os.path.join(os.path.dirname(__file__), "state.json")
COMMANDS_FILE = os.path.join(os.path.dirname(__file__), "commands.json")
