"""
Unified Event Dispatcher for Copy Trading Bot

This module polls the Polymarket API once per cycle and dispatches events
to active trading strategies. It coordinates both entry and exit logic
while maintaining unified capital constraints.
"""

import json
import logging
import os
import time
from typing import Optional

import requests

from src.config import DATA_API, POLL_INTERVAL
from src.strategies import BaseStrategy, FastStrategy, LongStrategy
from src.trade import get_balance, load_portfolio

logger = logging.getLogger("monitor")

STATE_FILE = os.path.join(os.path.dirname(__file__), '..', 'state.json')


def load_state() -> dict:
    """Load persistent state tracking last-seen trades per wallet."""
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE) as f:
            return json.load(f)
    return {}


def save_state(state: dict):
    """Save state to disk."""
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def fetch_trades(wallet: str, limit: int = 5) -> list[dict]:
    """Fetch recent trades for a wallet."""
    url = f"{DATA_API}/trades"
    try:
        resp = requests.get(url, params={"maker": wallet, "limit": limit}, timeout=10)
        if resp.status_code != 200:
            return []
        data = resp.json()
        return data if isinstance(data, list) else []
    except Exception as e:
        logger.error(f"Failed to fetch trades for {wallet[:10]}: {e}")
        return []


def fetch_positions(wallet: str) -> dict[str, dict]:
    """
    Fetch current open positions for a wallet.
    
    Returns:
        dict mapping token_id -> position info {size, outcome, market_slug, etc.}
    """
    url = f"{DATA_API}/positions"
    try:
        resp = requests.get(url, params={"user": wallet, "limit": 500}, timeout=10)
        if resp.status_code != 200:
            return {}
        positions = resp.json()
        if not isinstance(positions, list):
            return {}
        
        # Map token_id -> position, filter out closed positions
        result = {}
        for pos in positions:
            token_id = pos.get("asset_id") or pos.get("tokenId")
            size = float(pos.get("size", 0))
            if token_id and size > 0:
                result[token_id] = {
                    "size": size,
                    "outcome": pos.get("outcome"),
                    "market_slug": pos.get("market_slug"),
                    "current_value": float(pos.get("currentValue", 0)),
                }
        return result
    except Exception as e:
        logger.error(f"Failed to fetch positions for {wallet[:10]}: {e}")
        return {}


def get_trade_id(trade: dict) -> str:
    """Extract unique identifier from a trade."""
    return str(trade.get("transactionHash") or trade.get("id") or trade.get("tradeId") or "")


