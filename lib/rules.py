"""Alert rules: price %, mcap milestones, volume spikes, wallet moves."""
from __future__ import annotations


DEFAULTS = {
    "price_pct": 15.0,        # abs % move over the poll window
    "vol_spike_x": 4.0,       # 5m volume vs previous poll
    "vol_min_usd": 5000.0,
    "mcap_milestones": [100_000, 500_000, 1_000_000, 5_000_000],
    "wallet_min_sol": 0.5,
}


def merge(settings: dict) -> dict:
    out = dict(DEFAULTS)
    out.update({k: v for k, v in (settings or {}).items() if v is not None})
    return out


def evaluate(prev: dict | None, cur: dict, cfg: dict, fired: dict) -> list[dict]:
    """Return alert dicts. `fired` dedupes milestones per mint (mutated)."""
    alerts: list[dict] = []
    mint = cur["mint"]
    sym = cur.get("symbol") or mint[:6]

    if prev:
        p0, p1 = prev.get("price"), cur.get("price")
        if p0 and p1:
            pct = (p1 - p0) / p0 * 100
            if abs(pct) >= cfg["price_pct"]:
                alerts.append({
                    "kind": "price", "mint": mint, "symbol": sym,
                    "pct": pct, "from": p0, "to": p1,
                })

        v0, v1 = prev.get("vol5m"), cur.get("vol5m")
        if v0 and v1 and v1 >= cfg["vol_min_usd"] and v1 > v0 * cfg["vol_spike_x"]:
            alerts.append({
                "kind": "volume", "mint": mint, "symbol": sym,
                "vol5m": v1, "ratio": v1 / v0,
            })

    mcap = cur.get("mcap")
    if mcap:
        for ms in sorted(cfg["mcap_milestones"]):
            key = f"{mint}:mcap:{ms}"
            if mcap >= ms and not fired.get(key):
                fired[key] = True
                alerts.append({"kind": "mcap", "mint": mint, "symbol": sym, "mcap": mcap, "milestone": ms})

    if prev and prev.get("dex") == "pumpfun" and cur.get("dex") == "pumpswap":
        alerts.append({"kind": "migration", "mint": mint, "symbol": sym})

    return alerts


def wallet_alerts(prev_sigs: set, items: list[dict], cfg: dict) -> list[dict]:
    alerts = []
    for it in items:
        if it["sig"] in prev_sigs:
            continue
        d = it.get("sol_delta")
        if d is None or abs(d) < cfg["wallet_min_sol"]:
            continue
        alerts.append({"kind": "wallet", "sig": it["sig"], "sol": d, "err": it.get("err")})
    return alerts
