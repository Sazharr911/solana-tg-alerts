#!/usr/bin/env python3
"""Solana token alert bot for Telegram.

Stdlib only: no pip installs, no framework. Long-polls the Bot API.
Run: TELEGRAM_TOKEN=123:abc python3 bot.py
"""
from __future__ import annotations

import json
import os
import signal
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import data, rules  # noqa: E402

TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
POLL_SEC = int(os.environ.get("POLL_SEC", "30"))
WALLET_SEC = int(os.environ.get("WALLET_SEC", "60"))
API = f"https://api.telegram.org/bot{TOKEN}"
STATE_PATH = Path(os.environ.get("STATE_PATH", Path(__file__).with_name("state.json")))
MAX_TOKENS_PER_CHAT = 30

HELP = """*Solana token alerts*

/add <mint> [alias] — watch a token (contract address)
/del <mint|alias> — stop watching
/list — your watchlist
/wallet <address> — alert on large SOL moves of a wallet
/unwallet <address> — stop watching wallet

/set price <pct> — price move threshold (%)
/set volume <x> — volume spike multiplier
/set mcap <list> — milestones, e.g. /set mcap 100000,500000
/settings — show current thresholds
/status — poller health

Data: DexScreener + Solana RPC. Alerts fire on price %, volume spikes,
mcap milestones, pump.fun→PumpSwap migrations and wallet SOL moves."""

state = {"chats": {}}
if STATE_PATH.exists():
    try:
        state = json.loads(STATE_PATH.read_text())
    except Exception as e:
        print("state load failed:", e, file=sys.stderr)

def save():
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(STATE_PATH)

def chat_cfg(chat_id: int) -> dict:
    c = state["chats"].setdefault(str(chat_id), {"tokens": {}, "wallets": {}, "settings": {}})
    c.setdefault("tokens", {})
    c.setdefault("wallets", {})
    c.setdefault("settings", {})
    return c

# ---------------- Telegram helpers ----------------
def api(method: str, payload: dict | None = None, timeout: int = 40):
    url = f"{API}/{method}"
    if payload is None:
        req = urllib.request.Request(url, headers={"User-Agent": "solana-tg-alerts"})
    else:
        req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                     headers={"content-type": "application/json", "User-Agent": "solana-tg-alerts"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())

def send(chat_id: int, text: str, markdown: bool = True):
    payload = {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
    if markdown:
        payload["parse_mode"] = "Markdown"
    try:
        api("sendMessage", payload)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:200]
        print("send failed", e.code, body, file=sys.stderr)
    except Exception as e:
        print("send failed", e, file=sys.stderr)

def fmt_usd(v):
    if v is None:
        return "—"
    if v >= 1e9: return f"${v/1e9:.2f}B"
    if v >= 1e6: return f"${v/1e6:.2f}M"
    if v >= 1e3: return f"${v/1e3:.1f}k"
    return f"${v:.0f}"

def fmt_price(v):
    if v is None: return "—"
    return f"${v:.8f}".rstrip("0").rstrip(".")

# ---------------- Commands ----------------
def cmd_start(chat_id, args):
    send(chat_id, "👋 *Solana alert bot*\n\n" + HELP)

def cmd_add(chat_id, args):
    if not args:
        return send(chat_id, "Usage: `/add <mint> [alias]`")
    mint, alias = args[0], (args[1] if len(args) > 1 else None)
    c = chat_cfg(chat_id)
    if len(c["tokens"]) >= MAX_TOKENS_PER_CHAT:
        return send(chat_id, f"Watchlist penuh ({MAX_TOKENS_PER_CHAT}). Hapus dulu.")
    c["tokens"][mint] = alias or mint[:6]
    save()
    snap = data.token_snapshot([mint]).get(mint)
    if not snap:
        return send(chat_id, f"Added `{mint}` — belum ada pair terdeteksi (token baru?). Alert aktif begitu pair muncul.")
    send(chat_id, f"✅ Watching *{snap['symbol']}* `{mint[:8]}…`\nprice {fmt_price(snap['price'])} · mcap {fmt_usd(snap['mcap'])} · dex {snap['dex']}")

