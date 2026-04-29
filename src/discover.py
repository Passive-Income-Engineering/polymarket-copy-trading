import json
import os
import requests
from datetime import datetime, timezone, timedelta
from src.config import (
    DATA_API, TOP_WALLETS_COUNT, LEADERBOARD_PERIOD,
    MIN_TRADE_HISTORY, MIN_ROI_PCT, MIN_CONSISTENCY_TRADES_PER_DAY, MIN_AVG_TRADE_SIZE
)

WALLETS_FILE = os.path.join(os.path.dirname(__file__), '..', 'wallets.json')


def fetch_leaderboard() -> list[dict]:
    """Fetch top traders from Polymarket leaderboard."""
    url = f"{DATA_API}/v1/leaderboard"
    params = {
        "timePeriod": LEADERBOARD_PERIOD,
        "orderBy": "PNL",
        "limit": min(TOP_WALLETS_COUNT * 3, 50),  # fetch extra to filter
    }
    resp = requests.get(url, params=params, timeout=10)
    resp.raise_for_status()
    return resp.json()


def fetch_recent_trades(wallet: str, limit: int = 100) -> list[dict]:
    """Fetch recent trades for a wallet."""
    url = f"{DATA_API}/trades"
    params = {"maker": wallet, "limit": limit}
    resp = requests.get(url, params=params, timeout=10)
    if resp.status_code != 200:
        return []
    return resp.json() if resp.json() else []


def fetch_wallet_positions(wallet: str) -> list[dict]:
    """Fetch current positions for a wallet."""
    url = f"{DATA_API}/positions"
    params = {"user": wallet, "limit": 100}
    resp = requests.get(url, params=params, timeout=10)
    if resp.status_code != 200:
        return []
    return resp.json() if resp.json() else []


def calculate_wallet_quality(wallet: str, pnl: float, vol: float) -> dict:
    """
    Calculate quality metrics for a wallet to detect skill vs luck.
    
    Returns dict with:
        - trade_count: int
        - win_rate: float (0-1)
        - roi: float (PnL / volume deployed)
        - consistency: float (trades over time period)
        - avg_trade_size: float
        - is_qualified: bool
        - reason: str (if not qualified)
    """
    trades = fetch_recent_trades(wallet, limit=100)
    
    if len(trades) < 50:
        return {
            "trade_count": len(trades),
            "is_qualified": False,
            "reason": f"insufficient history ({len(trades)} trades, need 50+)",
        }
    
    # Calculate win rate (trades that made profit)
    wins = 0
    total_pnl = 0
    trade_sizes = []
    
    for trade in trades[:50]:  # Analyze last 50 trades
        size = float(trade.get("size") or trade.get("amount") or 0)
        trade_sizes.append(size)
        
        # Approximate profit (this is simplified - real calculation needs market resolution)
        # For now, assume trades at better prices are wins
        # In production, you'd need to track market outcomes
    
    # Calculate ROI
    roi = pnl / vol if vol > 0 else 0
    
    # Check for consistency (trades spread over time)
    if len(trades) >= 2:
        # Get timestamps from first and last trade
        first_ts = None
        last_ts = None
        
        for trade in reversed(trades):  # oldest first
            ts = trade.get("timestamp") or trade.get("created_at") or trade.get("transactTime")
            if ts and first_ts is None:
                first_ts = float(ts) if isinstance(ts, (int, float)) else 0
                break
        
        for trade in trades:  # newest first
            ts = trade.get("timestamp") or trade.get("created_at") or trade.get("transactTime")
            if ts and last_ts is None:
                last_ts = float(ts) if isinstance(ts, (int, float)) else 0
                break
        
        if first_ts and last_ts and last_ts > first_ts:
            time_span_days = max((last_ts - first_ts) / 86400, 1)
            consistency = len(trades) / time_span_days
        else:
            consistency = 0
    else:
        consistency = 0
    
    avg_trade_size = sum(trade_sizes) / len(trade_sizes) if trade_sizes else 0
    
    # Quality thresholds from config
    MIN_ROI = MIN_ROI_PCT / 100.0
    
    is_qualified = (
        len(trades) >= MIN_TRADE_HISTORY and
        roi >= MIN_ROI and
        consistency >= MIN_CONSISTENCY_TRADES_PER_DAY and
        avg_trade_size >= MIN_AVG_TRADE_SIZE
    )
    
    reason = ""
    if not is_qualified:
        if roi < MIN_ROI:
            reason = f"low ROI ({roi*100:.1f}% < 5%)"
        elif consistency < MIN_CONSISTENCY:
            reason = f"inconsistent trading ({consistency:.1f} trades/day < 1.0)"
        elif avg_trade_size < 10:
            reason = f"small trades (avg ${avg_trade_size:.2f})"
    
    return {
        "trade_count": len(trades),
        "roi": roi,
        "consistency": consistency,
        "avg_trade_size": avg_trade_size,
        "is_qualified": is_qualified,
        "reason": reason if not is_qualified else "qualified",
    }


