"""Risk-profile strategies (Strategy pattern).

Every profile shares the same pipeline, implemented once in `RiskStrategy`:
score all stocks -> select four across sectors -> weight them -> explain the result.
The concrete strategies differ only in their RiskProfile (return appetite) and in how
`raw_weights` shares the money among the four selected stocks.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar

from stockfolio import config
from stockfolio.models import RiskProfile, ScoredStock, StockMetrics, StrategyError
from stockfolio.portfolio import bound_weights, round_weights
from stockfolio.validation import parse_profile

_PROFILE_COPY: dict[str, dict[str, str]] = {
    "conservative": {
        "weighting_label": "Inverse-volatility",
        "summary": "Protect what you have: favors steady, low-volatility stocks.",
        "description": (
            "Puts stability first. Stocks are scored mostly on how calmly their price moved, "
            "and the calmest picks receive the most money. Expect smaller swings and usually "
            "lower returns."
        ),
    },
    "balanced": {
        "weighting_label": "Return per unit of risk",
        "summary": (
            "Seek steady growth with moderate swings: rewards return earned per unit of risk."
        ),
        "description": (
            "Gives past return and price stability equal say in the score. Money goes to the "
            "stocks that earned the most return for each unit of volatility. A middle path "
            "between protecting money and chasing growth."
        ),
    },
    "growth": {
        "weighting_label": "Return-weighted (momentum)",
        "summary": (
            "Aim for higher returns and accept bigger swings: favors the strongest past "
            "performers."
        ),
        "description": (
            "Puts past performance first and accepts bigger price swings. The strongest "
            "performers score highest and receive the most money. Higher potential reward "
            "comes with deeper possible drops."
        ),
    },
}

PROFILES: dict[str, RiskProfile] = {
    key: RiskProfile(
        key=key,
        label=params["label"],
        return_appetite=float(params["return_appetite"]),
        weighting=params["weighting"],
        **_PROFILE_COPY[key],
    )
    for key, params in config.RISK_PROFILES.items()
}

# Mathematically equal scores can differ in the last bits of a float (0.25*a - 0.75*b),
# so scores are compared at this precision when ordering, letting the documented
# tie-breakers (lower volatility, then ticker) decide real ties.
_SCORE_PLACES = 12


def percentile_ranks(values: Sequence[float]) -> list[float]:
    """Percentile rank of each value in [0, 1]: (rank - 1) / (n - 1).

    Rank 1 is the lowest value; tied values share the average of their ranks. A single
    value gets 0.5.
    """
    count = len(values)
    if count == 1:
        return [0.5]
    ranks = []
    for value in values:
        below = sum(1 for other in values if other < value)
        tied = sum(1 for other in values if other == value)
        rank = below + (tied + 1) / 2
        ranks.append((rank - 1) / (count - 1))
    return ranks


def volatility_level(volatility_rank: float) -> str:
    """Plain-English volatility relative to the analyzed universe."""
    if volatility_rank < 1 / 3:
        return "low"
    if volatility_rank < 2 / 3:
        return "moderate"
    return "high"


def _pct(value: float) -> str:
    return f"{value:.1%}"


def _signed_pct(value: float) -> str:
    return f"{value:+.1%}"


def _join(items: Sequence[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} and {items[-1]}"


_NUMBER_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")


def _number_word(count: int) -> str:
    return _NUMBER_WORDS[count] if 0 <= count < len(_NUMBER_WORDS) else str(count)


def _times(ratio: float) -> str:
    rounded = round(ratio)
    if math.isclose(ratio, rounded, abs_tol=0.05):
        return f"{_number_word(rounded)} times"
    return f"about {ratio:.1f} times"


@dataclass(frozen=True)
class _SelectionTrace:
    picks: tuple[ScoredStock, ...]
    skipped: tuple[tuple[ScoredStock, ScoredStock], ...]  # (passed-over stock, its sector's pick)
    second_in_sector: tuple[ScoredStock, ...]


def _trace_selection(scored: Sequence[ScoredStock]) -> _SelectionTrace:
    ordered = sorted(scored, key=lambda s: s.score_rank)
    candidates = [s for s in ordered if s.eligible] + [s for s in ordered if not s.eligible]
    picks: list[ScoredStock] = []
    by_sector: dict[str, list[ScoredStock]] = {}
    skipped: list[tuple[ScoredStock, ScoredStock]] = []

    for stock in candidates:
        if len(picks) == config.PORTFOLIO_SIZE:
            break
        holders = by_sector.setdefault(stock.metrics.sector, [])
        if len(holders) < config.MAX_PER_SECTOR:
            picks.append(stock)
            holders.append(stock)
        else:
            skipped.append((stock, holders[0]))

    second: list[ScoredStock] = []
    if len(picks) < config.PORTFOLIO_SIZE and len(by_sector) >= config.MIN_SECTORS:
        chosen = {s.metrics.ticker for s in picks}
        for stock in candidates:
            if len(picks) == config.PORTFOLIO_SIZE:
                break
            holders = by_sector[stock.metrics.sector]
            if stock.metrics.ticker not in chosen and len(holders) < config.MAX_PER_SECTOR + 1:
                picks.append(stock)
                holders.append(stock)
                second.append(stock)
        doubled = {s.metrics.ticker for s in second}
        skipped = [pair for pair in skipped if pair[0].metrics.ticker not in doubled]

    sector_count = len({s.metrics.sector for s in picks})
    if len(picks) < config.PORTFOLIO_SIZE or sector_count < config.MIN_SECTORS:
        raise StrategyError(
            f"Cannot build a {config.PORTFOLIO_SIZE}-stock portfolio spanning at least "
            f"{config.MIN_SECTORS} sectors from {len(scored)} stocks in "
            f"{len({s.metrics.sector for s in scored})} sectors."
        )
    return _SelectionTrace(tuple(picks), tuple(skipped), tuple(second))


class RiskStrategy(ABC):
    """Shared scoring, selection, weighting and explanation logic for every risk profile."""

    key: ClassVar[str]
    meaning: ClassVar[str]
    weighting_rule: ClassVar[str]
    weight_reason: ClassVar[str]

    def __init__(self) -> None:
        self.profile: RiskProfile = PROFILES[self.key]

    def score(self, metrics: list[StockMetrics]) -> list[ScoredStock]:
        """Score every stock: alpha * return_rank - (1 - alpha) * volatility_rank, best first.

        Ties are broken by lower volatility, then by ticker.
        """
        if not metrics:
            return []
        alpha = self.profile.return_appetite
        return_ranks = percentile_ranks([m.historical_return for m in metrics])
        volatility_ranks = percentile_ranks([m.volatility for m in metrics])
        rows = [
            (m, rr, vr, alpha * rr - (1 - alpha) * vr)
            for m, rr, vr in zip(metrics, return_ranks, volatility_ranks)
        ]
        rows.sort(key=lambda row: (-round(row[3], _SCORE_PLACES), row[0].volatility, row[0].ticker))
        return [
            ScoredStock(
                metrics=m,
                return_rank=float(rr),
                volatility_rank=float(vr),
                score=float(score),
                score_rank=position,
                eligible=m.historical_return > 0,
            )
            for position, (m, rr, vr, score) in enumerate(rows, start=1)
        ]

    def select(self, scored: list[ScoredStock]) -> list[ScoredStock]:
        """Pick PORTFOLIO_SIZE stocks in score order, at most MAX_PER_SECTOR per sector.

        Positive-return stocks come first; others fill in only if too few sectors are covered.
        If fewer than PORTFOLIO_SIZE sectors exist, one sector may hold a second stock as long
        as at least MIN_SECTORS remain. Raises StrategyError if no valid portfolio exists.
        """
        return list(_trace_selection(scored).picks)

    @abstractmethod
    def raw_weights(self, selected: list[ScoredStock]) -> dict[str, float]:
        """Unnormalized, positive weight for each selected ticker."""

    def weights(self, selected: list[ScoredStock]) -> dict[str, float]:
        """Raw weights normalized, bounded to [MIN_WEIGHT, MAX_WEIGHT] and rounded to sum to 1."""
        return round_weights(bound_weights(self.raw_weights(selected)))

    def explain_holding(
        self,
        stock: ScoredStock,
        weight: float,
        universe_size: int,
        *,
        second_in_sector: bool = False,
    ) -> str:
        """Two or three sentences on why this stock was picked and why it gets this weight."""
        m = stock.metrics
        ranking = (
            f"{m.ticker} ranks #{stock.score_rank} of {universe_size} on the {self.profile.label} "
            f"score: it returned {_signed_pct(m.historical_return)} over the period with "
            f"{volatility_level(stock.volatility_rank)} volatility ({_pct(m.volatility)}) "
            "compared with the other stocks."
        )
        if second_in_sector:
            sector = (
                f"It is a second {m.sector} stock, allowed only because the data has fewer "
                f"than {config.PORTFOLIO_SIZE} sectors to choose from."
            )
        elif stock.eligible:
            sector = (
                f"It is the top-scoring {m.sector} stock with a positive return, so it adds "
                "that sector to the portfolio."
            )
        else:
            sector = (
                f"Its return was not positive, but too few sectors had a positive-return stock, "
                f"so it was added as the top-scoring {m.sector} stock."
            )
        if math.isclose(weight, config.MAX_WEIGHT, abs_tol=1e-9):
            limit = ", the most any one stock may hold,"
        elif math.isclose(weight, config.MIN_WEIGHT, abs_tol=1e-9):
            limit = ", the least any holding may receive,"
        else:
            limit = ""
        sizing = f"It receives {_pct(weight)}{limit} because {self.weight_reason}."
        return " ".join((ranking, sector, sizing))

    def explain_profile(self) -> list[str]:
        """Four sentences: what the profile means, its alpha, weighting rule and sector rule."""
        alpha = self.profile.return_appetite
        if alpha < 0.5:
            effect = f"low volatility counts {_times((1 - alpha) / alpha)} as much as high return"
        elif alpha > 0.5:
            ratio = _times(alpha / (1 - alpha))
            effect = f"high past return counts {ratio} as much as low volatility"
        else:
            effect = "past return and low volatility count equally"
        return [
            self.meaning,
            (
                f"Its return appetite (alpha) is {alpha:.2f}, so each stock's score is "
                f"{alpha:.2f} × return rank − {1 - alpha:.2f} × volatility rank: {effect}."
            ),
            (
                f"Money is split with the {self.profile.weighting_label.lower()} rule: "
                f"{self.weighting_rule}; every weight is then kept between "
                f"{config.MIN_WEIGHT:.0%} and {config.MAX_WEIGHT:.0%}."
            ),
            (
                f"For diversification the portfolio holds {_number_word(config.PORTFOLIO_SIZE)} "
                f"stocks and takes at most {_number_word(config.MAX_PER_SECTOR)} from each "
                "sector, so no single sector dominates."
            ),
        ]

    def explain_selection(self, scored: list[ScoredStock]) -> list[str]:
        """Sentences describing how the holdings were chosen from the scored universe."""
        trace = _trace_selection(scored)
        total = len(scored)
        eligible = sum(1 for s in scored if s.eligible)
        if eligible == total:
            positive = "all of them had a positive return over the period"
        elif eligible == 0:
            positive = "none of them had a positive return over the period"
        else:
            positive = f"{eligible} of them had a positive return over the period"
        sentences = [
            f"All {total} stocks were scored with the {self.profile.label} formula and ranked; "
            f"{positive}, and positive-return stocks are considered first."
        ]

        fallback = [s.metrics.ticker for s in trace.picks if not s.eligible]
        if fallback:
            verb = "was" if len(fallback) == 1 else "were"
            sentences.append(
                f"Too few sectors had a positive-return stock, so {_join(fallback)} {verb} "
                "added from the remaining stocks in score order."
            )
        else:
            sentences.append(
                "Positive-return stocks covered enough sectors, so no zero- or negative-return "
                "stock was needed."
            )

        sectors = list(dict.fromkeys(s.metrics.sector for s in trace.picks))
        if trace.second_in_sector:
            doubled = [s.metrics.ticker for s in trace.second_in_sector]
            if len(doubled) == 1:
                role = "is a second stock from its"
            else:
                role = "are second stocks from their"
            sentences.append(
                f"The data has only {len(sectors)} sectors, so {_join(doubled)} {role} sector; "
                f"the portfolio still spans {len(sectors)} sectors."
            )
        tickers_by_sector = {
            sector: ", ".join(s.metrics.ticker for s in trace.picks if s.metrics.sector == sector)
            for sector in sectors
        }
        picks_by_sector = [f"{sector} ({tickers})" for sector, tickers in tickers_by_sector.items()]
        sentences.append(
            "Walking down the ranking and taking the best available stock from each new sector "
            f"gives {len(trace.picks)} holdings across {len(sectors)} sectors: "
            f"{_join(picks_by_sector)}."
        )

        if trace.skipped:
            top, holder = trace.skipped[0]
            count = len(trace.skipped)
            noun = "stock was" if count == 1 else "stocks were"
            pronoun = "its" if count == 1 else "their"
            sentences.append(
                f"{count} {noun} skipped along the way because {pronoun} sector was already "
                f"taken; the highest-scoring was {top.metrics.ticker} (#{top.score_rank}), since "
                f"{holder.metrics.ticker} already represents {top.metrics.sector}."
            )
        else:
            sentences.append("No stock had to be skipped for sharing a sector with a better pick.")
        return sentences


def _positive_volatility(stock: ScoredStock) -> float:
    volatility = stock.metrics.volatility
    if not volatility > 0:
        raise StrategyError(
            f"{stock.metrics.ticker} has zero volatility, so risk-based weights are undefined."
        )
    return volatility


def _floored_return(stock: ScoredStock) -> float:
    return max(stock.metrics.historical_return, 0.0) + config.RETURN_FLOOR


class ConservativeStrategy(RiskStrategy):
    """Low-volatility tilt; inverse-volatility weights."""

    key = "conservative"
    meaning = (
        "Conservative is for beginners who mainly want to protect their money: it prefers stocks "
        "whose prices moved calmly, accepting lower returns in exchange for smaller swings."
    )
    weighting_rule = (
        "each stock's raw weight is 1 ÷ its volatility, so calmer stocks get more money"
    )
    weight_reason = (
        "Conservative weighting sizes each holding by 1 ÷ volatility, so calmer stocks get more "
        "money"
    )

    def raw_weights(self, selected: list[ScoredStock]) -> dict[str, float]:
        return {s.metrics.ticker: 1.0 / _positive_volatility(s) for s in selected}


class BalancedStrategy(RiskStrategy):
    """Equal say for return and volatility; return-per-risk weights."""

    key = "balanced"
    meaning = (
        "Balanced is for beginners who want growth without big surprises: it looks for stocks "
        "that earned a good return without wild price swings."
    )
    weighting_rule = (
        f"each stock's raw weight is (its return, floored at 0, + {config.RETURN_FLOOR:.0%}) ÷ "
        "its volatility, so money follows return earned per unit of risk"
    )
    weight_reason = (
        "Balanced weighting sizes each holding by the return it earned per unit of volatility"
    )

    def raw_weights(self, selected: list[ScoredStock]) -> dict[str, float]:
        return {s.metrics.ticker: _floored_return(s) / _positive_volatility(s) for s in selected}


class GrowthStrategy(RiskStrategy):
    """High-return tilt; momentum (return-proportional) weights."""

    key = "growth"
    meaning = (
        "Growth is for beginners who can accept bigger ups and downs in pursuit of higher returns: "
        "it favors the stocks that performed best over the period."
    )
    weighting_rule = (
        f"each stock's raw weight is its return, floored at 0, + {config.RETURN_FLOOR:.0%}, so "
        "money follows past performance"
    )
    weight_reason = (
        "Growth weighting sizes each holding by its past return, so stronger performers get more "
        "money"
    )

    def raw_weights(self, selected: list[ScoredStock]) -> dict[str, float]:
        return {s.metrics.ticker: _floored_return(s) for s in selected}


STRATEGIES: dict[str, type[RiskStrategy]] = {
    cls.key: cls for cls in (ConservativeStrategy, BalancedStrategy, GrowthStrategy)
}
if set(STRATEGIES) != set(config.RISK_PROFILES):
    raise RuntimeError("Every profile in config.RISK_PROFILES needs exactly one strategy class.")


def get_strategy(profile_key: str) -> RiskStrategy:
    """Return the strategy for a profile key; raises ValidationError for an unknown key."""
    return STRATEGIES[parse_profile(profile_key)]()
