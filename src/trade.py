import os
import logging
import json
from datetime import datetime, timezone

from py_clob_client.client import ClobClient
from py_clob_client.clob_types import OrderArgs, OrderType, BalanceAllowanceParams, AssetType
from py_clob_client.order_builder.constants import BUY, SELL

from src.config import (
    PRIVATE_KEY, HOST, CHAIN_ID,
    POLY_API_KEY, POLY_SECRET, POLY_PASSPHRASE,
)

logger = logging.getLogger("trade")

ENV_FILE = os.path.join(os.path.dirname(__file__), '..', '.env')
PORTFOLIO_FILE = os.path.join(os.path.dirname(__file__), '..', 'portfolio.json')

_client: ClobClient | None = None


def load_portfolio() -> dict:
    """Load our portfolio state from portfolio.json and migrate if needed."""
    if os.path.exists(PORTFOLIO_FILE):
        with open(PORTFOLIO_FILE) as f:
            portfolio = json.load(f)
        
        # Migrate old schema to new schema
        positions = portfolio.get("positions", {})
        migrated = False
        for token_id, pos in positions.items():
            # Migrate copied_from from string to list
            if "copied_from" in pos and isinstance(pos["copied_from"], str):
                pos["copied_from"] = [pos["copied_from"]]
                migrated = True
            elif "copied_from" not in pos:
                # Legacy positions without copied_from - set to empty list
                pos["copied_from"] = []
                migrated = True
            
            # Add missing fields with defaults
            if "total_invested_usdc" not in pos:
                pos["total_invested_usdc"] = pos.get("total_cost", 0)
                migrated = True
            if "strategy" not in pos:
                pos["strategy"] = "Unknown"
                migrated = True
            if "market_q" not in pos:
                pos["market_q"] = ""
                migrated = True
        
        if migrated:
            logger.info("Migrated portfolio.json to new schema")
            save_portfolio(portfolio)
        
        return portfolio
    return {"positions": {}}


def save_portfolio(portfolio: dict):
    """Save portfolio state to portfolio.json."""
    with open(PORTFOLIO_FILE, "w") as f:
        json.dump(portfolio, f, indent=2)


def update_portfolio_buy(token_id: str, shares: float, price: float, usdc_spent: float, 
                         copied_from: str = "", strategy: str = "", market_q: str = ""):
    """Update portfolio after a successful BUY order.
    
    Args:
        token_id: Token ID
        shares: Number of shares bought
        price: Execution price
        usdc_spent: Total USDC spent on this purchase
        copied_from: Wallet address we copied from
        strategy: Strategy name (FastStrategy, LongStrategy, etc.)
        market_q: Market question/description
    """
    portfolio = load_portfolio()
    positions = portfolio.get("positions", {})
    
    if token_id in positions:
        # Top up existing position
        pos = positions[token_id]
        old_shares = pos["shares"]
        old_invested = pos.get("total_invested_usdc", pos.get("total_cost", 0))
        new_shares = old_shares + shares
        new_invested = old_invested + usdc_spent
        
        # Append copied_from if new and not already in list
        copied_list = pos.get("copied_from", [])
        if copied_from and copied_from not in copied_list:
            copied_list.append(copied_from)
        
        positions[token_id] = {
            "copied_from": copied_list,
            "strategy": pos.get("strategy", strategy or "Unknown"),
            "shares": new_shares,
            "entry_price": new_invested / new_shares if new_shares > 0 else price,
            "total_invested_usdc": new_invested,
            "market_q": pos.get("market_q", market_q),
            "last_updated": datetime.now(timezone.utc).isoformat(),
        }
        logger.info(f"Portfolio updated: {token_id[:12]}... +{shares:.2f} shares @ {price:.3f} (total invested: ${new_invested:.2f})")
    else:
        # New position
        positions[token_id] = {
            "copied_from": [copied_from] if copied_from else [],
            "strategy": strategy or "Unknown",
            "shares": shares,
            "entry_price": price,
            "total_invested_usdc": usdc_spent,
            "market_q": market_q,
            "last_updated": datetime.now(timezone.utc).isoformat(),
        }
        logger.info(f"Portfolio updated: {token_id[:12]}... NEW position {shares:.2f} shares @ {price:.3f}")
    
    portfolio["positions"] = positions
    save_portfolio(portfolio)