def cmd_del(chat_id, args):
    if not args:
        return send(chat_id, "Usage: `/del <mint|alias>`")
    c = chat_cfg(chat_id)
    key = args[0]
    if key in c["tokens"]:
        c["tokens"].pop(key)
        save()
        return send(chat_id, f"Removed `{key}`")
    for m, a in list(c["tokens"].items()):
        if a.lower() == key.lower():
            c["tokens"].pop(m); save()
            return send(chat_id, f"Removed *{a}*")
    send(chat_id, "Tidak ada di watchlist.")

def cmd_list(chat_id, args):
    c = chat_cfg(chat_id)
    if not c["tokens"]:
        return send(chat_id, "Watchlist kosong. Tambah dengan `/add <mint>`.")
    mints = list(c["tokens"])
    snaps = data.token_snapshot(mints)
    lines = ["*Watchlist*"]
    for m, alias in c["tokens"].items():
        s = snaps.get(m) or {}
        lines.append(f"• *{alias}* `{m[:6]}…` — {fmt_price(s.get('price'))} · {fmt_usd(s.get('mcap'))} · 5m {fmt_usd(s.get('vol5m') or s.get('vol1h'))}")
    send(chat_id, "\n".join(lines))

def cmd_wallet(chat_id, args):
    if not args:
        return send(chat_id, "Usage: `/wallet <solana_address> [alias]`")
    addr = args[0]
    c = chat_cfg(chat_id)
    c["wallets"][addr] = args[1] if len(args) > 1 else addr[:6]
    save()
    send(chat_id, f"👁 Watching wallet `{addr[:8]}…` (moves ≥ {c['settings'].get('wallet_min_sol', rules.DEFAULTS['wallet_min_sol'])} SOL)")

def cmd_unwallet(chat_id, args):
    if not args:
        return send(chat_id, "Usage: `/unwallet <address>`")
    c = chat_cfg(chat_id)
    if c["wallets"].pop(args[0], None):
        save(); return send(chat_id, "Wallet removed.")
    send(chat_id, "Wallet tidak ditemukan.")

def cmd_set(chat_id, args):
    c = chat_cfg(chat_id)
    if len(args) < 2:
        return send(chat_id, "Usage: `/set price 15` · `/set volume 4` · `/set mcap 100000,500000` · `/set wsol 0.5`")
    key, val = args[0].lower(), args[1]
    try:
        if key == "price":
            c["settings"]["price_pct"] = float(val)
        elif key == "volume":
            c["settings"]["vol_spike_x"] = float(val)
        elif key == "mcap":
            c["settings"]["mcap_milestones"] = [int(x) for x in val.split(",") if x.strip()]
        elif key in ("wsol", "wallet"):
            c["settings"]["wallet_min_sol"] = float(val)
        else:
            return send(chat_id, "Unknown key. Pakai price | volume | mcap | wsol.")
    except ValueError:
        return send(chat_id, "Nilai tidak valid.")
    save()
    cmd_settings(chat_id, [])

def cmd_settings(chat_id, args):
    c = chat_cfg(chat_id)
    cfg = rules.merge(c["settings"])
    send(chat_id, "*Settings*\n"
         f"price move ≥ {cfg['price_pct']}%\n"
         f"volume spike ≥ {cfg['vol_spike_x']}× (min {fmt_usd(cfg['vol_min_usd'])})\n"
         f"mcap milestones: {', '.join(fmt_usd(m) for m in cfg['mcap_milestones'])}\n"
         f"wallet move ≥ {cfg['wallet_min_sol']} SOL")

def cmd_status(chat_id, args):
    c = chat_cfg(chat_id)
    send(chat_id, f"*Status*\nwatchlist {len(c['tokens'])} · wallets {len(c['wallets'])}\n"
                 f"poll {POLL_SEC}s · wallet {WALLET_SEC}s\nuptime {int(time.time()-STARTED)}s")

COMMANDS = {
    "/start": cmd_start, "/help": cmd_start, "/add": cmd_add, "/del": cmd_del, "/remove": cmd_del,
    "/list": cmd_list, "/wallet": cmd_wallet, "/unwallet": cmd_unwallet,
    "/set": cmd_set, "/settings": cmd_settings, "/status": cmd_status,
}

def handle_update(u: dict):
    msg = u.get("message") or u.get("edited_message")
    if not msg:
        return
    chat_id = msg["chat"]["id"]
    text = (msg.get("text") or "").strip()
    if not text.startswith("/"):
        return
    parts = text.split()
    cmd = parts[0].split("@")[0].lower()
    handler = COMMANDS.get(cmd)
    if not handler:
        return send(chat_id, "Command tidak dikenal. `/help`")
    chat_cfg(chat_id)
    try:
        handler(chat_id, parts[1:])
    except Exception as e:
        print("handler error", cmd, e, file=sys.stderr)
        send(chat_id, f"⚠️ Error: {e}")

