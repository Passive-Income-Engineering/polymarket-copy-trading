#!/usr/bin/env python3
"""
Polymarket Copy Trading Bot
Usage:
  python src/main.py discover         # Find top wallets (single strategy mode)
  python src/main.py discover-multi   # Find wallets for both Fast & Long strategies
  python src/main.py run              # Start copy trading (single strategy mode)
  python src/main.py run-multi        # Start multi-strategy mode (Fast + Long)
"""

import logging
import signal
import sys
import threading

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("trades.log"),
    ],
)
logger = logging.getLogger("main")


def cmd_discover():
    from src.discover import discover_wallets
    wallets = discover_wallets()
    if not wallets:
        print("\n⚠️  No suitable wallets found. Try increasing TOP_WALLETS_COUNT or changing LEADERBOARD_PERIOD.")
        sys.exit(1)
    print(f"\n✅ Found {len(wallets)} wallets to track.")
    print("Run 'python src/main.py run' to start copy trading.")


def cmd_discover_multi():
    from src.discover import discover_multi_strategy_wallets
    fast_wallets, long_wallets = discover_multi_strategy_wallets()
    if not fast_wallets and not long_wallets:
        print("\n⚠️  No suitable wallets found for either strategy.")
        sys.exit(1)


def cmd_run():
    from src.discover import load_wallets
    from src.monitor import monitor_wallets
    from src.trade import get_balance, get_client
    from src.config import (
        MAX_TRADE_USDC, MAX_PORTFOLIO_PCT, MIN_TRADE_USDC,
        MAX_LIQUIDITY_PCT, POLL_INTERVAL, STRATEGY,
    )

    print("🔑 Initializing Polymarket credentials...")
    try:
        get_client()
    except Exception as e:
        print(f"❌ Failed to initialize: {e}")
        sys.exit(1)

    balance = get_balance()
    wallets = load_wallets()

    print(f"""
╔══════════════════════════════════════════════════╗
║        Polymarket Copy Trading Bot               ║
╠══════════════════════════════════════════════════╣
║  Strategy:     {STRATEGY}
║  Balance:      {balance:.2f} USDC
║  Wallets:      {len(wallets)} tracked
║  Max trade:    ${MAX_TRADE_USDC} USDC
║  Portfolio %:  {MAX_PORTFOLIO_PCT*100:.0f}% per trade
║  Min trade:    ${MIN_TRADE_USDC} USDC
║  Liquidity %:  max {MAX_LIQUIDITY_PCT*100:.0f}% of available
║  Poll every:   {POLL_INTERVAL}s
╠══════════════════════════════════════════════════╣
║  Tracked wallets:
""")
    for w in wallets:
        print(f"║    • {w.get('userName', w['proxyWallet'][:10]):<20} PnL=${w.get('pnl', 0):.0f}")
    print("╚══════════════════════════════════════════════════╝\n")

    stop_event = threading.Event()

    def handle_sigint(sig, frame):
        print("\n\n⏹  Stopping bot (Ctrl+C)...")
        stop_event.set()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_sigint)

    monitor_wallets(wallets, stop_event=stop_event)


def cmd_run_multi():
    import os
    import json
    from src.monitor import monitor_multi_strategy
    from src.trade import get_balance, get_client
    from src.config import (
        MAX_TRADE_USDC, MAX_PORTFOLIO_PCT, MIN_TRADE_USDC,
        MAX_LIQUIDITY_PCT, POLL_INTERVAL, MAX_TOTAL_EXPOSURE_PCT,
    )

    print("🔑 Initializing Polymarket credentials...")
    try:
        get_client()
    except Exception as e:
        print(f"❌ Failed to initialize: {e}")
        sys.exit(1)

    # Load wallets for both strategies
    fast_file = os.path.join(os.path.dirname(__file__), '..', 'wallets_fast.json')
    long_file = os.path.join(os.path.dirname(__file__), '..', 'wallets_long.json')
    
    if not os.path.exists(fast_file) or not os.path.exists(long_file):
        print("❌ Wallet files not found. Run 'python src/main.py discover-multi' first.")
        sys.exit(1)
    
    with open(fast_file) as f:
        fast_wallets = json.load(f)
    
    with open(long_file) as f:
        long_wallets = json.load(f)
    
    balance = get_balance()

    print(f"""
╔══════════════════════════════════════════════════╗
║   Polymarket Multi-Strategy Copy Trading Bot    ║
╠══════════════════════════════════════════════════╣
║  Balance:           {balance:.2f} USDC
║  Max trade:         ${MAX_TRADE_USDC} USDC
║  Portfolio %:       {MAX_PORTFOLIO_PCT*100:.0f}% per trade
║  Min trade:         ${MIN_TRADE_USDC} USDC
║  Liquidity %:       max {MAX_LIQUIDITY_PCT*100:.0f}% of available
║  Total exposure %:  max {MAX_TOTAL_EXPOSURE_PCT*100:.0f}% of balance
║  Poll every:        {POLL_INTERVAL}s
╠══════════════════════════════════════════════════╣
║  🏃 FAST STRATEGY (Weekly): {len(fast_wallets)} wallets
""")
    for w in fast_wallets[:5]:  # Show first 5
        print(f"║    • {w.get('userName', w['proxyWallet'][:10]):<20} PnL=${w.get('pnl', 0):.0f}")
    if len(fast_wallets) > 5:
        print(f"║    ... and {len(fast_wallets)-5} more")
    
    print(f"║\n║  🐢 LONG STRATEGY (Monthly): {len(long_wallets)} wallets")
    for w in long_wallets[:5]:  # Show first 5
        print(f"║    • {w.get('userName', w['proxyWallet'][:10]):<20} PnL=${w.get('pnl', 0):.0f}")
    if len(long_wallets) > 5:
        print(f"║    ... and {len(long_wallets)-5} more")
    
    print("╚══════════════════════════════════════════════════╝\n")

    stop_event = threading.Event()

    def handle_sigint(sig, frame):
        print("\n\n⏹  Stopping bot (Ctrl+C)...")
        stop_event.set()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_sigint)

    monitor_multi_strategy(fast_wallets, long_wallets, stop_event=stop_event)


def main():
    valid_commands = ("discover", "discover-multi", "run", "run-multi")
    
    if len(sys.argv) < 2 or sys.argv[1] not in valid_commands:
        print(__doc__)
        sys.exit(1)

    cmd = sys.argv[1]
    if cmd == "discover":
        cmd_discover()
    elif cmd == "discover-multi":
        cmd_discover_multi()
    elif cmd == "run":
        cmd_run()
    elif cmd == "run-multi":
        cmd_run_multi()


if __name__ == "__main__":
    main()