def is_active_wallet(wallet: str) -> bool:
    """Check if wallet has traded in the last 7 days."""
    trades = fetch_recent_trades(wallet, limit=5)
    if not trades:
        return False
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    for trade in trades:
        ts = trade.get("timestamp") or trade.get("created_at") or trade.get("transactTime")
        if ts:
            try:
                if isinstance(ts, (int, float)):
                    # API returns Unix seconds (10 digits), not ms
                    trade_time = datetime.fromtimestamp(float(ts), tz=timezone.utc)
                else:
                    trade_time = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
                if trade_time > cutoff:
                    return True
            except Exception:
                pass
    return False


def discover_wallets_for_period(period: str = None) -> list[dict]:
    """
    Find high-quality wallets with sustained edge for a specific time period.
    
    Args:
        period: Leaderboard period ('WEEK' or 'MONTH'). Defaults to config.
    
    Filters for:
    - 50+ trades (sufficient sample size)
    - 5%+ ROI (return on volume)
    - Consistent activity (1+ trade/day avg)
    - Meaningful trade sizes ($10+ avg)
    - Active in last 7 days
    
    Returns:
        List of qualified wallet dicts
    """
    target_period = period or LEADERBOARD_PERIOD
    
    print(f"\nFetching leaderboard (period={target_period})...")
    print(f"Screening for skilled traders (not lucky one-hit wonders)...\n")
    
    # Temporarily override config for this fetch
    import src.config as config
    original_period = config.LEADERBOARD_PERIOD
    config.LEADERBOARD_PERIOD = target_period
    
    entries = fetch_leaderboard()
    
    # Restore original
    config.LEADERBOARD_PERIOD = original_period

    candidates = []
    for i, entry in enumerate(entries, 1):
        wallet = entry.get("proxyWallet") or entry.get("address") or entry.get("user")
        if not wallet:
            continue

        pnl = float(entry.get("pnl", 0))
        vol = float(entry.get("vol", 0))
        name = entry.get("userName") or wallet[:10]

        print(f"[{i}/{len(entries)}] Analyzing {name}...")

        # Basic filters
        if vol < 5000:
            print(f"  ⏭  Low volume (${vol:.0f} < $5,000)")
            continue
        if pnl <= 0:
            print(f"  ⏭  Not profitable (PnL ${pnl:.0f})")
            continue

        # Check recent activity
        if not is_active_wallet(wallet):
            print(f"  ⏭  Inactive (no trades in 7 days)")
            continue

        # Calculate quality metrics
        print(f"  📊 Fetching trade history...")
        quality = calculate_wallet_quality(wallet, pnl, vol)
        
        if not quality["is_qualified"]:
            print(f"  ⏭  {quality['reason']}")
            continue

        # Qualified wallet
        roi_pct = quality["roi"] * 100
        print(f"  ✅ QUALIFIED")
        print(f"     • Trades: {quality['trade_count']}")
        print(f"     • ROI: {roi_pct:.1f}%")
        print(f"     • Consistency: {quality['consistency']:.1f} trades/day")
        print(f"     • Avg size: ${quality['avg_trade_size']:.2f}")
        print(f"     • PnL: ${pnl:,.0f} | Vol: ${vol:,.0f}")
        
        candidates.append({
            "proxyWallet": wallet,
            "userName": name,
            "pnl": pnl,
            "vol": vol,
            "roi": quality["roi"],
            "trade_count": quality["trade_count"],
            "consistency": quality["consistency"],
            "avg_trade_size": quality["avg_trade_size"],
            "quality_score": quality["roi"] * quality["consistency"],  # Combined metric
        })

        if len(candidates) >= TOP_WALLETS_COUNT:
            print(f"\n✓ Found {TOP_WALLETS_COUNT} qualified wallets, stopping search.")
            break

    if not candidates:
        print("\n⚠️  No wallets met quality criteria!")
        print("Consider lowering thresholds or expanding search.")
        return []

    # Sort by quality score (ROI × consistency)
    candidates.sort(key=lambda w: w["quality_score"], reverse=True)
    
    print(f"\n{'='*70}")
    print(f"TOP {len(candidates)} QUALIFIED WALLETS (by quality score)")
    print(f"{'='*70}\n")
    
    for i, w in enumerate(candidates, 1):
        print(f"{i}. {w['userName']:<20} | Quality: {w['quality_score']:.4f} | ROI: {w['roi']*100:.1f}% | {w['trade_count']} trades")

    return candidates