# ---------------- Alert loop ----------------
def broadcast(alert_text: str):
    for cid in list(state["chats"]):
        try:
            send(int(cid), alert_text)
        except Exception as e:
            print("broadcast fail", cid, e, file=sys.stderr)

def token_loop():
    prev: dict[tuple, dict] = {}
    fired: dict[str, bool] = {}
    while True:
        try:
            mints = sorted({m for c in state["chats"].values() for m in c.get("tokens", {})})
            snaps = data.token_snapshot(mints) if mints else {}
            for cid, c in list(state["chats"].items()):
                cfg = rules.merge(c.get("settings"))
                for mint in list(c.get("tokens", {})):
                    cur = snaps.get(mint)
                    if not cur:
                        continue
                    key = (cid, mint)
                    alerts = rules.evaluate(prev.get(key), cur, cfg, fired)
                    for a in alerts:
                        if a["kind"] == "price":
                            arrow = "📈" if a["pct"] > 0 else "📉"
                            send(int(cid), f"{arrow} *{a['symbol']}* {a['pct']:+.1f}%\n{fmt_price(a['from'])} → {fmt_price(a['to'])}")
                        elif a["kind"] == "volume":
                            send(int(cid), f"🔊 *{a['symbol']}* volume spike {a['ratio']:.1f}×\n5m {fmt_usd(a['vol5m'])}")
                        elif a["kind"] == "mcap":
                            send(int(cid), f"🎯 *{a['symbol']}* crossed {fmt_usd(a['milestone'])} mcap")
                        elif a["kind"] == "migration":
                            send(int(cid), f"🚀 *{a['symbol']}* migrated pump.fun → PumpSwap")
                    prev[key] = cur
        except Exception as e:
            print("token_loop", e, file=sys.stderr)
        time.sleep(POLL_SEC)

def wallet_loop():
    seen: dict[str, set] = {}
    while True:
        try:
            wallets = sorted({w for c in state["chats"].values() for w in c.get("wallets", {})})
            for w in wallets:
                items = data.wallet_activity(w, limit=5)
                for cid, c in list(state["chats"].items()):
                    if w not in c.get("wallets", {}):
                        continue
                    cfg = rules.merge(c.get("settings"))
                    fresh = rules.wallet_alerts(seen.get(w, set()), items, cfg)
                    for a in fresh:
                        emoji = "🟢" if a["sol"] > 0 else "🔴"
                        send(int(cid), f"{emoji} wallet `{w[:6]}…` {a['sol']:+.3f} SOL\n`{a['sig'][:16]}…`")
                seen[w] = {i["sig"] for i in items} | seen.get(w, set())
        except Exception as e:
            print("wallet_loop", e, file=sys.stderr)
        time.sleep(WALLET_SEC)

def poll_loop():
    offset = None
    while True:
        try:
            params = {"timeout": 25, "allowed_updates": ["message", "edited_message"]}
            if offset is not None:
                params["offset"] = offset
            d = api("getUpdates", params, timeout=40)
            for u in d.get("result", []):
                offset = u["update_id"] + 1
                handle_update(u)
        except urllib.error.HTTPError as e:
            print("getUpdates http", e.code, e.read().decode(errors="replace")[:200], file=sys.stderr)
            time.sleep(3)
        except Exception as e:
            print("getUpdates", e, file=sys.stderr)
            time.sleep(3)

STARTED = time.time()

def main():
    if not TOKEN:
        print("TELEGRAM_TOKEN belum di-set. Buat bot lewat @BotFather lalu:\n"
              "  export TELEGRAM_TOKEN=123456:ABC...\n  python3 bot.py", file=sys.stderr)
        return 2
    me = api("getMe")
    print(f"bot @{me['result']['username']} jalan. poll {POLL_SEC}s / wallet {WALLET_SEC}s")
    signal.signal(signal.SIGINT, lambda *_: sys.exit(0))
    import threading
    threading.Thread(target=token_loop, daemon=True).start()
    threading.Thread(target=wallet_loop, daemon=True).start()
    poll_loop()
    return 0

if __name__ == "__main__":
    sys.exit(main())
