"""Shared fixtures.

`FakeRepository` is a tiny, hand-checkable dataset (8 stocks, 5 sectors, 6 trading days)
that implements `models.StockDataSource`. Domain and web tests use it so they do not depend
on the real yfinance snapshot. Tests that need the real snapshot use `real_repo`.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stockfolio import config  # noqa: E402
from stockfolio.models import DatasetInfo, StockInfo  # noqa: E402

FAKE_DATES = pd.to_datetime(
    ["2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07", "2025-01-08", "2025-01-09"]
)

# ticker: (name, sector, prices). Returns: AAA +50%, BBB +10%, CCC +10%, DDD -25%,
# EEE +5%, FFF +20%, GGG +10%, HHH +4%.
FAKE_STOCKS = {
    "AAA": ("Alpha Tech Inc.", "Technology", [100.0, 110.0, 105.0, 120.0, 130.0, 150.0]),
    "BBB": ("Beta Systems Corp.", "Technology", [50.0, 51.0, 52.0, 51.0, 53.0, 55.0]),
    "CCC": ("Care Health Co.", "Healthcare", [20.0, 20.5, 21.0, 21.5, 21.0, 22.0]),
    "DDD": ("Delta Pharma Ltd.", "Healthcare", [80.0, 70.0, 75.0, 72.0, 68.0, 60.0]),
    "EEE": ("Edison Power Co.", "Utilities", [40.0, 40.4, 40.8, 41.0, 41.4, 42.0]),
    "FFF": ("Frontier Energy Inc.", "Energy", [60.0, 66.0, 57.0, 69.0, 63.0, 72.0]),
    "GGG": ("Granite Bank Corp.", "Financial Services", [30.0, 31.0, 30.0, 32.0, 31.0, 33.0]),
    "HHH": ("Harbor Foods Inc.", "Consumer Defensive", [10.0, 10.1, 10.2, 10.3, 10.2, 10.4]),
}


class FakeRepository:
    """In-memory implementation of models.StockDataSource."""

    def __init__(self, stocks: dict | None = None):
        self._stocks = stocks or FAKE_STOCKS

    def load_prices(self) -> pd.DataFrame:
        frame = pd.DataFrame(
            {ticker: prices for ticker, (_, _, prices) in self._stocks.items()},
            index=FAKE_DATES[: len(next(iter(self._stocks.values()))[2])],
        )
        frame.index.name = "Date"
        return frame

    def load_stocks(self) -> list[StockInfo]:
        return [
            StockInfo(ticker=t, name=name, sector=sector, industry=f"{sector} industry",
                      sector_source="test fixture")
            for t, (name, sector, _) in self._stocks.items()
        ]

    def dataset_info(self) -> DatasetInfo:
        prices = self.load_prices()
        return DatasetInfo(
            source="Test fixture",
            source_url="",
            start_date=prices.index[0].strftime("%Y-%m-%d"),
            end_date=prices.index[-1].strftime("%Y-%m-%d"),
            trading_days=len(prices),
            ticker_count=len(self._stocks),
            sector_count=len({s for _, s, _ in self._stocks.values()}),
            fetched_at="2025-01-10T00:00:00Z",
        )


@pytest.fixture
def fake_repo() -> FakeRepository:
    return FakeRepository()


@pytest.fixture
def fake_service(fake_repo):
    from stockfolio.service import PortfolioService

    return PortfolioService(fake_repo)


@pytest.fixture
def real_repo():
    prices_path = config.DATA_DIR / config.PRICES_FILE
    if not prices_path.exists():
        pytest.skip("real dataset snapshot not present")
    from stockfolio.data_loader import StockRepository

    return StockRepository()


@pytest.fixture
def real_service(real_repo):
    from stockfolio.service import PortfolioService

    return PortfolioService(real_repo)
