"""
Strategy Pattern Implementation for Polymarket Copy Trading Bot

This module defines trading strategies that determine when to enter and exit positions.
All strategies share unified capital constraints to avoid race conditions.
"""

import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Optional

import requests

from src.config import (
    DATA_API, GAMMA_API, HOST,
    MIN_MARKET_CLOSE_HOURS, MIN_PRICE, MAX_PRICE,
    MAX_TRADE_USDC,
)
from src.sizing import calculate_size
from src.trade import execute_trade, load_portfolio, get_position_shares, get_position, append_sponsor_to_position, update_portfolio_buy

logger = logging.getLogger("strategies")


class BaseStrategy(ABC):
    """
    Base class for all trading strategies.
    
    Each strategy defines:
    - Which wallets to follow (by leaderboard period)
    - Entry logic (which trades to copy)
    - Exit logic (when to close positions)
    """
    
    def __init__(self, name: str):
        self.name = name
        logger.info(f"Initialized strategy: {name}")
    
    @abstractmethod
    def get_leaderboard_period(self) -> str:
        """Return the leaderboard period to use ('WEEK' or 'MONTH')."""
        pass
    
    @abstractmethod
    def should_copy_entry(self, trade: dict, wallet_info: dict, market: dict) -> bool:
        """
        Determine if we should copy this entry trade.
        
        Args:
            trade: The trade data from the API
            wallet_info: Info about the wallet making the trade
            market: Market metadata
            
        Returns:
            True if we should copy this trade, False otherwise
        """
        pass
    
    @abstractmethod
    def check_exit_conditions(
        self,
        token_id: str,
        wallet_positions: dict[str, dict],
        all_wallets: list[dict]
    ) -> Optional[dict]:
        """
        Check if we should exit a position we're holding.
        
        Args:
            token_id: The token we're holding
            wallet_positions: Current positions of the wallet we copied (dict: token_id -> position)
            all_wallets: List of all top wallets we're tracking
            
        Returns:
            dict with exit decision:
                - should_exit: bool
                - reason: str
                - price: float (suggested exit price)
            or None if no exit needed
        """
        pass
    
    def fetch_market_info(self, token_id: str) -> Optional[dict]:
        """Fetch market metadata for a token."""
        url = f"{GAMMA_API}/markets"
        try:
            resp = requests.get(url, params={"clob_token_ids": token_id}, timeout=10)
            if resp.status_code != 200:
                return None
            data = resp.json()
            if isinstance(data, list) and data:
                return data[0]
        except Exception as e:
            logger.error(f"Failed to fetch market info for {token_id[:12]}: {e}")
        return None
    
    def fetch_orderbook(self, token_id: str) -> Optional[dict]:
        """Fetch orderbook for a token."""
        url = f"{HOST}/book"
        try:
            resp = requests.get(url, params={"token_id": token_id}, timeout=10)
            if resp.status_code != 200:
                return None
            return resp.json()
        except Exception as e:
            logger.error(f"Failed to fetch orderbook for {token_id[:12]}: {e}")
        return None
    
    def is_market_valid(self, market: dict) -> tuple[bool, str]:
        """Check if a market is safe to trade."""
        # Check end date
        end_date_str = market.get("endDate") or market.get("end_date_iso") or market.get("endDateIso")
        if end_date_str:
            try:
                end_date = datetime.fromisoformat(str(end_date_str).replace("Z", "+00:00"))
                hours_left = (end_date - datetime.now(timezone.utc)).total_seconds() / 3600
                if hours_left < MIN_MARKET_CLOSE_HOURS:
                    return False, f"market closes in {hours_left:.1f}h (< {MIN_MARKET_CLOSE_HOURS}h)"
            except Exception:
                pass

        # Check active status
        if not market.get("active", True):
            return False, "market not active"

        return True, ""
    
    def get_available_liquidity(self, orderbook: dict, side: str) -> float:
        """Sum liquidity on the same side we want to trade."""
        key = "asks" if side == "BUY" else "bids"
        levels = orderbook.get(key, [])
        total = 0.0
        for level in levels[:5]:  # top 5 price levels
            try:
                total += float(level.get("size", 0))
            except (ValueError, TypeError):
                pass
        return total
    
    def process_entry(
        self,
        trade: dict,
        wallet_info: dict,
        our_balance: float,
        recent_sizes: list[float],
        current_exposure: float
    ) -> str:
        """
        Standard entry processing logic shared by all strategies.
        
        Returns:
            str describing the action taken
        """
        token_id = trade.get("asset") or trade.get("asset_id") or trade.get("tokenId")
        side = (trade.get("side") or "BUY").upper()
        price = float(trade.get("price", 0.5))
        their_size = float(trade.get("size") or trade.get("amount") or 0)
        wallet_name = wallet_info.get("userName", wallet_info["proxyWallet"][:10])

        if not token_id:
            return "skip: no token_id"
        if their_size <= 0:
            return "skip: size=0"

        # Price filter
        if not (MIN_PRICE <= price <= MAX_PRICE):
            return f"skip: price {price:.3f} outside [{MIN_PRICE}, {MAX_PRICE}]"

        # Fetch market info
        market = self.fetch_market_info(token_id)
        if not market:
            return "skip: market info not found"

        # Strategy-specific entry filter
        if not self.should_copy_entry(trade, wallet_info, market):
            return f"skip: strategy {self.name} declined entry"

        valid, reason = self.is_market_valid(market)
        if not valid:
            return f"skip: {reason}"

        # Fetch orderbook for liquidity
        orderbook = self.fetch_orderbook(token_id)
        if not orderbook:
            return "skip: orderbook not available"

        liquidity = self.get_available_liquidity(orderbook, side)
        if liquidity <= 0:
            return "skip: no liquidity"

        market_question = market.get("question") or market.get("description") or token_id[:20]
        wallet_addr = wallet_info.get("proxyWallet", "")
        
        # NEW BUY LOGIC: Check if we already hold this token
        existing_position = get_position(token_id)
        
        if existing_position:
            # Check 2: Are we already maxed out on this token?
            total_invested = existing_position.get("total_invested_usdc", 0)
            
            if total_invested >= MAX_TRADE_USDC:
                # Already maxed out - just append wallet to sponsors list
                append_sponsor_to_position(token_id, wallet_addr)
                return f"skip: Already maxed out on {market_question[:30]} (${total_invested:.2f}). Appending {wallet_name} to sponsors."
            
            # Not maxed out yet - we can top up
            # Calculate how much room we have left
            remaining_room = MAX_TRADE_USDC - total_invested
            
            # Calculate our trade size
            size_result = calculate_size(
                our_balance=our_balance,
                their_trade_size=their_size,
                available_liquidity=liquidity,
                recent_trade_sizes=recent_sizes,
                current_exposure=current_exposure,
            )
            
            size = min(size_result.get("size", 0), remaining_room)
            
            if size <= 0:
                skip_reason = size_result.get("reason", f"remaining_room=${remaining_room:.2f}")
                return f"skip: {skip_reason}"
            
            reason_msg = f"topping up from {wallet_name} [{self.name}] | {market_question[:50]}"
            logger.info(f"🔁 {self.name}: Topping up {wallet_name}: {side} ${size:.2f} @ {price:.3f} | {market_question[:50]}")
            
            result = execute_trade(token_id, side, price, size, reason_msg)
            
            # Update portfolio with actual fill amount (not intended!)
            if result.get("success") or result.get("orderID"):
                # Use actual filled amount from order, not approximate calculation
                # FAK orders may only partially fill
                actual_filled = result.get("actual_filled_shares", 0)
                if actual_filled > 0:
                    # Scale USDC spent to match actual fill
                    actual_usdc_spent = actual_filled * price if price > 0 else 0
                    update_portfolio_buy(
                        token_id=token_id,
                        shares=actual_filled,
                        price=price,
                        usdc_spent=actual_usdc_spent,
                        copied_from=wallet_addr,
                        strategy=self.name,
                        market_q=market_question
                    )
                    if actual_filled < (size / price if price > 0 else 0):
                        logger.warning(f"Partial fill: wanted {size/price if price > 0 else 0:.2f} shares, got {actual_filled:.2f}")
                else:
                    logger.warning(f"Order {result.get('orderID')} did not fill any shares")
            
            return f"trade executed (top-up): {result}"
        
        else:
            # New position - normal size calculation
            size_result = calculate_size(
                our_balance=our_balance,
                their_trade_size=their_size,
                available_liquidity=liquidity,
                recent_trade_sizes=recent_sizes,
                current_exposure=current_exposure,
            )
            
            size = size_result.get("size", 0)

            if size <= 0:
                skip_reason = size_result.get("reason", f"their={their_size:.2f}, liquidity={liquidity:.2f}, our_balance={our_balance:.2f}")
                return f"skip: {skip_reason}"

            reason_msg = f"copying {wallet_name} [{self.name}] | {market_question[:50]}"
            logger.info(f"🔁 {self.name}: Copying {wallet_name}: {side} ${size:.2f} @ {price:.3f} | {market_question[:50]}")

            result = execute_trade(token_id, side, price, size, reason_msg)
            
            # Update portfolio with actual fill amount (not intended!)
            if result.get("success") or result.get("orderID"):
                # Use actual filled amount from order, not approximate calculation
                # FAK orders may only partially fill
                actual_filled = result.get("actual_filled_shares", 0)
                if actual_filled > 0:
                    # Scale USDC spent to match actual fill
                    actual_usdc_spent = actual_filled * price if price > 0 else 0
                    update_portfolio_buy(
                        token_id=token_id,
                        shares=actual_filled,
                        price=price,
                        usdc_spent=actual_usdc_spent,
                    copied_from=wallet_addr,
                    strategy=self.name,
                    market_q=market_question
                )
            
            return f"trade executed: {result}"