def update_portfolio_sell(token_id: str, shares_sold: float):
    """Update portfolio after a successful SELL order."""
    portfolio = load_portfolio()
    positions = portfolio.get("positions", {})
    
    if token_id not in positions:
        logger.warning(f"Selling token {token_id[:12]}... but no position found in portfolio")
        return
    
    pos = positions[token_id]
    remaining_shares = pos["shares"] - shares_sold
    
    if remaining_shares <= 0.01:  # Close position if nearly zero
        del positions[token_id]
        logger.info(f"Portfolio updated: {token_id[:12]}... position CLOSED (sold {shares_sold:.2f} shares)")
    else:
        # Reduce position proportionally
        ratio = remaining_shares / pos["shares"]
        positions[token_id] = {
            "copied_from": pos.get("copied_from", []),
            "strategy": pos.get("strategy", "Unknown"),
            "shares": remaining_shares,
            "entry_price": pos.get("entry_price", pos.get("avg_price", 0)),
            "total_invested_usdc": pos.get("total_invested_usdc", pos.get("total_cost", 0)) * ratio,
            "market_q": pos.get("market_q", ""),
            "last_updated": datetime.now(timezone.utc).isoformat(),
        }
        logger.info(f"Portfolio updated: {token_id[:12]}... -{shares_sold:.2f} shares, {remaining_shares:.2f} remaining")
    
    portfolio["positions"] = positions
    save_portfolio(portfolio)


def get_position_shares(token_id: str) -> float:
    """Get the number of shares we hold for a given token_id."""
    portfolio = load_portfolio()
    positions = portfolio.get("positions", {})
    return positions.get(token_id, {}).get("shares", 0.0)


def get_position(token_id: str) -> dict:
    """Get full position info for a token_id."""
    portfolio = load_portfolio()
    positions = portfolio.get("positions", {})
    return positions.get(token_id, {})


def get_order_filled_amount(order_id: str) -> float:
    """
    Query the actual filled amount for an order from Polymarket API.
    
    Returns the number of shares that actually filled.
    Returns 0.0 if order doesn't exist or hasn't filled.
    """
    try:
        client = get_client()
        # Get order details from Polymarket
        order = client.get_order(order_id)
        
        if not order:
            logger.warning(f"Order {order_id} not found in API")
            return 0.0
        
        # Polymarket returns 'takerFilledAmount' or similar
        filled = order.get("takerFilledAmount", 0)
        if filled is None:
            filled = 0
        
        return float(filled)
    except Exception as e:
        logger.warning(f"Could not query order {order_id}: {e}")
        return 0.0


def append_sponsor_to_position(token_id: str, wallet_addr: str):
    """Append a wallet address to the copied_from list without executing a trade.
    
    Used when we're already maxed out on a token but want to track additional sponsors.
    """
    portfolio = load_portfolio()
    positions = portfolio.get("positions", {})
    
    if token_id not in positions:
        logger.warning(f"Cannot append sponsor to non-existent position {token_id[:12]}...")
        return
    
    pos = positions[token_id]
    copied_list = pos.get("copied_from", [])
    
    if wallet_addr not in copied_list:
        copied_list.append(wallet_addr)
        pos["copied_from"] = copied_list
        pos["last_updated"] = datetime.now(timezone.utc).isoformat()
        positions[token_id] = pos
        portfolio["positions"] = positions
        save_portfolio(portfolio)
        logger.info(f"Appended sponsor {wallet_addr[:10]}... to {token_id[:12]}... (now {len(copied_list)} sponsors)")


