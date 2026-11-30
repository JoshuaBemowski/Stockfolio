"""Service layer (Facade): turns raw user input into a complete PortfolioSuggestion."""

from __future__ import annotations

import math

import pandas as pd

from stockfolio.analytics import analyze_universe, portfolio_volatility
from stockfolio.models import (
    DatasetInfo,
    Holding,
    PortfolioSuggestion,
    RiskProfile,
    StockDataSource,
    StockMetrics,
)
from stockfolio.portfolio import (
    allocate_dollars,
    decline_scenario,
    equal_weight_comparison,
    final_value,
    portfolio_return,
)
from stockfolio.strategies import PROFILES, get_strategy
from stockfolio.validation import validate_inputs


def _share_text(count: int) -> str:
    return f"{100 / count:.1f}".removesuffix(".0") + "%"


class PortfolioService:
    """One entry point for the web layer: validate -> analyze -> strategy -> portfolio math."""

    def __init__(self, source: StockDataSource | None = None) -> None:
        if source is None:
            from stockfolio.data_loader import StockRepository

            source = StockRepository()
        self._source = source
        self._analysis: tuple[StockMetrics, ...] | None = None
        self._prices: pd.DataFrame | None = None

    def dataset_info(self) -> DatasetInfo:
        return self._source.dataset_info()

    def profiles(self) -> list[RiskProfile]:
        return list(PROFILES.values())

    def stock_analysis(self) -> list[StockMetrics]:
        """Metrics for every stock (computed once), in the data source's order."""
        if self._analysis is None:
            self._analysis = tuple(analyze_universe(self._source))
        return list(self._analysis)

    def _price_frame(self) -> pd.DataFrame:
        if self._prices is None:
            self._prices = self._source.load_prices()
        return self._prices

    def price_history(self, points: int = 52) -> dict[str, list[float]]:
        """Evenly spaced adjusted closes per ticker (first and last day always included)."""
        if points < 2:
            raise ValueError("A price history needs at least 2 points.")
        prices = self._price_frame()
        rows = len(prices)
        if rows <= points:
            positions = list(range(rows))
        else:
            positions = [i * (rows - 1) // (points - 1) for i in range(points)]
        return {
            m.ticker: [float(value) for value in prices[m.ticker].iloc[positions]]
            for m in self.stock_analysis()
        }

    def suggest(self, amount_raw: object, profile_raw: object) -> PortfolioSuggestion:
        """Build the full suggestion; raises ValidationError for bad input."""
        validated = validate_inputs(amount_raw, profile_raw)
        amount = validated.amount
        metrics = self.stock_analysis()
        strategy = get_strategy(validated.profile_key)
        profile = strategy.profile

        scored = strategy.score(metrics)
        selected = strategy.select(scored)
        weights = strategy.weights(selected)
        allocations = allocate_dollars(amount, weights)

        returns = {m.ticker: m.historical_return for m in metrics}
        ret = portfolio_return(weights, returns)
        value = final_value(amount, ret)
        volatility = portfolio_volatility(weights, self._price_frame())
        weighted_avg_volatility = math.fsum(
            weights[s.metrics.ticker] * s.metrics.volatility for s in selected
        )

        tickers = [s.metrics.ticker for s in selected]
        all_tickers = [m.ticker for m in metrics]
        equal_weight = equal_weight_comparison(
            amount,
            tickers,
            returns,
            label=f"Equal-weight (same {len(tickers)} stocks)",
            description=(
                f"The same {len(tickers)} stocks with {_share_text(len(tickers))} each instead "
                f"of the {profile.label} weights, showing what the weighting adds."
            ),
        )
        universe_equal_weight = equal_weight_comparison(
            amount,
            all_tickers,
            returns,
            label=f"Equal-weight (all {len(all_tickers)} stocks)",
            description=(
                f"Every analyzed stock with {_share_text(len(all_tickers))} each: a simple, "
                "fully diversified benchmark with no stock picking."
            ),
        )
        scenario = decline_scenario(allocations)

        holdings = []
        seen_sectors: set[str] = set()
        for stock in selected:
            m = stock.metrics
            weight = weights[m.ticker]
            holdings.append(
                Holding(
                    ticker=m.ticker,
                    name=m.name,
                    sector=m.sector,
                    weight=weight,
                    amount=allocations[m.ticker],
                    historical_return=m.historical_return,
                    volatility=m.volatility,
                    score=stock.score,
                    score_rank=stock.score_rank,
                    estimated_value=round(allocations[m.ticker] * (1 + m.historical_return), 2),
                    reason=strategy.explain_holding(
                        stock, weight, len(metrics), second_in_sector=m.sector in seen_sectors
                    ),
                )
            )
            seen_sectors.add(m.sector)

        return PortfolioSuggestion(
            amount=amount,
            profile=profile,
            holdings=tuple(holdings),
            sectors=tuple(dict.fromkeys(h.sector for h in holdings)),
            portfolio_return=ret,
            final_value=value,
            gain=round(value - amount, 2),
            portfolio_volatility=volatility,
            weighted_avg_volatility=weighted_avg_volatility,
            equal_weight=equal_weight,
            universe_equal_weight=universe_equal_weight,
            scenario=scenario,
            selection_explanation=tuple(strategy.explain_selection(scored)),
            profile_explanation=tuple(strategy.explain_profile()),
            dataset=self.dataset_info(),
        )
