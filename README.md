# Polymarket Copy Trading Bot

Educational copy-trading bot that mirrors trades from top-PnL Polymarket wallets into your own account at scaled size. Published as the artifact behind a postmortem about why this approach was wrong from the premise.

> Published for educational purposes. Not financial advice. The author lost money running this. Do not run with funds you can't afford to lose.

**Read this first:** [`00-polymarket-copy-trading.md`](00-polymarket-copy-trading.md) — the full writeup of why the bot failed, what it taught me, and the rules I now run my fleet by. The code below is the artifact; the post is the lesson.

## 1. What's in this repo

About 500 lines of Python, no websockets, pure HTTP polling against Polymarket's public Data API and on-chain CLOB. The pieces:

- **Discovery** (`src/discover.py`) — pulls the weekly and monthly leaderboards from `data-api.polymarket.com`, applies quality filters (≥50 trades, ≥5% ROI, active in last 7 days), and produces a shortlist of wallets to follow.
- **Monitor** (`src/monitor.py`) — per-wallet trade polling on a 30-second loop. Diffs each wallet's most recent trades against state to detect new activity.
- **Strategies** (`src/strategies.py`) — `FastStrategy` follows the weekly leaderboard, `LongStrategy` follows the monthly. Both run in parallel against their own wallet shortlists. Exits fire when a majority of the wallets who opened a position have sold it.
- **Sizing** (`src/sizing.py`) — hard caps: $15 per trade, 5% of bankroll per trade, 30% of bankroll total exposure.
- **Trade** (`src/trade.py`) — places Fill-And-Kill orders via `py-clob-client` with a 0.5% price buffer. FAK means: fill at my limit price right now or cancel, nothing rests on the book.
- **Entrypoint** (`bot.py` → `src/main.py`) — CLI with `discover`, `run`, `run-multi`.
- **Daemon wrapper** (`run-daemon.sh`, `start.sh`) — backgrounds the process with auto-restart on crash.

## 2. What's preserved here for educational purposes

The repo deliberately includes a real run's artifacts so you can see what the bot actually *did*, not just what it was supposed to do:

- **`daemon.log`, `trades.log`** — full logs from the overnight run on $260 of real USDC. You can grep for `not enough balance / allowance` to see the exact failure mode the post describes, watch the strategies copying named wallets in real time, and see fill amounts vs. the requested size.
- **`wallets.json`, `wallets_fast.json`, `wallets_long.json`** — the actual wallet shortlists the discovery step produced, with each wallet's PnL, volume, ROI, trade count, and the quality score the filter assigned. Useful for inspecting *which* wallets the leaderboard surfaces and how concentrated their PnL is.
- **`state.json`** — the last-seen trade ID per `(wallet, strategy)` pair. Snapshot from a live run.
- **`portfolio.json`** — the local position tracker (empty on this snapshot, since the post explains why local position tracking turned out to be the wrong abstraction).

No keys, no private addresses, no `.env`. Only public on-chain data and the bot's own logs.

## 3. How to run it

You need a Polygon wallet funded with USDC and a Polymarket account proxied to it.

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# fill in PRIVATE_KEY and PROXY_WALLET in .env
# (POLY_API_KEY/SECRET/PASSPHRASE will auto-derive on first run)
```

Run it:

```bash
# 1. Refresh the wallet shortlists from the leaderboard
python bot.py discover

# 2. Run a single strategy in the foreground
python bot.py run

# Or run Fast + Long strategies in parallel
python bot.py run-multi
```

As a background daemon with auto-restart:

```bash
./run-daemon.sh         # writes bot.pid, streams to daemon.log
kill $(cat bot.pid)     # stop
```

## What you should expect to happen

If you run this as-is, against the live leaderboard, with real money: it will place orders, some will fill, and within hours your spendable balance will drift away from what the bot thinks you have. You will start seeing `not enough balance / allowance` errors. You will not make money. The post explains why — the short version is that Polymarket's matching engine reserves balance against accepted orders before fills settle, the bot does not reconcile against the venue's view of your account, and top-leaderboard wallets are selected for concentrated lucky bets, not repeatable skill.

This is the point. The repo is here so the failure is reproducible and inspectable, not so you have a working bot.

## License

MIT.
