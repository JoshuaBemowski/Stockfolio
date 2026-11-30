"""Project-wide constants. Every tunable number in the strategy lives here."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
PRICES_FILE = "prices.csv"
STOCKS_FILE = "stocks.csv"
METADATA_FILE = "metadata.json"

# Stock universe: 20 large, well-known U.S. companies chosen to span many sectors.
# Sector labels are NOT hard-coded here; they come from the data source (Yahoo Finance).
UNIVERSE = (
    "AAPL", "MSFT", "NVDA",
    "GOOGL", "META",
    "AMZN", "TSLA",
    "JNJ", "UNH", "LLY",
    "JPM", "V",
    "PG", "KO", "WMT",
    "XOM", "CVX",
    "NEE", "DUK",
    "CAT",
)

# Historical period requested from Yahoo Finance. The end date is exclusive in yfinance,
# so the last trading day in the dataset is 2026-11-27.
PERIOD_START = "2025-11-28"
PERIOD_END_EXCLUSIVE = "2026-11-28"
MIN_TRADING_DAYS = 240

TRADING_DAYS_PER_YEAR = 252

# Portfolio construction rules shared by every risk profile.
PORTFOLIO_SIZE = 4
MIN_SECTORS = 3
MAX_PER_SECTOR = 1
MIN_WEIGHT = 0.10
MAX_WEIGHT = 0.40
WEIGHT_DECIMALS = 4  # weights are rounded to basis points (0.01%)
RETURN_FLOOR = 0.01  # floor added to returns when they drive weights, so no weight is zero

DECLINE_SCENARIO = 0.10

# Input limits for the investment amount, in U.S. dollars.
MIN_AMOUNT = 1.00
MAX_AMOUNT = 100_000_000.00

# Risk profile parameters.
#   target_risk (tau): the volatility percentile rank the profile is comfortable with
#     (0 = calmest stock in the universe, 0.5 = middle of the pack, 1 = most volatile).
#   return_appetite (alpha): how much past return counts versus closeness to the target risk.
#     score = alpha * return_rank - (1 - alpha) * |volatility_rank - target_risk|
#   weighting: how the four selected stocks share the money
#     inverse_volatility -> raw weight = 1 / volatility
#     return_per_risk    -> raw weight = (max(return, 0) + RETURN_FLOOR) / volatility
#     return             -> raw weight = max(return, 0) + RETURN_FLOOR
# Calibration: alpha and tau were checked against the dataset so that the three profiles
# produce portfolios ordered by risk (Conservative < Balanced < Growth volatility).
RISK_PROFILES = {
    "conservative": {
        "label": "Conservative", "target_risk": 0.0, "return_appetite": 0.30,
        "weighting": "inverse_volatility",
    },
    "balanced": {
        "label": "Balanced", "target_risk": 0.5, "return_appetite": 0.50,
        "weighting": "return_per_risk",
    },
    "growth": {
        "label": "Growth", "target_risk": 1.0, "return_appetite": 0.65,
        "weighting": "return",
    },
}

DATA_SOURCE_NAME = "Yahoo Finance via the yfinance Python library"
DATA_SOURCE_URL = "https://github.com/ranaroussi/yfinance"
