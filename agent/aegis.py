#!/usr/bin/env python3
"""Aegis — guarded AI trading agent for HSK Chain (testnet).

Reads the HSKSwap USDT/WHSK pool, computes a mean-reversion signal
(spot vs 30-min TWAP), and executes trades ONLY through the on-chain
AegisVault, which enforces every safety limit (max trade size, cooldown,
daily cap, slippage bound, drawdown circuit breaker) on-chain.

Modes:
  --paper   no key, no transactions: print the signal + the trade it would make
  --once    one cycle, then exit (paper or live)
  --loop    run forever, polling every AEGIS_POLL_SECONDS

Live mode needs AEGIS_AGENT_KEY (the vault's authorized agent key) and
AEGIS_VAULT (deployed vault address). Testnet only. Never mainnet.
"""
import argparse
import json
import math
import os
import sys
import time
from datetime import datetime, timezone

from web3 import Web3

import config

Q96 = 1 << 96

POOL_ABI = [
    {"name": "slot0", "type": "function", "stateMutability": "view",
     "inputs": [], "outputs": [
         {"name": "sqrtPriceX96", "type": "uint160"},
         {"name": "tick", "type": "int24"},
         {"name": "observationIndex", "type": "uint16"},
         {"name": "observationCardinality", "type": "uint16"},
         {"name": "observationCardinalityNext", "type": "uint16"},
         {"name": "feeProtocol", "type": "uint8"},
         {"name": "unlocked", "type": "bool"}]},
    {"name": "observe", "type": "function", "stateMutability": "view",
     "inputs": [{"name": "secondsAgos", "type": "uint32[]"}],
     "outputs": [{"name": "tickCumulatives", "type": "int56[]"},
                 {"name": "secondsPerLiquidityCumulativeX128s", "type": "uint160[]"}]},
    {"name": "token0", "type": "function", "stateMutability": "view",
     "inputs": [], "outputs": [{"name": "", "type": "address"}]},
    {"name": "token1", "type": "function", "stateMutability": "view",
     "inputs": [], "outputs": [{"name": "", "type": "address"}]},
    {"name": "fee", "type": "function", "stateMutability": "view",
     "inputs": [], "outputs": [{"name": "", "type": "uint24"}]},
    {"name": "liquidity", "type": "function", "stateMutability": "view",
     "inputs": [], "outputs": [{"name": "", "type": "uint128"}]},
]

VAULT_ABI = [
    {"name": "token0", "type": "function", "stateMutability": "view",
     "inputs": [], "outputs": [{"name": "", "type": "address"}]},
    {"name": "token1", "type": "function", "stateMutability": "view",
     "inputs": [], "outputs": [{"name": "", "type": "address"}]},
    {"name": "vaultValue", "type": "function", "stateMutability": "view",
     "inputs": [], "outputs": [{"name": "", "type": "uint256"}]},
    {"name": "quoteFromSpot", "type": "function", "stateMutability": "view",
     "inputs": [{"name": "tokenIn", "type": "address"}, {"name": "amountIn", "type": "uint256"}],
     "outputs": [{"name": "expectedOut", "type": "uint256"}]},
    {"name": "paused", "type": "function", "stateMutability": "view",
     "inputs": [], "outputs": [{"name": "", "type": "bool"}]},
    {"name": "agent", "type": "function", "stateMutability": "view",
     "inputs": [], "outputs": [{"name": "", "type": "address"}]},
    {"name": "executeSwap", "type": "function", "stateMutability": "nonpayable",
     "inputs": [{"name": "tokenIn", "type": "address"},
                {"name": "amountIn", "type": "uint256"},
                {"name": "agentMinOut", "type": "uint256"}],
     "outputs": [{"name": "amountOut", "type": "uint256"}]},
    {"name": "setPaused", "type": "function", "stateMutability": "nonpayable",
     "inputs": [{"name": "paused_", "type": "bool"}], "outputs": []},
    {"name": "setMaxTradeBps", "type": "function", "stateMutability": "nonpayable",
     "inputs": [{"name": "bps", "type": "uint256"}], "outputs": []},
    {"name": "setCooldownSeconds", "type": "function", "stateMutability": "nonpayable",
     "inputs": [{"name": "seconds_", "type": "uint256"}], "outputs": []},
    {"name": "resetPeak", "type": "function", "stateMutability": "nonpayable",
     "inputs": [], "outputs": []},
]

ERC20_ABI = [
    {"name": "balanceOf", "type": "function", "stateMutability": "view",
     "inputs": [{"name": "account", "type": "address"}],
     "outputs": [{"name": "", "type": "uint256"}]},
    {"name": "decimals", "type": "function", "stateMutability": "view",
     "inputs": [], "outputs": [{"name": "", "type": "uint8"}]},
]


def log(*a):
    print(f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}]", *a, flush=True)


