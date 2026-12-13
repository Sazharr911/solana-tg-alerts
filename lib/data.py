"""Data sources: DexScreener (price/mcap/volume) and Solana RPC (wallet txs).

Stdlib only, so the bot stays lightweight (no pip installs required).
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
import urllib.error

DS = "https://api.dexscreener.com"
RPC = os.environ.get("SOLANA_RPC", "https://api.mainnet-beta.solana.com")
UA = "solana-tg-alerts/1.0"


def _get(url: str, tries: int = 3, timeout: int = 20):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 429:
                time.sleep(1.5 * (i + 1))
                continue
            raise
        except Exception as e:  # network hiccup
            last = e
            time.sleep(0.8 * (i + 1))
    raise last  # type: ignore[misc]


def rpc(method: str, params: list, timeout: int = 25):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    req = urllib.request.Request(RPC, data=body, headers={"content-type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read())
    if "error" in d:
        raise RuntimeError(f"{method}: {d['error'].get('message')}")
    return d["result"]


def token_snapshot(mints: list[str]) -> dict[str, dict]:
    """Batch price/mcap/volume snapshot for up to 30 mints per call."""
    out: dict[str, dict] = {}
    for i in range(0, len(mints), 30):
        chunk = mints[i:i + 30]
        d = _get(f"{DS}/latest/dex/tokens/{','.join(chunk)}")
        for p in d.get("pairs") or []:
            mint = (p.get("baseToken") or {}).get("address")
            if not mint:
                continue
            prev = out.get(mint)
            # keep the deepest pair per token
            if prev and (prev.get("liq") or 0) >= (p.get("liquidity", {}) or {}).get("usd", 0):
                continue
            out[mint] = {
                "mint": mint,
                "symbol": (p.get("baseToken") or {}).get("symbol"),
                "name": (p.get("baseToken") or {}).get("name"),
                "dex": p.get("dexId"),
                "pair": p.get("pairAddress"),
                "price": _num(p.get("priceUsd")),
                "mcap": _num(p.get("marketCap") or p.get("fdv")),
                "liq": _num((p.get("liquidity") or {}).get("usd")),
                "vol5m": _num((p.get("volume") or {}).get("m5")),
                "vol1h": _num((p.get("volume") or {}).get("h1")),
                "buys5m": ((p.get("txns") or {}).get("m5") or {}).get("buys", 0),
                "sells5m": ((p.get("txns") or {}).get("m5") or {}).get("sells", 0),
                "pct5m": _num((p.get("priceChange") or {}).get("m5")),
                "pct1h": _num((p.get("priceChange") or {}).get("h1")),
                "url": p.get("url"),
            }
    return out


def _num(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def wallet_activity(address: str, limit: int = 5) -> list[dict]:
    """Recent signatures for a wallet with SOL movement where available."""
    sigs = rpc("getSignaturesForAddress", [address, {"limit": limit}])
    out = []
    for s in sigs or []:
        item = {"sig": s["signature"], "slot": s.get("slot"), "err": s.get("err")}
        try:
            tx = rpc("getTransaction", [s["signature"], {"maxSupportedTransactionVersion": 1, "encoding": "jsonParsed"}])
            if tx:
                meta = tx.get("meta") or {}
                pre = (meta.get("preBalances") or [0])[0]
                post = (meta.get("postBalances") or [0])[0]
                item["sol_delta"] = round((post - pre) / 1e9, 6)
                item["fee"] = (meta.get("fee") or 0) / 1e9
                item["block_time"] = meta.get("blockTime")
        except Exception:
            pass
        out.append(item)
    return out
