#!/usr/bin/env bash
# Aegis demo — guided testnet demo for the HSK Chain Horizon Hackathon.
# Checks prerequisites, then runs each step it can. Steps that need janusz
# (faucet HSK, keys, DoraHacks registration) are printed, not faked.
set -u
cd "$(dirname "$0")/.." || exit 1

say() { echo; echo "== $* =="; }
need() { command -v "$1" >/dev/null 2>&1 || { echo "MISSING: $1"; return 1; }; }

say "Step 0 — prerequisites"
need forge; need python3; need cast
[ -f agent/.venv/bin/python ] && echo "agent venv: OK" || echo "agent venv: MISSING (run: python3 -m venv agent/.venv && agent/.venv/bin/pip install web3)"

say "Step 1 — testnet HSK (needs janusz)"
echo "  1. Open https://faucet.hsk.xyz in your browser"
echo "  2. Connect a FRESH burner wallet (testnet only, never your main wallet)"
echo "  3. Claim testnet HSK, then save the key as .deployer.key (chmod 600)"
echo "  Check balance:"
if [ -f .deployer.key ]; then
  ADDR=$(cast wallet address --private-key "$(cat .deployer.key)" 2>/dev/null || echo "?")
  echo "  deployer: $ADDR"
  cast balance "$ADDR" --rpc-url https://testnet.hsk.xyz 2>/dev/null || echo "  (could not read balance — check RPC)"
else
  echo "  .deployer.key not present yet — faucet step still open."
fi

say "Step 2 — deploy AegisVault (needs .deployer.key)"
if [ -f .deployer.key ]; then
  export DEPLOYER_PRIVATE_KEY="$(cat .deployer.key)"
  export AEGIS_AGENT="$(cast wallet address --private-key "$DEPLOYER_PRIVATE_KEY")"
  (cd contracts && forge script script/Deploy.s.sol --rpc-url https://testnet.hsk.xyz --broadcast)
else
  echo "  skipped — no key yet."
fi

say "Step 3 — seed a price deviation (honest demo)"
echo "  The testnet pool barely trades, so a natural >2% deviation may not"
echo "  appear during a short demo. To show the agent trading, do ONE small"
echo "  manual swap (WHSK -> USDT) on the pool first — this moves the price"
echo "  and creates the gap the agent then trades back. Label it as staged"
echo "  in the demo video (same approach flowverse documented)."
echo "  Script: agent/seed_deviation.py (writes the swap tx, needs AEGIS_AGENT_KEY)"

say "Step 4 — run the agent (paper mode works now, no key needed)"
(cd agent && .venv/bin/python aegis.py --paper --once)

say "Step 5 — dashboard"
echo "  python3 dashboard/server.py --port 8080"
echo "  then open http://127.0.0.1:8080/"

say "Step 6 — submission (needs janusz)"
echo "  1. DoraHacks: sign in as hacker26f9049 at"
echo "     https://dorahacks.io/hackathon/hskchainseoul/detail -> Register"
echo "  2. GitHub: create a repo, push this project, paste the Git link"
echo "  3. Record a demo video (agent running + dashboard + vault tx on"
echo "     https://testnet-explorer.hskchain.net) and submit before"
echo "     Dec 3, 2026 11:00 WIB."