def spot_price_usdt_per_whsk(sqrt_price_x96: int) -> float:
    """Pool price = WHSK per USDT; invert to get USDT per WHSK."""
    whsk_per_usdt = (sqrt_price_x96 / Q96) ** 2
    return 1.0 / whsk_per_usdt if whsk_per_usdt else 0.0


def twap_price_usdt_per_whsk(pool, window: int):
    """TWAP over `window` seconds. Returns None if the pool can't observe."""
    try:
        cums, _ = pool.functions.observe([window, 0]).call()
        tick_avg = (cums[1] - cums[0]) / window
        price_whsk_per_usdt = 1.0001 ** tick_avg
        return 1.0 / price_whsk_per_usdt if price_whsk_per_usdt else None
    except Exception as e:
        log(f"TWAP observe failed ({e}); falling back to spot-only")
        return None


def load_state():
    try:
        with open(config.STATE_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"trades": [], "history": [], "pnl_usdt": 0.0}


def save_state(state):
    with open(config.STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def load_commands():
    try:
        with open(config.COMMANDS_FILE) as f:
            cmds = json.load(f)
        os.remove(config.COMMANDS_FILE)
        return cmds
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def apply_commands(w3, vault, account, cmds, runtime):
    """Apply dashboard chat commands. Owner commands need the operator key
    (on testnet the agent key IS the owner key — documented, testnet only)."""
    for cmd in cmds:
        action = cmd.get("action")
        log("command:", cmd)
        try:
            if action == "pause" and vault:
                tx = vault.functions.setPaused(True).build_transaction(
                    {"from": account.address, "nonce": w3.eth.get_transaction_count(account.address)})
                _send(w3, account, tx, "pause vault")
            elif action == "resume" and vault:
                tx = vault.functions.setPaused(False).build_transaction(
                    {"from": account.address, "nonce": w3.eth.get_transaction_count(account.address)})
                _send(w3, account, tx, "resume vault")
            elif action == "set_max_trade_bps" and vault:
                tx = vault.functions.setMaxTradeBps(int(cmd["value"])).build_transaction(
                    {"from": account.address, "nonce": w3.eth.get_transaction_count(account.address)})
                _send(w3, account, tx, f"set max trade {cmd['value']} bps")
            elif action == "set_cooldown" and vault:
                tx = vault.functions.setCooldownSeconds(int(cmd["value"])).build_transaction(
                    {"from": account.address, "nonce": w3.eth.get_transaction_count(account.address)})
                _send(w3, account, tx, f"set cooldown {cmd['value']}s")
            elif action == "reset_peak" and vault:
                tx = vault.functions.resetPeak().build_transaction(
                    {"from": account.address, "nonce": w3.eth.get_transaction_count(account.address)})
                _send(w3, account, tx, "reset peak")
            elif action == "set_trade_size_bps":
                runtime["trade_size_bps"] = int(cmd["value"])
                log(f"trade size now {cmd['value']} bps")
            elif action == "set_deviation_bps":
                runtime["deviation_bps"] = int(cmd["value"])
                log(f"deviation threshold now {cmd['value']} bps")
        except Exception as e:
            log(f"command {action} failed: {e}")


def _send(w3, account, tx, what):
    tx["chainId"] = config.CHAIN_ID
    tx["gas"] = 500_000
    tx["maxFeePerGas"] = w3.to_wei(2, "gwei")
    tx["maxPriorityFeePerGas"] = w3.to_wei(0.1, "gwei")
    signed = account.sign_transaction(tx)
    h = w3.eth.send_raw_transaction(signed.raw_transaction)
    rcpt = w3.eth.wait_for_transaction_receipt(h, timeout=120)
    log(f"{what}: tx {h.hex()} status={rcpt.status}")
    return rcpt


def one_cycle(w3, pool, vault, account, runtime, paper, state):
    sqrt_p, *_ = pool.functions.slot0().call()
    spot = spot_price_usdt_per_whsk(sqrt_p)
    twap = twap_price_usdt_per_whsk(pool, config.TWAP_WINDOW_SECONDS)

    usdt = w3.eth.contract(address=config.USDT, abi=ERC20_ABI)
    whsk = w3.eth.contract(address=config.WHSK, abi=ERC20_ABI)
    vault_addr = vault.address if vault else None
    usdt_bal = usdt.functions.balanceOf(vault_addr).call() if vault else 0
    whsk_bal = whsk.functions.balanceOf(vault_addr).call() if vault else 0
    vault_value = vault.functions.vaultValue().call() / 1e18 if vault else 0.0
    paused = vault.functions.paused().call() if vault else False

    deviation_bps = None
    signal = "hold"
    if twap:
        deviation_bps = int((spot - twap) / twap * 10_000)
        if abs(deviation_bps) >= runtime["deviation_bps"]:
            # WHSK expensive vs TWAP -> sell WHSK for USDT; cheap -> buy WHSK.
            signal = "sell_whsk" if deviation_bps > 0 else "buy_whsk"

    log(f"spot={spot:.6f} USDT/WHSK  twap={twap if twap else 'n/a'}  "
        f"dev={deviation_bps}bps  signal={signal}  "
        f"vault={vault_value:.2f} USDT  paused={paused}")

    trade = None
    if signal != "hold" and not paused:
        token_in = config.WHSK if signal == "sell_whsk" else config.USDT
        balance = whsk_bal if signal == "sell_whsk" else usdt_bal
        amount_in = balance * runtime["trade_size_bps"] // 10_000
        if amount_in > 0:
            if vault and not paper:
                # Fresh quote from the vault; agentMinOut = quote minus 1% slippage.
                quote = vault.functions.quoteFromSpot(token_in, amount_in).call()
                min_out = quote * 99 // 100
                try:
                    tx = vault.functions.executeSwap(token_in, amount_in, min_out).build_transaction(
                        {"from": account.address,
                         "nonce": w3.eth.get_transaction_count(account.address)})
                    rcpt = _send(w3, account, tx,
                                 f"swap {amount_in/1e18:.4f} "
                                 f"{'WHSK' if signal == 'sell_whsk' else 'USDT'}")
                    trade = {"time": datetime.now(timezone.utc).isoformat(),
                             "signal": signal, "amount_in": amount_in / 1e18,
                             "tx": rcpt.transactionHash.hex(), "status": rcpt.status}
                except Exception as e:
                    log(f"swap failed (vault guard may have blocked it): {e}")
                    trade = {"time": datetime.now(timezone.utc).isoformat(),
                             "signal": signal, "amount_in": amount_in / 1e18,
                             "error": str(e)}
            else:
                log(f"PAPER: would {signal} {amount_in/1e18:.4f} "
                    f"{'WHSK' if signal == 'sell_whsk' else 'USDT'}")
                trade = {"time": datetime.now(timezone.utc).isoformat(),
                         "signal": signal, "amount_in": amount_in / 1e18,
                         "paper": True}

    state["last_update"] = datetime.now(timezone.utc).isoformat()
    state["spot"] = spot
    state["twap"] = twap
    state["deviation_bps"] = deviation_bps
    state["signal"] = signal
    state["vault_value_usdt"] = vault_value
    state["usdt_balance"] = usdt_bal / 1e18
    state["whsk_balance"] = whsk_bal / 1e18
    state["paused"] = paused
    state["paper"] = paper
    state["history"].append({"t": state["last_update"], "spot": spot,
                             "twap": twap, "value": vault_value})
    state["history"] = state["history"][-120:]
    if trade:
        state["trades"].append(trade)
        state["trades"] = state["trades"][-50:]
    save_state(state)
    return state


def main():
    ap = argparse.ArgumentParser(description="Aegis trading agent (HSK testnet)")
    ap.add_argument("--paper", action="store_true", help="no key, no tx")
    ap.add_argument("--once", action="store_true", help="single cycle then exit")
    ap.add_argument("--loop", action="store_true", help="run forever")
    args = ap.parse_args()
    if not args.once and not args.loop:
        args.once = True

    w3 = Web3(Web3.HTTPProvider(config.RPC_URL))
    if not w3.is_connected():
        log("ERROR: cannot reach RPC", config.RPC_URL)
        sys.exit(1)
    log(f"connected to HSK testnet (chain {w3.eth.chain_id})")

    pool = w3.eth.contract(address=config.POOL, abi=POOL_ABI)
    vault = None
    account = None
    if config.VAULT_ADDRESS and not args.paper:
        vault = w3.eth.contract(address=config.VAULT_ADDRESS, abi=VAULT_ABI)
        key = os.environ.get("AEGIS_AGENT_KEY")
        if not key:
            log("ERROR: live mode needs AEGIS_AGENT_KEY")
            sys.exit(1)
        account = w3.eth.account.from_key(key)
        log(f"live mode: vault={config.VAULT_ADDRESS} agent={account.address}")
    elif config.VAULT_ADDRESS:
        vault = w3.eth.contract(address=config.VAULT_ADDRESS, abi=VAULT_ABI)
        log(f"paper mode (vault {config.VAULT_ADDRESS} read-only)")
    else:
        log("paper mode (no vault deployed yet — pool signal only)")

    runtime = {"trade_size_bps": config.TRADE_SIZE_BPS,
               "deviation_bps": config.DEVIATION_THRESHOLD_BPS}
    state = load_state()

    while True:
        try:
            cmds = load_commands()
            if cmds and account:
                apply_commands(w3, vault, account, cmds, runtime)
            elif cmds:
                log("commands ignored in paper mode (no key):", cmds)
            one_cycle(w3, pool, vault, account, runtime, args.paper, state)
        except Exception as e:
            log(f"cycle error: {e}")
        if args.once:
            break
        time.sleep(config.POLL_SECONDS)


if __name__ == "__main__":
    main()
