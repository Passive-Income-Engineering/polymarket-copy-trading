from src.config import MAX_TRADE_USDC, MAX_PORTFOLIO_PCT, MIN_TRADE_USDC, MAX_LIQUIDITY_PCT, MAX_TOTAL_EXPOSURE_PCT


def estimate_their_balance(recent_trade_sizes: list[float]) -> float:
    """Estimate a wallet's total balance from their recent trade sizes.
    Uses the assumption that experienced traders rarely put more than 10-20%
    of their balance on a single trade. We use 15% as a conservative estimate.
    """
    if not recent_trade_sizes:
        return 1000.0  # fallback default
    avg_trade = sum(recent_trade_sizes[-5:]) / len(recent_trade_sizes[-5:])
    return avg_trade / 0.15  # assume each trade is ~15% of their bankroll


def calculate_size(
    our_balance: float,
    their_trade_size: float,
    available_liquidity: float,
    recent_trade_sizes: list[float],
    current_exposure: float = 0.0,
) -> dict:
    """
    Calculate the size of our copy trade with total exposure limits.

    Strategy:
    1. Proportional: scale their trade by our relative bankroll
    2. Cap at MAX_TRADE_USDC (hard dollar cap per trade)
    3. Cap at MAX_PORTFOLIO_PCT of our balance (per-trade portfolio risk)
    4. Cap at MAX_LIQUIDITY_PCT of available liquidity (market impact)
    5. Enforce MAX_TOTAL_EXPOSURE_PCT limit (total portfolio allocation)
    6. Return 0 if below MIN_TRADE_USDC (not worth it)
    
    Returns:
        dict with:
            - size: float (USDC amount to trade, 0 if skipped)
            - reason: str (explanation)
            - exposure_after: float (projected total exposure after trade)
    """
    if our_balance <= 0 or their_trade_size <= 0:
        return {"size": 0.0, "reason": "invalid balance or trade size", "exposure_after": current_exposure}

    # Check if we're already at max total exposure
    max_total_exposure = our_balance * MAX_TOTAL_EXPOSURE_PCT
    remaining_allocation = max_total_exposure - current_exposure
    
    if remaining_allocation <= 0:
        return {
            "size": 0.0,
            "reason": f"max total exposure reached (${current_exposure:.2f} / ${max_total_exposure:.2f})",
            "exposure_after": current_exposure,
        }

    their_balance = estimate_their_balance(recent_trade_sizes)

    # Proportional scaling
    ratio = our_balance / their_balance
    proportional = their_trade_size * ratio

    # Apply caps
    portfolio_cap = our_balance * MAX_PORTFOLIO_PCT
    liquidity_cap = available_liquidity * MAX_LIQUIDITY_PCT
    exposure_cap = remaining_allocation  # Can't exceed remaining allocation

    size = min(proportional, MAX_TRADE_USDC, portfolio_cap, liquidity_cap, exposure_cap)

    if size < MIN_TRADE_USDC:
        return {
            "size": 0.0,
            "reason": f"calculated size ${size:.2f} below minimum ${MIN_TRADE_USDC}",
            "exposure_after": current_exposure,
        }

    exposure_after = current_exposure + size
    
    return {
        "size": round(size, 2),
        "reason": f"proportional=${proportional:.2f}, caps=[${MAX_TRADE_USDC}, {MAX_PORTFOLIO_PCT*100}%=${portfolio_cap:.2f}, liq={MAX_LIQUIDITY_PCT*100}%=${liquidity_cap:.2f}, remaining=${remaining_allocation:.2f}]",
        "exposure_after": round(exposure_after, 2),
    }