class FastStrategy(BaseStrategy):
    """
    Fast Strategy: Short-term trades following weekly top performers.
    
    - Follows top 10 WEEKLY PnL wallets
    - Exits immediately when the copied wallet exits (aggressive exit mirroring)
    - Designed for momentum and quick flips
    """
    
    def __init__(self):
        super().__init__("FastStrategy")
    
    def get_leaderboard_period(self) -> str:
        return "WEEK"
    
    def should_copy_entry(self, trade: dict, wallet_info: dict, market: dict) -> bool:
        """
        Fast strategy copies all trades from weekly top performers.
        Could add additional filters here (e.g., momentum indicators, market volume).
        """
        # For now, copy all trades that pass base validation
        return True
    
    def check_exit_conditions(
        self,
        token_id: str,
        wallet_positions: dict[str, dict],
        all_wallets: list[dict]
    ) -> Optional[dict]:
        """
        Fast exit with consensus logic:
        - Exit when majority (>50%) of sponsors have sold
        
        Args:
            token_id: Token we're holding
            wallet_positions: NOT USED (legacy parameter for compatibility)
            all_wallets: All wallets we're tracking (used to fetch positions)
        """
        # Get our position to find all sponsors
        our_position = get_position(token_id)
        if not our_position:
            return None
        
        sponsors = our_position.get("copied_from", [])
        if not sponsors:
            logger.warning(f"Position {token_id[:12]}... has no sponsors!")
            return None
        
        # Fetch positions for ALL sponsors
        holders = 0
        sellers = 0
        
        for sponsor_addr in sponsors:
            sponsor_positions = self.fetch_wallet_positions(sponsor_addr)
            if token_id in sponsor_positions:
                holders += 1
            else:
                sellers += 1
        
        total_sponsors = len(sponsors)
        majority_threshold = total_sponsors / 2.0
        
        market_q = our_position.get("market_q", token_id[:20])
        
        # Log consensus check
        logger.info(f"EXIT CHECK {market_q[:30]}: {holders}/{total_sponsors} sponsors still holding")
        
        # Check if majority sold
        if sellers > majority_threshold:
            # Fetch current orderbook for exit price
            orderbook = self.fetch_orderbook(token_id)
            if not orderbook:
                return None
            
            bids = orderbook.get("bids", [])
            if not bids:
                return None
            
            best_bid = float(bids[0].get("price", 0))
            if best_bid <= 0.001:
                return None
            
            return {
                "should_exit": True,
                "reason": f"FastStrategy: {sellers}/{total_sponsors} sponsors sold (majority)",
                "price": best_bid,
            }
        
        return None
    
    def fetch_wallet_positions(self, wallet: str) -> dict[str, dict]:
        """
        Fetch current positions for a wallet.
        
        Returns:
            dict mapping token_id -> position info
        """
        url = f"{DATA_API}/positions"
        try:
            resp = requests.get(url, params={"user": wallet, "limit": 500}, timeout=10)
            if resp.status_code != 200:
                return {}
            positions = resp.json()
            if not isinstance(positions, list):
                return {}
            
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


