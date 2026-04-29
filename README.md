# Polymarket Copy Trading Bot

Educational copy-trading bot that mirrors trades from top-PnL Polymarket wallets into your own account at scaled size.

The full backstory of why this approach was wrong from the premise — and what I learned from running it overnight on real money — is in [`00-polymarket-copy-trading.md`](00-polymarket-copy-trading.md). **Read that first.**

> Published for educational purposes. Not financial advice. Do not run with funds you can't afford to lose.

## What it does

- Discovers top wallets from the Polymarket leaderboard via the public Data API.
- Polls each wallet's recent activity and mirrors new BUY/SELL trades into your account at a scaled size.
- Supports multiple strategies (e.g. `FastStrategy`, `LongStrategy`) running in parallel against different wallet shortlists.

## Files

- `bot.py` — entrypoint wrapper (`python bot.py <command>`).
- `src/main.py` — CLI: `discover`, `run`, `run-multi`.
- `src/discover.py` — leaderboard scrape + wallet ranking.
- `src/monitor.py` — per-wallet trade polling.
- `src/strategies.py` — copy logic for each strategy.
- `src/sizing.py` — position sizing.
- `src/trade.py` — CLOB order placement (py-clob-client).
- `src/config.py` — env + constants.
- `wallets*.json` — discovered wallet shortlists.
- `state.json` — last-seen trade ID per (wallet, strategy).
- `portfolio.json` — local position tracking.
- `daemon.log`, `trades.log` — example logs from a real run.

## Setup

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# fill in PRIVATE_KEY and PROXY_WALLET in .env
```

## Run

```bash
# 1. Discover top wallets (writes wallets.json)
python bot.py discover

# 2. Run the bot (single strategy)
python bot.py run

# Or run multiple strategies in parallel
python bot.py run-multi
```

To run as a background daemon with auto-restart:

```bash
./run-daemon.sh         # starts, writes bot.pid + daemon.log
kill $(cat bot.pid)     # stop
```

## Caveats (please read the post)

- Polymarket's matching engine accepts orders before they show up in your spendable balance, so naive "size = scaled wallet trade" will exhaust your allowance and start failing with `not enough balance / allowance` errors.
- Wallets at the top of the leaderboard are often there because of a single concentrated bet, not repeatable skill — copying them is selection bias, not alpha.
- The bot does not reconcile against Polymarket's view of your positions. The post explains why that is the central failure.

## License

MIT — do whatever you want, but you own the consequences.
