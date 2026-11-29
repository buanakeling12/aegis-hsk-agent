# HSK Seoul — deploy status (2026-11-28 ~00:25 WIB — DEPLOYED + FUNDED ✅)

## Burner wallet (testnet ONLY)
- Address: `0x63C6e802A218Dc47017b7418AdffBe8d9f1339d4`
- Key: `.deployer.key` (chmod 600, gitignored via `*.key`). Fresh keypair, never reused.
- Faucet drip: **0.1 HSK** (tx `0xd143f129b4b47f2ca471a9ec1375644405ddfe8b046e819201a4e537bacbaa9b`,
  confirmed via RPC — the faucet page says "1 HSK" but the actual drip is 0.1 HSK).
- Balance now: **~0.0444 HSK** (gas reserve; 0.05 HSK wrapped to WHSK, ~0.0051 HSK spent on gas).

## Vault — LIVE (v2, fixed)
- **AegisVault: `0xBe7F0ae88Bf9d58e84d9358368E379790A694203`** (testnet chain 133)
- Deploy tx: `0x86f23dde70408f124619e0c49244b4b96d6c66b276ca4a483a0fc205b67ebb12`
- setAgent tx: `0xcebf1b6ac1565a35fa19094a9c007303ed20866f680c0b027d7bbbc12910ef21`
- Owner + agent: burner `0x63C6e802A218Dc47017b7418AdffBe8d9f1339d4`
- token0 USDT `0x98B6173A8B7DFc52ce8bc88f1184a918A1CCaa4F`, token1 WHSK
  `0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6`, poolFee 500, paused: false.
- Code verified on-chain via `cast code`.

### Funding (all txs confirmed, status 1)
| Step | Tx |
|---|---|
| Wrap 0.05 HSK → WHSK | `0xac5848f242e2a5525bcae1126dd140580ac737b0739cfac20faab317a9f6fb8d` |
| Approve router (0.025 WHSK) | `0x992b3af49d2600a9acf881a4274f40da015cd938dbf803f2863aea1becf104be` |
| Swap 0.025 WHSK → 1.951997 USDT | `0x94febc3882698bc9c059b25bc97a353075f93fc26a8933e200aba174506e8f2f` |
| Approve vault (WHSK) | `0x5b30f1b8b7a1378163f3eb4ada83ac39f5ac031b63236d62cd7d1c267af5b50c` |
| Deposit 0.025 WHSK | `0xbf581fcccfa5456cb41865b0b9dbaf18cd0c35a83e169aae8cb38e6eb13d60f3` |
| Approve vault (USDT) | `0x8de7483c4246e24f3c8d21187c77996a22b181ab55d74d8652e1d1887f8d7983` |
| Deposit 1.951997 USDT | `0x5b769804cb0b55438f7752346e7ea3a2bc44c231e9f61d1abe0fa7869ba8efb7` |

- Vault balances (verified via RPC): **0.025 WHSK + 1.951997 USDT, vaultValue 3.903896 USDT.**
- Funding script: `fund.py` (idempotent — wraps only the shortfall vs 0.05 WHSK).

### Demo trade (2026-11-28 ~19:24 UTC, for the submission video)
- Staged seed (disclosed in video): wrap 0.01 HSK → WHSK (tx
  `0xbe54b92a3106271e2c7f468a37f7fe02e1c91489f557d4e835dedf1c2c6feaeb`),
  approve router (tx `0x02ad07b061d51025af15c26db8e1272ee3fccfd05afeeef3cc6d8037c37fb4f4`),
  swap 0.01 WHSK → ~0.781 USDT (tx
  `0xe266296c8a91c704d02d649d28bd1f2921d7e8db940b12cafb1750925dca291b`, status 1).
  Spot moved 78.1132 → 78.1100 (<1bp — pool deeper than estimated, deviation stayed 0bps).
- Agent live trade (demo config: deviation threshold 200bp → 0bp, disclosed in video;
  vault guards unchanged): `buy_whsk` 0.0390 USDT → WHSK via vault `executeSwap`,
  tx `0x94fa1af831c29a7e08fa4fa806ba7ec23f96e7ef1f257b686a433bccb4849331`, status 1.
