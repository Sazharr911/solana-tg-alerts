#!/usr/bin/env python3
"""Self test: live data fetch + rule engine, no Telegram token needed."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib import data, rules

MINT = "ExFCewAeTp6VFAiH1cY2MLw5jaCBW2h3K77zdsSLpump"   # any live pump.fun token

def main():
    snap = data.token_snapshot([MINT]).get(MINT)
    print("snapshot:", json.dumps(snap, indent=1) if snap else "NO PAIR")
    if not snap:
        return 1
    cfg = rules.merge({"price_pct": 0.001, "vol_spike_x": 0.001, "mcap_milestones": [1], "wallet_min_sol": 0})
    fake_prev = dict(snap)
    fake_prev["price"] = (snap["price"] or 1) * 0.8
    fake_prev["vol5m"] = (snap["vol5m"] or 100) / 10
    fake_prev["dex"] = "pumpfun"
    cur = dict(snap); cur["dex"] = "pumpswap"
    alerts = rules.evaluate(fake_prev, cur, cfg, {})
    print("alerts:", json.dumps(alerts, indent=1))
    w = data.wallet_activity("Vote111111111111111111111111111111111111111", limit=2)
    print("wallet items:", len(w))
    print("OK")
    return 0

if __name__ == "__main__":
    sys.exit(main())
