#!/usr/bin/env python3
"""Aegis dashboard — stdlib-only HTTP server.

Serves dashboard/index.html, /api/state (reads agent/state.json) and
/api/command (keyword-matched chat -> commands.json, consumed by aegis.py).

Usage: python3 server.py [--port 8080]
"""
import argparse
import json
import os
import re
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT_DIR = os.path.join(os.path.dirname(HERE), "agent")
STATE_FILE = os.path.join(AGENT_DIR, "state.json")
COMMANDS_FILE = os.path.join(AGENT_DIR, "commands.json")


def read_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"trades": [], "history": [], "signal": "no data yet"}


def queue_command(action, value=None):
    cmds = []
    try:
        with open(COMMANDS_FILE) as f:
            cmds = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    cmds.append({"action": action, **({"value": value} if value is not None else {})})
    with open(COMMANDS_FILE, "w") as f:
        json.dump(cmds, f)


def interpret(text):
    """Keyword-match chat text to an agent command. Returns (reply, action, value)."""
    t = text.strip().lower()
    s = read_state()
    # --- Commands first: "set max trade 5%" contains the word "trade",
    # so the trade-history query must NOT be checked before these.
    if re.search(r"\bresume\b|unpause", t):
        return ("Resuming the agent — vault unpaused.", "resume", None)
    if re.search(r"\bpause\b|stop trading|halt", t):
        return ("Pausing the agent — vault paused, no more trades until resume.",
                "pause", None)
    m = re.search(r"max trade\s+(\d+(?:\.\d+)?)\s*%", t)
    if m:
        bps = int(float(m.group(1)) * 100)
        return (f"Max trade size set to {m.group(1)}% of vault balance.",
                "set_max_trade_bps", bps)
    m = re.search(r"cooldown\s+(\d+)\s*s", t)
    if m:
        return (f"Cooldown set to {m.group(1)}s between trades.",
                "set_cooldown", int(m.group(1)))
    m = re.search(r"trade size\s+(\d+(?:\.\d+)?)\s*%", t)
    if m:
        bps = int(float(m.group(1)) * 100)
        return (f"Trade size set to {m.group(1)}% of the input-token balance.",
                "set_trade_size_bps", bps)
    m = re.search(r"deviation\s+(\d+(?:\.\d+)?)\s*%", t)
    if m:
        bps = int(float(m.group(1)) * 100)
        return (f"Deviation threshold set to {m.group(1)}%.",
                "set_deviation_bps", bps)
    if re.search(r"\breset peak\b", t):
        return ("Peak reset — the drawdown circuit breaker re-arms from today's value.",
                "reset_peak", None)
    # --- Queries.
    if re.search(r"\bstatus\b", t):
        return (f"Spot {s.get('spot')} USDT/WHSK, TWAP {s.get('twap')}, "
                f"signal {s.get('signal')}, vault {s.get('vault_value_usdt')} USDT, "
                f"{'paused' if s.get('paused') else 'running'}.", None, None)
    if re.search(r"\bpnl\b|profit|loss", t):
        return (f"Vault value {s.get('vault_value_usdt')} USDT. "
                f"{len(s.get('trades', []))} trades recorded so far.", None, None)
    if re.search(r"\btrades?\b", t):
        tr = s.get("trades", [])
        if not tr:
            return ("No trades yet.", None, None)
        last = tr[-1]
        return (f"Last trade: {last.get('signal')} {last.get('amount_in')} "
                f"at {last.get('time', '')[:19]}. {len(tr)} total.", None, None)
    if re.search(r"\bhelp\b", t):
        return ("Try: status, pnl, trades, pause, resume, set max trade 5%, "
                "set cooldown 120s, set trade size 3%, set deviation 3%, reset peak.",
                None, None)
    return ("I didn't understand that. Try: status, pause, resume, or help.",
            None, None)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=HERE, **kw)

    def do_GET(self):
        if self.path == "/api/state":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(read_state()).encode())
        else:
            super().do_GET()

    def do_POST(self):
        if self.path == "/api/command":
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n) or b"{}")
            reply, action, value = interpret(body.get("text", ""))
            if action:
                queue_command(action, value)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"reply": reply}).encode())
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *a):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8080)
    args = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Aegis dashboard at http://127.0.0.1:{args.port}/")
    srv.serve_forever()


if __name__ == "__main__":
    main()