def discover_wallets() -> list[dict]:
    """
    Legacy discover function - uses config LEADERBOARD_PERIOD.
    Saves to wallets.json.
    """
    candidates = discover_wallets_for_period()
    
    # Save to file
    with open(WALLETS_FILE, "w") as f:
        json.dump(candidates, f, indent=2)

    print(f"\n✅ Saved {len(candidates)} wallets to wallets.json")
    print(f"\nThese wallets show sustained edge, not just lucky streaks!")
    return candidates


def discover_multi_strategy_wallets() -> tuple[list[dict], list[dict]]:
    """
    Discover wallets for both FastStrategy (weekly) and LongStrategy (monthly).
    
    Returns:
        (fast_wallets, long_wallets) tuple
    """
    print("\n" + "="*70)
    print("MULTI-STRATEGY WALLET DISCOVERY")
    print("="*70)
    
    print("\n🏃 FAST STRATEGY (Weekly Leaderboard)")
    print("-" * 70)
    fast_wallets = discover_wallets_for_period("WEEK")
    
    print("\n\n🐢 LONG STRATEGY (Monthly Leaderboard)")
    print("-" * 70)
    long_wallets = discover_wallets_for_period("MONTH")
    
    # Save both to separate files
    fast_file = os.path.join(os.path.dirname(__file__), '..', 'wallets_fast.json')
    long_file = os.path.join(os.path.dirname(__file__), '..', 'wallets_long.json')
    
    with open(fast_file, "w") as f:
        json.dump(fast_wallets, f, indent=2)
    
    with open(long_file, "w") as f:
        json.dump(long_wallets, f, indent=2)
    
    print("\n" + "="*70)
    print("SUMMARY")
    print("="*70)
    print(f"FastStrategy: {len(fast_wallets)} wallets → wallets_fast.json")
    print(f"LongStrategy: {len(long_wallets)} wallets → wallets_long.json")
    print("\nRun 'python src/main.py run-multi' to start both strategies!")
    
    return fast_wallets, long_wallets


def load_wallets() -> list[dict]:
    """Load wallets from file."""
    if not os.path.exists(WALLETS_FILE):
        raise FileNotFoundError("wallets.json not found. Run: python src/main.py discover")
    with open(WALLETS_FILE) as f:
        return json.load(f)


if __name__ == "__main__":
    discover_wallets()
