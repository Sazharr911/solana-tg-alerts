# Solana token alert bot (Telegram)

Lightweight bot: watches Solana contract addresses and sends Telegram alerts on
price moves, market-cap milestones, volume spikes, pump.fun→PumpSwap migrations
and large SOL moves of followed wallets.

**Zero dependencies** — Python 3.10+ stdlib only. No pip install, no framework.

## Setup

1. Create a bot with [@BotFather](https://t.me/BotFather) → copy the token.
2. Configure:
   ```bash
   cp .env.example .env
   # .env
   TELEGRAM_TOKEN=123456:ABC-DEF...
   POLL_SEC=30
   WALLET_SEC=60
   ```
3. Run:
   ```bash
   set -a; . ./.env; set +a
   python3 bot.py
   ```
   Or with Docker:
   ```bash
   docker build -t solana-alerts .
   docker run -d --env-file .env -v "$PWD/data:/app/data" solana-alerts
   ```
   Or systemd: copy `solana-alerts.service` to `/etc/systemd/system/`, then
   `systemctl enable --now solana-alerts`.

## Commands

| Command | Description |
|---|---|
| `/add <mint> [alias]` | watch a token by contract address |
| `/del <mint\|alias>` | stop watching |
| `/list` | watchlist with live price/mcap/volume |
| `/wallet <address> [alias]` | alert on wallet SOL moves |
| `/unwallet <address>` | stop watching a wallet |
| `/set price <pct>` | price move threshold (default 15%) |
| `/set volume <x>` | volume spike multiplier (default 4×) |
| `/set mcap 100000,500000` | mcap milestones |
| `/set wsol <sol>` | wallet move threshold (default 0.5 SOL) |
| `/settings` | show thresholds |
| `/status` | pollers and counters |

## Architecture

```
bot.py          long-poll loop, commands, alert fan-out
lib/data.py     DexScreener snapshots + Solana RPC wallet activity
lib/rules.py    alert rules (price %, volume x, mcap milestones, migration, wallet)
tests/selftest.py  live fetch + rule engine check (no token needed)
```

- Token snapshots are batched 30 mints per DexScreener call, so a 30-token
  watchlist costs one request per poll.
- Alerts are deduped: mcap milestones fire once per token; wallet signatures are
  tracked per address.
- Every network call retries with backoff on 429/5xx; handler errors are caught
  per command so one bad message cannot kill the poll loop.
- Watchlists persist to `state.json` (atomic replace on every change).

## Testing

```bash
python3 tests/selftest.py     # hits live APIs, prints snapshot + triggered alerts
```

## Notes

- DexScreener does not expose trade-level data per address, so wallet alerts are
  built from `getSignaturesForAddress` + `getTransaction`. The public RPC prunes
  old blocks; use a private `SOLANA_RPC` for continuous production use (set the
  constant in `lib/data.py` or patch it to read the env var).
- Bonding-curve progress is not part of this bot's scope (that's the dashboard
  bounty); mcap and volume cover the alert requirements here.