class LongStrategy(BaseStrategy):
    """
    Long Strategy: Patient trades following monthly top performers.
    
    - Follows top 10 MONTHLY PnL wallets
    - Exit logic:
      1. Exit when the copied wallet exits, OR
      2. Exit if ANY top 10 wallet sells the position AND our profit > 15%
    - Designed for conviction plays with profit-taking discipline
    """
    
    def __init__(self):
        super().__init__("LongStrategy")
    
    def get_leaderboard_period(self) -> str:
        return "MONTH"
    
    def should_copy_entry(self, trade: dict, wallet_info: dict, market: dict) -> bool:
        """
        Long strategy copies trades from monthly top performers.
        Could add filters for high-conviction signals.
        """
        # For now, copy all trades that pass base validation
        return True
    
    def check_exit_conditions(
        self,
        token_id: str,
        wallet_positions: dict[str, dict],
        all_wallets: list[dict]
    ) -> Optional[dict]:
        """
        Long exit logic with consensus:
        1. Exit when majority (>50%) of sponsors have sold
        2. OR: Exit if ANY sponsor sold AND strategy=="LongStrategy" AND current profit > 15%
        
        Args:
            token_id: Token we're holding
            wallet_positions: NOT USED (legacy parameter for compatibility)
            all_wallets: All wallets we're tracking
        """
        # Get our position to find all sponsors
        our_position = get_position(token_id)
        if not our_position:
            return None
        
        sponsors = our_position.get("copied_from", [])
        if not sponsors:
            logger.warning(f"Position {token_id[:12]}... has no sponsors!")
            return None
        
        strategy_name = our_position.get("strategy", "")
        
        # Fetch current market price for profit calculation
        orderbook = self.fetch_orderbook(token_id)
        if not orderbook:
            return None
        
        bids = orderbook.get("bids", [])
        if not bids:
            return None
        
        current_price = float(bids[0].get("price", 0))
        if current_price <= 0.001:
            return None
        
        # Calculate profit percentage
        our_entry_price = our_position.get("entry_price", 0)
        profit_pct = ((current_price - our_entry_price) / our_entry_price) if our_entry_price > 0 else 0
        
        # Fetch positions for ALL sponsors
        holders = 0
        sellers = 0
        any_sponsor_sold = False
        
        for sponsor_addr in sponsors:
            sponsor_positions = self.fetch_wallet_positions(sponsor_addr)
            if token_id in sponsor_positions:
                holders += 1
            else:
                sellers += 1
                any_sponsor_sold = True
        
        total_sponsors = len(sponsors)
        majority_threshold = total_sponsors / 2.0
        
        market_q = our_position.get("market_q", token_id[:20])
        
        # Log consensus check
        logger.info(f"EXIT CHECK {market_q[:30]}: {holders}/{total_sponsors} sponsors still holding, profit: {profit_pct*100:.1f}%")
        
        # Condition 1: Majority sold
        if sellers > majority_threshold:
            return {
                "should_exit": True,
                "reason": f"LongStrategy: {sellers}/{total_sponsors} sponsors sold (majority)",
                "price": current_price,
            }
        
        # Condition 2: LongStrategy specific - any sponsor sold AND profit > 15%
        if strategy_name == "LongStrategy" and any_sponsor_sold and profit_pct > 0.15:
            return {
                "should_exit": True,
                "reason": f"LongStrategy: sponsor(s) sold + profit {profit_pct*100:.1f}% > 15%",
                "price": current_price,
            }
        
        return None
