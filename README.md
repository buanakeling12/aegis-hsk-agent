# Aegis — Guarded AI Trading Agent on HSK Chain

**HSK Chain Horizon Hackathon, Seoul edition** — Track 1: AI Agent Trading.
Deadline: **Dec 3, 2026 13:00 KST = 11:00 WIB**. Prizes: $6,000/track
(1st $3,000 / 2nd $2,000 / 3rd $1,000 USDT).

An AI trading agent that monitors the HSKSwap USDT/WHSK pool, spots
mean-reversion opportunities (spot vs 30-min TWAP), and trades — but every
trade goes through an on-chain vault that enforces hard safety limits, so the
agent can never blow up the funds no matter what it decides.

## What is built

| Piece | Status |
|---|---|
| `contracts/src/AegisVault.sol` | ✅ written — holds WHSK/USDT; only the authorized agent can trade; guards: allowlisted pool+tokens only, max trade 10% of balance, 60s cooldown, 24 trades/day, 5% spot slippage bound, 10% drawdown circuit breaker; owner funds/withdraws/pauses/tunes |
| `contracts/test/AegisVault.t.sol` | ✅ 12/12 unit tests pass (mock pool/router) |
| `contracts/test/ForkLive.t.sol` | ✅ 3/3 pass against live HSK testnet (vault reads the real pool; live quote 100 USDT → ~1.28 WHSK; **regression: vault executes REAL swaps both directions through the live router**) |
| `contracts/script/Deploy.s.sol` | ✅ deploy script for HSK testnet |
| **LIVE vault (testnet)** | ✅ **`0xBe7F0ae88Bf9d58e84d9358368E379790A694203`** — funded 0.025 WHSK + 1.952 USDT (value ~3.90 USDT); agent verified in paper mode (spot 78.11, TWAP 78.13, hold) + live demo trade 0.039 USDT → WHSK via vault (tx `94fa1af8…49331`). See `DEPLOY-STATUS.md` for all tx hashes. |
| `agent/aegis.py` | ✅ Python agent (web3.py): reads pool slot0 + TWAP via `observe`, mean-reversion signal, executes via vault, paper mode works live (tested: spot 78.12 USDT/WHSK, TWAP 78.13, signal hold) |
| `dashboard/` | ✅ stdlib-only web dashboard: positions/PnL, price chart, trade log, chat box (`status`, `pause`, `resume`, `set max trade 5%`, `set cooldown 120s`, `set trade size 3%`, `set deviation 3%`) — all commands verified end-to-end |
| `demo.sh` | ✅ guided demo checklist |

## HSK Chain facts (verified on-chain 2026-11-27)

- **Testnet: chain ID 133**, RPC `https://testnet.hsk.xyz`, explorer
  `https://testnet-explorer.hskchain.net`. Faucet: `https://faucet.hsk.xyz`.
- **Mainnet: chain ID 177**, RPC `https://mainnet.hsk.xyz`.
- EVM-compatible OP Stack (op-reth + op-node).
- **HSKSwap testnet (Uniswap V3 fork):**
  - SwapRouter02 `0xa6914E66690c6794244B5f66a09eAEbf66254237` — verified source:
    **`@uniswap/swap-router-contracts` SwapRouter02, whose V3 swap structs have NO
    `deadline` field** (deadline lives in `multicall`, not the swap params). Use the
    7-field `ExactInputSingleParams` / 4-field `ExactInputParams`. The v3-periphery
    8-field struct reverts with empty data (wrong selector). Same build on mainnet,
    so the 7-field struct is correct there too.
  - V3 factory `0x2dC2c21D1049F786C535bF9d45F999dB5474f3A0`
  - USDT/WHSK pool `0xff2b7E501C870980Bf5641B4a70D0F9fb0f6f6ab`, fee 500 (0.05%)
  - test USDT `0x98B6173A8B7DFc52ce8bc88f1184a918A1CCaa4F` (18 dec, no public mint — acquire by swapping)
  - test WHSK `0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6` (18 dec, wrap testnet HSK)
  - Live spot (2026-11-27): ~78 USDT per WHSK; pool liquidity ~4.36e18.
  - No testnet Quoter published — quotes come from pool `slot0` + TWAP via `observe`.
