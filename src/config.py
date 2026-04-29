import os
from dotenv import load_dotenv

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), '..', '.env'))

PRIVATE_KEY = os.getenv("PRIVATE_KEY")
PROXY_WALLET = os.getenv("PROXY_WALLET")
HOST = os.getenv("POLYMARKET_HOST", "https://clob.polymarket.com")
CHAIN_ID = int(os.getenv("CHAIN_ID", "137"))

# CLOB API credentials (auto-generated on first run)
POLY_API_KEY = os.getenv("POLY_API_KEY")
POLY_SECRET = os.getenv("POLY_SECRET")
POLY_PASSPHRASE = os.getenv("POLY_PASSPHRASE")

# Sizing config
MAX_TRADE_USDC = float(os.getenv("MAX_TRADE_USDC", "50"))
MAX_PORTFOLIO_PCT = float(os.getenv("MAX_PORTFOLIO_PCT", "0.05"))
MIN_TRADE_USDC = float(os.getenv("MIN_TRADE_USDC", "1"))
MAX_LIQUIDITY_PCT = float(os.getenv("MAX_LIQUIDITY_PCT", "0.50"))
MAX_TOTAL_EXPOSURE_PCT = float(os.getenv("MAX_TOTAL_EXPOSURE_PCT", "0.30"))

# Leaderboard config
TOP_WALLETS_COUNT = int(os.getenv("TOP_WALLETS_COUNT", "10"))
LEADERBOARD_PERIOD = os.getenv("LEADERBOARD_PERIOD", "WEEK")

# Wallet quality thresholds
MIN_TRADE_HISTORY = int(os.getenv("MIN_TRADE_HISTORY", "50"))
MIN_ROI_PCT = float(os.getenv("MIN_ROI_PCT", "5.0"))
MIN_CONSISTENCY_TRADES_PER_DAY = float(os.getenv("MIN_CONSISTENCY_TRADES_PER_DAY", "1.0"))
MIN_AVG_TRADE_SIZE = float(os.getenv("MIN_AVG_TRADE_SIZE", "10.0"))

# Bot strategy
STRATEGY = os.getenv("STRATEGY", "COPY_EXITS")

# Safety filters
MIN_MARKET_CLOSE_HOURS = int(os.getenv("MIN_MARKET_CLOSE_HOURS", "24"))
MIN_PRICE = float(os.getenv("MIN_PRICE", "0.05"))
MAX_PRICE = float(os.getenv("MAX_PRICE", "0.95"))

# Slippage protection
MAX_SLIPPAGE_PCT = float(os.getenv("MAX_SLIPPAGE_PCT", "0.02"))  # 2% default
MIN_ORDERBOOK_DEPTH_USDC = float(os.getenv("MIN_ORDERBOOK_DEPTH_USDC", "100"))  # $100 min liquidity at best levels

# URLs
DATA_API = "https://data-api.polymarket.com"
GAMMA_API = "https://gamma-api.polymarket.com"

# Poll interval (seconds)
POLL_INTERVAL = 30