- Vault after trade (RPC-verified): **0.0254996 WHSK + 1.912957 USDT, value ≈ 3.90 USDT.**
- Demo video: `demo-video.mp4` (121s, 1280×720, text narration, no audio).

### Agent verification ✅
- `AEGIS_VAULT=<vault> agent/.venv/bin/python aegis.py --paper --once`:
  `spot=78.115 USDT/WHSK twap=78.130 dev=-1bps signal=hold vault=3.90 USDT paused=False`
  (agent reads vault + pool correctly; deviation under the 2% threshold, so hold is correct).

## ⚠️ Router finding — the deadline bug (fixed, read this before mainnet)
- HSKSwap testnet router `0xa6914E66690c6794244B5f66a09eAEbf66254237` is verified on the
  Blockscout explorer as **`SwapRouter02` from `@uniswap/swap-router-contracts`** — NOT the
  v3-periphery `ISwapRouter02`. Its V3 structs have **NO `deadline` field** (deadline lives
  in `multicall(uint256,bytes[])`, not in the swap params).
- The original scaffold used the v3-periphery 8-field `ExactInputSingleParams` (with
  `deadline`) — selector `0x414bf389` does not exist on this router, so every swap
  reverted with empty data. The correct 7-field struct
  `(tokenIn, tokenOut, fee, recipient, amountIn, amountOutMinimum, sqrtPriceLimitX96)`
  selector `0x04e45aaf` swaps fine (proven: 0.025 WHSK → 1.951997 USDT, matches the
  vault's spot quote). Same for `exactInput`: 4 fields, no deadline.
- **Old vault `0x63f14D458d72FfB1FbE31aCEfa8c1EDC4A64A45C` (deploy tx
  `0xc3b81fb7789657b8c3177543be54fdde20d81031b4422d00e28814dc5b56940e`) is SUPERSEDED:**
  it was built with the 8-field interface, so its `executeSwap` would always revert.
  It was never funded (0 balances) — no funds lost. Do not use it.
- Fix applied: `contracts/src/interfaces/ISwapRouter02.sol` (deadline removed),
  `contracts/src/AegisVault.sol` (no `deadline:` in the swap call).
- Regression test added: `testForkVaultExecutesRealSwap` in `ForkLive.t.sol` — deploys the
  vault on a live fork, funds it, and executes REAL swaps both directions through the
  live router (0.5 USDT → 0.006397 WHSK; 0.005 WHSK → 0.3904 USDT). The earlier fork
  tests only quoted prices, which is how this slipped through.
- Tests now: **12/12 unit + 3/3 fork (live testnet)**.
- Mainnet note: mainnet SwapRouter02 `0x2c16f75b95Cf1390c328aB70e2CEE7f4b80bD8F3` is the
  same swap-router-contracts build per the HSKSwap SDK docs, so the 7-field struct is
  also correct for the prize-claim mainnet deploy. Re-verify against mainnet before
  any mainnet deploy.

## Deploy command (from `contracts/`)
`DEPLOYER_PRIVATE_KEY=$(cat ../.deployer.key) AEGIS_AGENT=<same address> forge script script/Deploy.s.sol --rpc-url https://testnet.hsk.xyz --broadcast`

## Still to do after deploy+fund (NOT this task)
- DoraHacks registration (janusz clicks, account hacker26f9049).
- GitHub repo: **BLOCKED 2026-11-28 ~19:20 UTC** — the GitHub connector cannot
  CREATE repos (`create_repository` → 403 "Resource not accessible by
  integration"). Fix: janusz creates the empty PUBLIC repo `aegis-hsk-agent`
  on github.com (1 click), then the prepared snapshot push runs
  (`push-aegis-repo.sh`, manifest `../hsk-seoul-manifest.txt`).
  If the push then fails on access, add the repo in the Muse GitHub App
  installation settings (only-select-repos case).
- Demo video: DONE — `demo-video.mp4` (121s, 1280×720). References the
  intended repo URL github.com/buanakeling12/aegis-hsk-agent; if the repo is
  created under a different name, re-run `demo/build_video.py` (1 min).
- Mainnet deploy only if the team wins.