class UnifiedMonitor:
    """
    Unified event dispatcher that coordinates multiple strategies.
    
    Responsibilities:
    - Poll API once per cycle for all wallets
    - Dispatch new trades to strategies for entry evaluation
    - Check exit conditions for all open positions
    - Maintain unified capital constraints across strategies
    """
    
    def __init__(self, strategies: list[BaseStrategy]):
        self.strategies = strategies
        self.wallet_trade_history: dict[str, list[float]] = {}
        
        logger.info(f"Initialized UnifiedMonitor with {len(strategies)} strategies:")
        for strategy in strategies:
            logger.info(f"  - {strategy.name} (period: {strategy.get_leaderboard_period()})")
    
    def get_current_exposure(self) -> float:
        """
        Calculate total current exposure across all positions.
        This is used by the sizing module to enforce MAX_TOTAL_EXPOSURE_PCT.
        """
        portfolio = load_portfolio()
        total = 0.0
        for pos in portfolio.get("positions", {}).values():
            total += pos.get("total_cost", 0)
        return total
    
    def check_exits_for_strategy(
        self,
        strategy: BaseStrategy,
        all_wallets: list[dict]
    ) -> list[str]:
        """
        Check all our positions against this strategy's exit conditions.
        
        Args:
            strategy: The strategy to use for exit logic
            all_wallets: All wallets being tracked by this strategy
            
        Returns:
            List of action strings describing exits taken
        """
        from src.trade import execute_trade
        
        actions = []
        
        try:
            portfolio = load_portfolio()
            our_positions = portfolio.get("positions", {})
            
            if not our_positions:
                return []
            
            # For each position we hold, check if we should exit
            for token_id, our_pos in list(our_positions.items()):
                our_shares = our_pos.get("shares", 0)
                if our_shares <= 0:
                    continue
                
                # Check if strategy says we should exit (strategy will handle consensus logic internally)
                exit_decision = strategy.check_exit_conditions(
                    token_id=token_id,
                    wallet_positions={},  # Not used anymore - strategies fetch positions of all sponsors internally
                    all_wallets=all_wallets
                )
                
                if exit_decision and exit_decision.get("should_exit"):
                    reason = exit_decision.get("reason", "strategy exit signal")
                    price = exit_decision.get("price", 0)
                    
                    if price <= 0.001:
                        actions.append(f"⚠️  {token_id[:12]}... - exit signal but price too low")
                        continue
                    
                    logger.info(f"🔻 {strategy.name}: Exiting {token_id[:12]}... - {reason}")
                    
                    # Execute sell order
                    result = execute_trade(
                        token_id=token_id,
                        side="SELL",
                        price=price,
                        size=our_shares,
                        reason=f"{strategy.name}: {reason}",
                        size_in_shares=True,
                    )
                    
                    if result.get("success") or result.get("orderID"):
                        actions.append(f"✅ {strategy.name}: Sold {our_shares:.2f} shares @ {price:.3f} - {reason}")
                    else:
                        actions.append(f"❌ {strategy.name}: Failed to sell {token_id[:12]}...: {result.get('error', 'unknown')}")
            
            return actions
            
        except Exception as e:
            logger.error(f"Error checking exits for {strategy.name}: {e}")
            return [f"❌ {strategy.name}: Error checking exits: {e}"]
    
    def process_wallet_for_strategy(
        self,
        wallet_info: dict,
        strategy: BaseStrategy,
        our_balance: float,
        current_exposure: float,
        state: dict
    ) -> list[str]:
        """
        Process new trades from a wallet for a specific strategy.
        
        Args:
            wallet_info: Wallet metadata
            strategy: Strategy to use for evaluation
            our_balance: Current USDC balance
            current_exposure: Total exposure across all positions
            state: Persistent state dict
            
        Returns:
            List of action strings describing what happened
        """
        actions = []
        wallet = wallet_info["proxyWallet"]
        wallet_name = wallet_info.get("userName", wallet[:10])
        
        try:
            # Fetch recent trades
            trades = fetch_trades(wallet, limit=5)
            if not trades:
                return []
            
            # Track sizes for balance estimation
            sizes = [float(t.get("size") or t.get("amount") or 0) for t in trades]
            self.wallet_trade_history[wallet] = sizes
            
            # Check for new trades
            state_key = f"{wallet}_{strategy.name}"
            last_seen = state.get(state_key, "")
            
            new_trades = []
            for trade in trades:
                tid = get_trade_id(trade)
                if tid == last_seen:
                    break
                new_trades.append(trade)
            
            if new_trades:
                # Update last seen
                state[state_key] = get_trade_id(trades[0])
                
                # Process each new trade (oldest first)
                for trade in reversed(new_trades):
                    result = strategy.process_entry(
                        trade=trade,
                        wallet_info=wallet_info,
                        our_balance=our_balance,
                        recent_sizes=self.wallet_trade_history.get(wallet, []),
                        current_exposure=current_exposure
                    )
                    actions.append(f"[{wallet_name}] {result}")
                    
                    # Update exposure if we took the trade
                    if "trade executed" in result:
                        current_exposure = self.get_current_exposure()
            
            elif last_seen == "":
                # First run: initialize
                state[state_key] = get_trade_id(trades[0]) if trades else ""
                actions.append(f"[{wallet_name}] Initialized for {strategy.name}")
            
            return actions
            
        except Exception as e:
            logger.error(f"Error processing {wallet[:10]} for {strategy.name}: {e}")
            return [f"[{wallet_name}] Error: {e}"]
    
    def run_cycle(self, wallets_by_strategy: dict[str, list[dict]], state: dict):
        """
        Run one monitoring cycle: poll API once, dispatch to all strategies.
        
        Args:
            wallets_by_strategy: Dict mapping strategy name -> list of wallets
            state: Persistent state dict
        """
        try:
            # Get balance and exposure once per cycle
            our_balance = get_balance()
            current_exposure = self.get_current_exposure()
            
            logger.info(f"📡 Cycle: Balance=${our_balance:.2f}, Exposure=${current_exposure:.2f}")
            
            # Process entries for each strategy
            for strategy in self.strategies:
                wallets = wallets_by_strategy.get(strategy.name, [])
                if not wallets:
                    continue
                
                for wallet_info in wallets:
                    actions = self.process_wallet_for_strategy(
                        wallet_info=wallet_info,
                        strategy=strategy,
                        our_balance=our_balance,
                        current_exposure=current_exposure,
                        state=state
                    )
                    
                    for action in actions:
                        if "skip" not in action.lower() or "trade executed" in action.lower():
                            logger.info(f"{strategy.name}: {action}")
            
            # Check exits for each strategy
            for strategy in self.strategies:
                wallets = wallets_by_strategy.get(strategy.name, [])
                if not wallets:
                    continue
                
                exit_actions = self.check_exits_for_strategy(strategy, wallets)
                for action in exit_actions:
                    logger.info(action)
            
            # Save state after processing all strategies
            save_state(state)
            
        except Exception as e:
            logger.error(f"Error in monitor cycle: {e}")


