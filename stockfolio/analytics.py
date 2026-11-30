"""Per-stock and portfolio risk/return metrics computed from adjusted closing prices."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from stockfolio import config
from stockfolio.models import DataError, StockDataSource, StockInfo, StockMetrics

_ANNUALIZATION = math.sqrt(config.TRADING_DAYS_PER_YEAR)


def _require_points(prices: pd.Series | pd.DataFrame, minimum: int, what: str) -> None:
    if len(prices) < minimum:
        raise ValueError(f"{what} needs at least {minimum} prices, got {len(prices)}.")


def historical_return(prices: pd.Series) -> float:
    """(final adjusted close - initial adjusted close) / initial adjusted close."""
    _require_points(prices, 2, "A historical return")
    first = float(prices.iloc[0])
    last = float(prices.iloc[-1])
    return (last - first) / first


def daily_returns(prices: pd.DataFrame | pd.Series) -> pd.DataFrame | pd.Series:
    """Simple day-over-day returns: price_t / price_(t-1) - 1, without the empty first row."""
    return prices.pct_change().dropna()


def annualized_volatility(prices: pd.Series) -> float:
    """Sample std (ddof=1) of daily returns, scaled by sqrt(trading days per year)."""
    _require_points(prices, 3, "Volatility")
    return float(daily_returns(prices).std(ddof=1)) * _ANNUALIZATION


def max_drawdown(prices: pd.Series) -> float:
    """Largest peak-to-trough fall, as a fraction <= 0 (e.g. -0.25 is a 25% drop)."""
    _require_points(prices, 1, "A drawdown")
    drawdowns = prices / prices.cummax() - 1.0
    return min(float(drawdowns.min()), 0.0)


def _iso_date(value: object) -> str:
    return pd.Timestamp(value).strftime("%Y-%m-%d")


def analyze_stock(info: StockInfo, prices: pd.Series) -> StockMetrics:
    """Compute every metric shown for one stock over the whole price series."""
    return StockMetrics(
        ticker=info.ticker,
        name=info.name,
        sector=info.sector,
        industry=info.industry,
        start_date=_iso_date(prices.index[0]),
        end_date=_iso_date(prices.index[-1]),
        start_price=float(prices.iloc[0]),
        end_price=float(prices.iloc[-1]),
        historical_return=historical_return(prices),
        volatility=annualized_volatility(prices),
        max_drawdown=max_drawdown(prices),
        trading_days=int(len(prices)),
    )


def analyze_universe(source: StockDataSource) -> list[StockMetrics]:
    """Metrics for every stock, in the same order as `source.load_stocks()`."""
    prices = source.load_prices()
    stocks = source.load_stocks()
    missing = [info.ticker for info in stocks if info.ticker not in prices.columns]
    if missing:
        raise DataError(f"No price column for: {', '.join(missing)}.")
    return [analyze_stock(info, prices[info.ticker]) for info in stocks]


def portfolio_volatility(weights: dict[str, float], prices: pd.DataFrame) -> float:
    """Annualized portfolio volatility: sqrt(w' * Cov(daily returns) * w) * sqrt(252).

    Uses the sample covariance (ddof=1) of the daily simple returns of the weighted tickers only.
    """
    if not weights:
        raise ValueError("A portfolio needs at least one weight.")
    tickers = list(weights)
    missing = [t for t in tickers if t not in prices.columns]
    if missing:
        raise DataError(f"No price column for: {', '.join(missing)}.")
    _require_points(prices, 3, "Portfolio volatility")
    covariance = daily_returns(prices[tickers]).cov(ddof=1).to_numpy(dtype=float)
    w = np.array([weights[t] for t in tickers], dtype=float)
    variance = float(w @ covariance @ w)
    return math.sqrt(max(variance, 0.0)) * _ANNUALIZATION