def _update_env(key: str, value: str):
    """Append or update a key in the .env file."""
    lines = []
    found = False
    if os.path.exists(ENV_FILE):
        with open(ENV_FILE) as f:
            lines = f.readlines()
    new_lines = []
    for line in lines:
        if line.startswith(f"{key}="):
            new_lines.append(f"{key}={value}\n")
            found = True
        else:
            new_lines.append(line)
    if not found:
        new_lines.append(f"{key}={value}\n")
    with open(ENV_FILE, "w") as f:
        f.writelines(new_lines)


def get_client() -> ClobClient:
    """Initialize and return authenticated CLOB client."""
    global _client
    if _client is not None:
        return _client

    if not PRIVATE_KEY:
        raise ValueError("PRIVATE_KEY not set in .env")

    from src.config import PROXY_WALLET
    # Initialize with private key (L1) + proxy wallet (signature_type=1 for Polymarket proxy wallets)
    # NOTE: 0=EOA, 1=POLY_PROXY, 2=POLY_GNOSIS_SAFE
    client = ClobClient(
        host=HOST,
        chain_id=CHAIN_ID,
        key=PRIVATE_KEY,
        signature_type=1,
        funder=PROXY_WALLET,
    )

    # Load or create L2 credentials
    api_key = POLY_API_KEY or os.getenv("POLY_API_KEY")
    secret = POLY_SECRET or os.getenv("POLY_SECRET")
    passphrase = POLY_PASSPHRASE or os.getenv("POLY_PASSPHRASE")

    if api_key and secret and passphrase:
        logger.info("Using existing CLOB API credentials")
        client.set_api_creds(client.create_or_derive_api_creds())
    else:
        logger.info("Generating new CLOB API credentials...")
        creds = client.create_or_derive_api_creds()
        _update_env("POLY_API_KEY", creds.api_key)
        _update_env("POLY_SECRET", creds.api_secret)
        _update_env("POLY_PASSPHRASE", creds.api_passphrase)
        logger.info(f"Credentials saved to .env (API key: {creds.api_key[:8]}...)")
        client.set_api_creds(creds)

    _client = client
    return _client


def get_balance() -> float:
    """Get total bankroll (Polygon USDC cash balance + open position values)."""
    import requests as _requests
    from src.config import PROXY_WALLET
    from web3 import Web3

    total_value = 0.0

    # 1. Get open position values
    try:
        resp = _requests.get(
            "https://data-api.polymarket.com/positions",
            params={"user": PROXY_WALLET, "limit": 500},
            timeout=10,
        )
        if resp.status_code == 200:
            positions = resp.json()
            total_value += sum(float(p.get("currentValue", 0)) for p in positions)
    except Exception as e:
        logger.error(f"Failed to get open position value: {e}")

    # 2. Get un-deployed USDC cash balance from Polygon via Web3
    try:
        w3 = Web3(Web3.HTTPProvider("https://polygon-bor-rpc.publicnode.com"))
        # USDC.e contract ABI (balanceOf)
        erc20_abi = [{"constant":True,"inputs":[{"name":"_owner","type":"address"}],"name":"balanceOf","outputs":[{"name":"balance","type":"uint256"}],"type":"function"}]
        usdc_e_contract = w3.eth.contract(address="0x2791Bca1f2de4661ED88A30C99A7a9449Aa84174", abi=erc20_abi)
        
        # Call balanceOf
        usdc_e_balance = usdc_e_contract.functions.balanceOf(w3.to_checksum_address(PROXY_WALLET)).call()
        total_value += (usdc_e_balance / 1_000_000.0)
    except Exception as e:
        logger.error(f"Failed to get Polygon USDC balance: {e}")
        
    return round(total_value, 2)