def monitor_wallets(wallets: list[dict], stop_event=None):
    """
    Main monitoring loop for LEGACY mode (single strategy).
    This function maintains backward compatibility with the old config-based approach.
    
    For multi-strategy operation, use monitor_multi_strategy() instead.
    """
    from src.config import STRATEGY
    
    # Map legacy STRATEGY config to strategy class
    if STRATEGY == "COPY_EXITS":
        # Legacy mode: use FastStrategy by default
        strategy = FastStrategy()
        logger.info(f"Legacy mode: Using FastStrategy for STRATEGY={STRATEGY}")
    else:
        # Default to FastStrategy
        strategy = FastStrategy()
        logger.warning(f"Unknown STRATEGY={STRATEGY}, defaulting to FastStrategy")
    
    monitor = UnifiedMonitor([strategy])
    state = load_state()
    
    logger.info(f"Starting legacy monitor (poll every {POLL_INTERVAL}s)")
    
    while True:
        if stop_event and stop_event.is_set():
            break
        
        # Legacy mode: all wallets go to the single strategy
        wallets_by_strategy = {strategy.name: wallets}
        
        monitor.run_cycle(wallets_by_strategy, state)
        time.sleep(POLL_INTERVAL)


def monitor_multi_strategy(
    fast_wallets: list[dict],
    long_wallets: list[dict],
    stop_event=None
):
    """
    Multi-strategy monitoring loop.
    
    Args:
        fast_wallets: Wallets to follow with FastStrategy (weekly leaderboard)
        long_wallets: Wallets to follow with LongStrategy (monthly leaderboard)
        stop_event: Threading event to signal shutdown
    """
    strategies = [
        FastStrategy(),
        LongStrategy(),
    ]
    
    monitor = UnifiedMonitor(strategies)
    state = load_state()
    
    wallets_by_strategy = {
        "FastStrategy": fast_wallets,
        "LongStrategy": long_wallets,
    }
    
    logger.info(f"Starting multi-strategy monitor:")
    logger.info(f"  - FastStrategy: {len(fast_wallets)} wallets (weekly)")
    logger.info(f"  - LongStrategy: {len(long_wallets)} wallets (monthly)")
    logger.info(f"  - Poll interval: {POLL_INTERVAL}s")
    
    while True:
        if stop_event and stop_event.is_set():
            break
        
        monitor.run_cycle(wallets_by_strategy, state)
        time.sleep(POLL_INTERVAL)
