"""Shared data types passed between the data, domain, service and web layers.

All records are frozen dataclasses so a result cannot be modified after it is computed.
Dates are ISO strings (YYYY-MM-DD). Returns, volatilities and weights are decimal
fractions (0.125 means 12.5%). Money is in U.S. dollars.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Protocol

import pandas as pd


class DataError(Exception):
    """The dataset on disk is missing, malformed, or fails a quality check."""


class ValidationError(Exception):
    """User input is invalid. `errors` maps a form field name to a readable message."""

    def __init__(self, errors: dict[str, str]):
        self.errors = dict(errors)
        super().__init__("; ".join(f"{k}: {v}" for k, v in self.errors.items()))


class StrategyError(Exception):
    """A portfolio that satisfies the construction rules cannot be built from the data."""


@dataclass(frozen=True)
class StockInfo:
    ticker: str
    name: str
    sector: str
    industry: str
    sector_source: str


@dataclass(frozen=True)
class DatasetInfo:
    source: str
    source_url: str
    start_date: str
    end_date: str
    trading_days: int
    ticker_count: int
    sector_count: int
    fetched_at: str


class StockDataSource(Protocol):
    """What the domain and service layers need from the data layer."""

    def load_prices(self) -> pd.DataFrame:
        """Adjusted closing prices. DatetimeIndex (ascending), one float column per ticker."""

    def load_stocks(self) -> list[StockInfo]:
        """One StockInfo per ticker, in the same order as the price columns."""

    def dataset_info(self) -> DatasetInfo:
        """Provenance of the dataset (source, period, size)."""


@dataclass(frozen=True)
class StockMetrics:
    ticker: str
    name: str
    sector: str
    industry: str
    start_date: str
    end_date: str
    start_price: float
    end_price: float
    historical_return: float
    volatility: float
    max_drawdown: float
    trading_days: int


@dataclass(frozen=True)
class RiskProfile:
    key: str
    label: str
    target_risk: float
    return_appetite: float
    weighting: str
    weighting_label: str
    summary: str
    description: str


@dataclass(frozen=True)
class ScoredStock:
    metrics: StockMetrics
    return_rank: float
    volatility_rank: float
    score: float
    score_rank: int
    eligible: bool


@dataclass(frozen=True)
class ValidatedInput:
    amount: float
    profile_key: str


@dataclass(frozen=True)
class Holding:
    ticker: str
    name: str
    sector: str
    weight: float
    amount: float
    historical_return: float
    volatility: float
    score: float
    score_rank: int
    estimated_value: float
    reason: str


@dataclass(frozen=True)
class Comparison:
    label: str
    description: str
    tickers: tuple[str, ...]
    weights: dict[str, float]
    portfolio_return: float
    final_value: float
    gain: float


@dataclass(frozen=True)
class ScenarioLine:
    ticker: str
    amount: float
    loss: float
    remaining: float


@dataclass(frozen=True)
class DeclineScenario:
    decline_pct: float
    starting_value: float
    estimated_loss: float
    remaining_value: float
    lines: tuple[ScenarioLine, ...]


@dataclass(frozen=True)
class PortfolioSuggestion:
    amount: float
    profile: RiskProfile
    holdings: tuple[Holding, ...]
    sectors: tuple[str, ...]
    portfolio_return: float
    final_value: float
    gain: float
    portfolio_volatility: float
    weighted_avg_volatility: float
    equal_weight: Comparison
    universe_equal_weight: Comparison
    scenario: DeclineScenario
    selection_explanation: tuple[str, ...]
    profile_explanation: tuple[str, ...]
    dataset: DatasetInfo
    disclaimer: str = field(
        default=(
            "Educational illustration only. Based on past prices, which do not predict "
            "future results. Not financial advice; no trades are placed."
        )
    )

    def to_dict(self) -> dict:
        return asdict(self)