- **HSKSwap mainnet (chain 177):** factory
  `0x972cA9D1662F5e029cD18327D29026532E84c742`, router
  `0x2c16f75b95Cf1390c328aB70e2CEE7f4b80bD8F3`, WHSK
  `0xB210D2120d57b758EE163cFfb43e73728c471Cf1`. Mainnet deploy only if
  winning — no spend now.

## How the strategy works

1. Agent reads pool `slot0` (spot) and `observe([1800, 0])` (30-min TWAP).
2. Deviation = (spot − TWAP) / TWAP. If |deviation| > 2% (tunable):
   - WHSK expensive vs TWAP → sell WHSK for USDT.
   - WHSK cheap vs TWAP → buy WHSK with USDT.
   - Size = 2% of the input-token balance, scaled by deviation, capped by vault limits.
3. The vault re-checks everything on-chain before the swap executes.
   A bad signal, a stale price, or a compromised agent key can at most lose
   one capped trade — never the vault.

## Run it

```bash
# Contracts (Foundry) — install deps, then test:
cd contracts
forge install foundry-rs/forge-std
forge install OpenZeppelin/openzeppelin-contracts
forge test                          # 12/12 unit tests (mock pool/router)
forge test --match-contract ForkLiveTest --fork-url https://testnet.hsk.xyz
                                    # 3/3 live-fork tests (real router + pool)

# Deploy to HSK testnet (needs a testnet burner key, never a main wallet):
DEPLOYER_PRIVATE_KEY=<burner key> AEGIS_AGENT=<burner address> \
  forge script script/Deploy.s.sol --rpc-url https://testnet.hsk.xyz --broadcast
python3 fund.py                     # wrap HSK -> WHSK, swap half to USDT, deposit both

# Agent — paper mode (no key, no tx) — works right now:
cd agent && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python aegis.py --paper --once

# Live testnet (after deploy + fund):
export AEGIS_VAULT=<vault address>
export AEGIS_AGENT_KEY=<agent private key>   # testnet burner only
.venv/bin/python aegis.py --loop

# Dashboard:
python3 dashboard/server.py --port 8080   # http://127.0.0.1:8080/
```

## Live deployment (HSK testnet, chain 133)

- **AegisVault: `0xBe7F0ae88Bf9d58e84d9358368E379790A694203`** — deployed
  2026-11-28, funded 0.025 WHSK + 1.952 USDT (value ~3.90 USDT), paused: false.
  Deploy tx `0x86f23dde70408f124619e0c49244b4b96d6c66b276ca4a483a0fc205b67ebb12`,
  setAgent tx `0xcebf1b6ac1565a35fa19094a9c007303ed20866f680c0b027d7bbbc12910ef21`.
  All funding txs + the agent paper-mode verification are in `DEPLOY-STATUS.md`.
  Explorer: https://testnet-explorer.hskchain.net/address/0xBe7F0ae88Bf9d58e84d9358368E379790A694203

## Demo honesty note

The testnet pool barely trades, so a natural >2% deviation may not appear
during a short demo. The demo seeds one with a small manual swap first,
then lets the agent trade the gap back — labeled as staged in the video
(same approach the flowverse project documented).

## Submission status

- ✅ Contracts written + tested (12/12 unit, 3/3 live fork).
- ✅ Vault deployed + funded on HSK testnet (see above + `DEPLOY-STATUS.md`).
- ✅ Agent verified in paper mode against the live pool/vault.
- ⏳ DoraHacks registration — the only remaining step: sign in at
  https://dorahacks.io/hackathon/hskchainseoul/detail and register this repo
  + the demo video before **Dec 3, 2026 11:00 WIB**.
- Mainnet deploy only if the team wins (to claim a prize) — no mainnet spend now.

## Why Track 1 (not Track 2)

Track 2 (Agent Payments / HSP) needs the HSP API, whose docs are not public
and which likely needs an account/API key — a gate. Track 1 is self-contained
with known ABIs and builds on janusz's existing trading-agent work.
