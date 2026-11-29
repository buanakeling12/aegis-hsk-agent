#!/usr/bin/env python3
"""Fund the AegisVault on HSK testnet (chain 133) — scaled to a 0.1 HSK faucet drip.
Testnet ONLY. Reads the burner key from .deployer.key (chmod 600, never printed).

Steps:
  1. Wrap 0.05 HSK -> WHSK
  2. Swap 0.025 WHSK -> USDT on HSKSwap router (fee 500, minOut 1.8 USDT)
  3. Approve vault for WHSK + USDT, deposit() both
  4. Keep ~0.047 HSK as gas reserve; print all tx hashes + final balances.
"""
import json
import os
import sys

from web3 import Web3

HERE = os.path.dirname(os.path.abspath(__file__))
RPC = "https://testnet.hsk.xyz"
VAULT = "0xBe7F0ae88Bf9d58e84d9358368E379790A694203"
ROUTER = "0xa6914E66690c6794244B5f66a09eAEbf66254237"
WHSK = "0xCA8aAceEC5Db1e91B9Ed3a344bA026c4a2B3ebF6"
USDT = "0x98B6173A8B7DFc52ce8bc88f1184a918A1CCaa4F"

WRAP_AMOUNT = 50_000_000_000_000_000      # 0.05 HSK
SWAP_IN = 25_000_000_000_000_000          # 0.025 WHSK
MIN_OUT = 1_800_000_000_000_000_000       # 1.8 USDT (~8% slippage tolerance)

ERC20_ABI = json.loads("""[
 {"name":"approve","type":"function","stateMutability":"nonpayable",
  "inputs":[{"name":"spender","type":"address"},{"name":"amount","type":"uint256"}],"outputs":[{"name":"","type":"bool"}]},
 {"name":"balanceOf","type":"function","stateMutability":"view",
  "inputs":[{"name":"account","type":"address"}],"outputs":[{"name":"","type":"uint256"}]},
 {"name":"decimals","type":"function","stateMutability":"view","inputs":[],"outputs":[{"name":"","type":"uint8"}]}
]""")
WHSK_ABI = ERC20_ABI + json.loads("""[
 {"name":"deposit","type":"function","stateMutability":"payable","inputs":[],"outputs":[]}
]""")
ROUTER_ABI = json.loads("""[
 {"name":"exactInputSingle","type":"function","stateMutability":"payable",
  "inputs":[{"name":"params","type":"tuple","components":[
    {"name":"tokenIn","type":"address"},{"name":"tokenOut","type":"address"},
    {"name":"fee","type":"uint24"},{"name":"recipient","type":"address"},
    {"name":"amountIn","type":"uint256"},
    {"name":"amountOutMinimum","type":"uint256"},{"name":"sqrtPriceLimitX96","type":"uint160"}]}],
  "outputs":[{"name":"amountOut","type":"uint256"}]}
]""")
VAULT_ABI = json.loads("""[
 {"name":"deposit","type":"function","stateMutability":"nonpayable",
  "inputs":[{"name":"token","type":"address"},{"name":"amount","type":"uint256"}],"outputs":[]},
 {"name":"vaultValue","type":"function","stateMutability":"view","inputs":[],"outputs":[{"name":"","type":"uint256"}]},
 {"name":"paused","type":"function","stateMutability":"view","inputs":[],"outputs":[{"name":"","type":"bool"}]}
]""")


def main():
    with open(os.path.join(HERE, ".deployer.key")) as f:
        key = f.read().strip()
    w3 = Web3(Web3.HTTPProvider(RPC))
    assert w3.is_connected(), "RPC not reachable"
    acct = w3.eth.account.from_key(key)
    addr = acct.address
    print(f"burner: {addr}")
    print(f"HSK balance: {w3.eth.get_balance(addr) / 1e18:.6f}")
    nonce = w3.eth.get_transaction_count(addr)
    chain_id = 133

    def send(fn, value=0):
        nonlocal nonce
        tx = fn.build_transaction({
            "from": addr, "nonce": nonce, "chainId": chain_id,
            "gasPrice": w3.eth.gas_price, "value": value,
        })
        tx["gas"] = w3.eth.estimate_gas(tx)
        signed = acct.sign_transaction(tx)
        h = w3.eth.send_raw_transaction(signed.raw_transaction)
        nonce += 1
        rcpt = w3.eth.wait_for_transaction_receipt(h, timeout=120)
        assert rcpt["status"] == 1, f"tx failed: {h.hex()}"
        print(f"  tx {h.hex()} status=1 gasUsed={rcpt['gasUsed']}")
        return h.hex(), rcpt

    whsk = w3.eth.contract(address=WHSK, abi=WHSK_ABI)
    usdt = w3.eth.contract(address=USDT, abi=ERC20_ABI)
    router = w3.eth.contract(address=ROUTER, abi=ROUTER_ABI)
    vault = w3.eth.contract(address=VAULT, abi=VAULT_ABI)

    print("1) wrap HSK -> WHSK (only the shortfall vs 0.05 WHSK target)")
    hsk_bal = w3.eth.get_balance(addr)
    whsk_bal = whsk.functions.balanceOf(addr).call()
    GAS_RESERVE = 40_000_000_000_000_000  # keep ~0.04 HSK for gas
    target_whsk = 50_000_000_000_000_000   # 0.05 WHSK
    if whsk_bal < target_whsk:
        wrap_amt = min(target_whsk - whsk_bal, hsk_bal - GAS_RESERVE)
        assert wrap_amt > 0, "not enough HSK to wrap after gas reserve"
        send(whsk.functions.deposit(), value=wrap_amt)
    print(f"   WHSK balance: {whsk.functions.balanceOf(addr).call() / 1e18:.6f}")

    print("2) approve router + swap 0.025 WHSK -> USDT")
    send(whsk.functions.approve(ROUTER, SWAP_IN))
    # NOTE: HSKSwap's SwapRouter02 (swap-router-contracts) has NO deadline in
    # the swap params — deadline lives in multicall, not here.
    params = (WHSK, USDT, 500, addr, SWAP_IN, MIN_OUT, 0)
    h, _ = send(router.functions.exactInputSingle(params))
    usdt_bal = usdt.functions.balanceOf(addr).call()
    whsk_bal = whsk.functions.balanceOf(addr).call()
    print(f"   USDT received: {usdt_bal / 1e18:.6f}  WHSK left: {whsk_bal / 1e18:.6f}")

    print("3) approve vault + deposit WHSK")
    send(whsk.functions.approve(VAULT, whsk_bal))
    send(vault.functions.deposit(WHSK, whsk_bal))
    print("4) approve vault + deposit USDT")
    send(usdt.functions.approve(VAULT, usdt_bal))
    send(vault.functions.deposit(USDT, usdt_bal))

    print("=== final ===")
    print(f"vault WHSK: {whsk.functions.balanceOf(VAULT).call() / 1e18:.6f}")
    print(f"vault USDT: {usdt.functions.balanceOf(VAULT).call() / 1e18:.6f}")
    print(f"vault value (USDT): {vault.functions.vaultValue().call() / 1e18:.6f}")
    print(f"vault paused: {vault.functions.paused().call()}")
    print(f"burner HSK left: {w3.eth.get_balance(addr) / 1e18:.6f}")
    print(f"burner WHSK left: {whsk.functions.balanceOf(addr).call() / 1e18:.6f}")
    print(f"burner USDT left: {usdt.functions.balanceOf(addr).call() / 1e18:.6f}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"FUND FAILED: {e}", file=sys.stderr)
        sys.exit(1)