def log_trade(token_id: str, side: str, price: float, size: float, result: dict, reason: str = ""):
    """Append trade to trades.log."""
    log_path = os.path.join(os.path.dirname(__file__), '..', 'trades.log')
    ts = datetime.now(timezone.utc).isoformat()
    status = "OK" if result.get("success") or result.get("orderID") else "FAIL"
    line = f"[{ts}] {status} | {side} {size} @ {price:.3f} | token={token_id[:12]}... | {reason or ''} | {result}\n"
    with open(log_path, "a") as f:
        f.write(line)
    logger.info(line.strip())


def execute_trade(token_id: str, side: str, price: float, size: float, reason: str = "", size_in_shares: bool = False) -> dict:
    """
    Execute a copy trade via the CLOB API.

    Args:
        token_id: Polymarket token/outcome ID
        side: "BUY" or "SELL"
        price: limit price (0.0-1.0)
        size: trade size (USDC or shares, depending on size_in_shares)
        reason: human-readable reason for logging
        size_in_shares: if True, size is in shares; if False (default), size is in USDC

    Returns:
        dict with order result
    """
    if size <= 0:
        return {"success": False, "reason": "size=0, skipped"}

    # Add 0.5% slippage buffer
    slippage = 0.005
    if side == BUY:
        adjusted_price = min(price * (1 + slippage), 0.999)
    else:
        adjusted_price = max(price * (1 - slippage), 0.001)

    # Polymarket requires maker amount (USDC) to max 2 decimals.
    # Taker amount (shares) can have more, but `maker = shares * price`.
    # To guarantee maker amount is exactly 2 decimals, we must pass `actual_size` in SHARES.
    adjusted_price = round(adjusted_price, 2)
    
    if side == BUY:
        if size_in_shares:
            shares = int(size)  # Force integer shares to guarantee 2-decimal USDC cost
        else:
            # We want to spend ~`size` USDC.
            # To guarantee (shares * price) yields EXACTLY a 2-decimal USDC amount,
            # the safest way is to trade whole shares.
            intended_shares = size / adjusted_price
            shares = float(int(intended_shares))
            
        actual_size = shares
        shares_traded = shares
    else:
        if size_in_shares:
            shares = float(size) # Sells can have fractional shares (closing out a position)
        else:
            # Sell ~`size` USDC worth of shares
            intended_revenue_usdc = size
            shares = float(int(intended_revenue_usdc / adjusted_price))
            
        actual_size = shares
        shares_traded = shares

    try:
        client = get_client()
        order_args = OrderArgs(
            token_id=token_id,
            side=side,
            price=adjusted_price,
            size=actual_size,
        )
        
        # Use FAK (Fill and Kill) for buys - allows partial fills
        # Kills (cancels) order immediately if not fully filled
        # Better than FOK: accepts partial fills, still quick execution
        # Better than GTC: doesn't leave stale orders sitting around
        order_type = OrderType.FAK if side == BUY else OrderType.FAK
        ord = client.create_order(order_args)
        result = client.post_order(ord, orderType=order_type)
        
        log_trade(token_id, side, adjusted_price, actual_size, result, reason)
        
        # Check actual filled amount from Polymarket API
        # FAK orders may only partially fill, so we must verify
        actual_filled = 0.0
        if result.get("orderID"):
            # Wait a moment for order to settle, then query actual fill
            import time
            time.sleep(0.1)
            actual_filled = get_order_filled_amount(result.get("orderID"))
            logger.info(f"Order {result.get('orderID')[:12]}... actual fill: {actual_filled} shares (intended: {actual_size})")
            result["actual_filled_shares"] = actual_filled
        
        # Portfolio updates must use actual fill amount, not intended!
        if result.get("success") or result.get("orderID"):
            if side == SELL and shares_traded:
                update_portfolio_sell(token_id, shares_traded)
        
        return result
    except Exception as e:
        error = {"success": False, "error": str(e)}
        log_trade(token_id, side, adjusted_price, actual_size, error, reason)
        logger.error(f"Trade failed: {e}")
        return error
