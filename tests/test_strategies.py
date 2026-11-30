"""Strategy pattern: ranking, scoring, sector-aware selection, weighting and explanations."""

import math
import random
import re
import statistics

import pytest

from conftest import FakeRepository
from stockfolio import config
from stockfolio.analytics import analyze_universe
from stockfolio.models import StockMetrics, StrategyError, ValidationError
from stockfolio.strategies import (
    PROFILES,
    BalancedStrategy,
    ConservativeStrategy,
    GrowthStrategy,
    RiskStrategy,
    get_strategy,
    percentile_ranks,
    volatility_level,
)

PROFILE_KEYS = ["conservative", "balanced", "growth"]
STRATEGY_CLASSES = {
    "conservative": ConservativeStrategy,
    "balanced": BalancedStrategy,
    "growth": GrowthStrategy,
}

# Ranks over the 8 fake stocks; n - 1 = 7. BBB, CCC and GGG tie at +10% and share rank 5.
RETURN_RANKS = {"DDD": 0, "HHH": 1 / 7, "EEE": 2 / 7, "BBB": 4 / 7, "CCC": 4 / 7, "GGG": 4 / 7,
                "FFF": 6 / 7, "AAA": 1}
VOLATILITY_RANKS = {"EEE": 0, "HHH": 1 / 7, "BBB": 2 / 7, "CCC": 3 / 7, "GGG": 4 / 7, "DDD": 5 / 7,
                    "AAA": 6 / 7, "FFF": 1}

# Ties (e.g. Conservative HHH = BBB = -1/14, DDD = FFF = -15/28) go to the lower volatility.
SCORE_ORDER = {
    "conservative": ["EEE", "HHH", "BBB", "CCC", "GGG", "AAA", "DDD", "FFF"],
    "balanced": ["EEE", "BBB", "CCC", "AAA", "HHH", "GGG", "FFF", "DDD"],
    "growth": ["AAA", "FFF", "BBB", "CCC", "GGG", "EEE", "HHH", "DDD"],
}
SELECTION = {
    "conservative": ["EEE", "HHH", "BBB", "CCC"],
    "balanced": ["EEE", "BBB", "CCC", "HHH"],
    "growth": ["AAA", "FFF", "CCC", "GGG"],
}

FALLBACK_STOCKS = {
    "TUP": ("Tech Up Inc.", "Technology", [100.0, 102.0, 104.0, 106.0, 108.0, 110.0]),
    "TUQ": ("Tech Up Two Inc.", "Technology", [50.0, 50.5, 52.0, 51.5, 54.0, 55.0]),
    "HUP": ("Health Up Co.", "Healthcare", [20.0, 20.2, 20.4, 20.6, 20.8, 21.0]),
    "EDN": ("Energy Down Co.", "Energy", [40.0, 39.0, 39.5, 38.0, 38.5, 38.0]),
    "UDN": ("Utility Down Co.", "Utilities", [30.0, 29.5, 29.8, 29.0, 29.2, 28.5]),
    "FDN": ("Finance Down Co.", "Financial Services", [10.0, 9.5, 9.8, 9.0, 9.2, 9.0]),
}
THREE_SECTOR_STOCKS = {
    "TA": ("Tech A Inc.", "Technology", [100.0, 103.0, 101.0, 106.0, 108.0, 112.0]),
    "TB": ("Tech B Inc.", "Technology", [50.0, 51.0, 50.5, 52.0, 53.0, 54.0]),
    "HA": ("Health A Co.", "Healthcare", [20.0, 20.4, 20.2, 20.8, 21.0, 21.4]),
    "HB": ("Health B Co.", "Healthcare", [30.0, 30.3, 30.1, 30.6, 30.9, 31.2]),
    "UA": ("Utility A Co.", "Utilities", [40.0, 40.2, 40.4, 40.5, 40.8, 41.0]),
}
TWO_SECTOR_STOCKS = {t: v for t, v in THREE_SECTOR_STOCKS.items() if v[1] != "Utilities"}


def make_metrics(ticker: str, sector: str, ret: float, vol: float) -> StockMetrics:
    return StockMetrics(
        ticker=ticker, name=f"{ticker} Inc.", sector=sector, industry=f"{sector} industry",
        start_date="2025-01-02", end_date="2025-01-09", start_price=100.0,
        end_price=100.0 * (1 + ret), historical_return=ret, volatility=vol, max_drawdown=0.0,
        trading_days=6,
    )


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


def manual_volatility(prices: list[float]) -> float:
    returns = [prices[i] / prices[i - 1] - 1 for i in range(1, len(prices))]
    return statistics.stdev(returns) * math.sqrt(252)


@pytest.fixture
def metrics(fake_repo) -> list[StockMetrics]:
    return analyze_universe(fake_repo)


@pytest.fixture
def manual_vols(fake_repo) -> dict[str, float]:
    prices = fake_repo.load_prices()
    return {t: manual_volatility(prices[t].tolist()) for t in prices.columns}


def pipeline(key: str, metrics: list[StockMetrics]):
    strategy = get_strategy(key)
    scored = strategy.score(metrics)
    selected = strategy.select(scored)
    return strategy, scored, selected, strategy.weights(selected)


class TestPercentileRanks:
    def test_distinct_values(self):
        assert percentile_ranks([10, 20, 30]) == [0.0, 0.5, 1.0]

    def test_input_order_is_preserved(self):
        assert percentile_ranks([30, 10, 20]) == [1.0, 0.0, 0.5]

    def test_ties_take_the_average_rank(self):
        # Ranks 1, 2.5, 2.5, 4 -> (rank - 1) / 3
        assert percentile_ranks([1, 2, 2, 3]) == [0.0, 0.5, 0.5, 1.0]
        assert percentile_ranks([5, 5, 1, 9, 5]) == pytest.approx([0.5, 0.5, 0.0, 1.0, 0.5])

    def test_all_equal(self):
        assert percentile_ranks([3, 3, 3]) == [0.5, 0.5, 0.5]

    def test_single_value_is_half(self):
        assert percentile_ranks([42.0]) == [0.5]

    def test_fake_universe_ranks(self, metrics):
        tickers = [m.ticker for m in metrics]
        rr = dict(zip(tickers, percentile_ranks([m.historical_return for m in metrics])))
        vr = dict(zip(tickers, percentile_ranks([m.volatility for m in metrics])))
        assert rr == pytest.approx(RETURN_RANKS)
        assert vr == pytest.approx(VOLATILITY_RANKS)


@pytest.mark.parametrize(
    "rank, level",
    [
        (0.0, "low"),
        (0.33, "low"),
        (1 / 3, "moderate"),
        (0.5, "moderate"),
        (2 / 3, "high"),
        (1.0, "high"),
    ],
)
def test_volatility_level_thresholds(rank, level):
    assert volatility_level(rank) == level


class TestProfilesAndRegistry:
    def test_profiles_follow_config(self):
        assert list(PROFILES) == list(config.RISK_PROFILES) == PROFILE_KEYS
        for key, profile in PROFILES.items():
            params = config.RISK_PROFILES[key]
            assert profile.key == key
            assert profile.label == params["label"]
            assert profile.return_appetite == params["return_appetite"]
            assert profile.weighting == params["weighting"]
            assert profile.weighting_label and profile.summary
            assert 2 <= len(sentences(profile.description)) <= 3

    def test_alphas(self):
        assert [PROFILES[k].return_appetite for k in PROFILE_KEYS] == [0.25, 0.50, 0.85]

    @pytest.mark.parametrize("key", PROFILE_KEYS)
    def test_get_strategy_returns_the_matching_class(self, key):
        strategy = get_strategy(key)
        assert type(strategy) is STRATEGY_CLASSES[key]
        assert isinstance(strategy, RiskStrategy)
        assert strategy.profile is PROFILES[key]

    def test_get_strategy_accepts_display_names(self):
        assert isinstance(get_strategy(" Growth "), GrowthStrategy)

    def test_unknown_profile_raises_validation_error(self):
        with pytest.raises(ValidationError) as caught:
            get_strategy("aggressive")
        assert caught.value.errors == {"profile": "Choose Conservative, Balanced, or Growth."}

    def test_blank_profile_raises_validation_error(self):
        with pytest.raises(ValidationError) as caught:
            get_strategy("")
        assert caught.value.errors == {"profile": "Choose a risk profile."}

    def test_base_class_is_abstract(self):
        with pytest.raises(TypeError):
            RiskStrategy()


class TestScoring:
    @pytest.mark.parametrize("key", PROFILE_KEYS)
    def test_score_formula(self, key, metrics):
        alpha = PROFILES[key].return_appetite
        for stock in get_strategy(key).score(metrics):
            t = stock.metrics.ticker
            assert stock.return_rank == pytest.approx(RETURN_RANKS[t])
            assert stock.volatility_rank == pytest.approx(VOLATILITY_RANKS[t])
            expected = alpha * RETURN_RANKS[t] - (1 - alpha) * VOLATILITY_RANKS[t]
            assert stock.score == pytest.approx(expected, abs=1e-12)

    def test_hand_computed_scores(self, metrics):
        by_ticker = {s.metrics.ticker: s.score for s in get_strategy("conservative").score(metrics)}
        assert by_ticker["EEE"] == pytest.approx(0.25 * 2 / 7)
        assert by_ticker["FFF"] == pytest.approx(0.25 * 6 / 7 - 0.75)
        by_ticker = {s.metrics.ticker: s.score for s in get_strategy("growth").score(metrics)}
        assert by_ticker["AAA"] == pytest.approx(0.85 - 0.15 * 6 / 7)
        assert by_ticker["DDD"] == pytest.approx(-0.15 * 5 / 7)

    @pytest.mark.parametrize("key", PROFILE_KEYS)
    def test_sorted_best_first_with_documented_tie_breaks(self, key, metrics):
        scored = get_strategy(key).score(metrics)
        assert [s.metrics.ticker for s in scored] == SCORE_ORDER[key]
        assert [s.score_rank for s in scored] == list(range(1, 9))

    def test_exact_ties_fall_back_to_ticker(self):
        stocks = [make_metrics("ZZZ", "A", 0.1, 0.2), make_metrics("MMM", "B", 0.1, 0.2),
                  make_metrics("AAA", "C", 0.1, 0.2)]
        scored = get_strategy("balanced").score(stocks)
        assert [s.metrics.ticker for s in scored] == ["AAA", "MMM", "ZZZ"]

    def test_eligibility_requires_a_positive_return(self, metrics):
        stocks = metrics + [make_metrics("FLAT", "Industrials", 0.0, 0.3)]
        eligible = {s.metrics.ticker: s.eligible for s in get_strategy("growth").score(stocks)}
        assert eligible == {t: t not in ("DDD", "FLAT") for t in eligible}

    def test_empty_universe_scores_nothing(self):
        assert get_strategy("growth").score([]) == []


class TestSelection:
    @pytest.mark.parametrize("key", PROFILE_KEYS)
    def test_expected_picks(self, key, metrics):
        _, _, selected, _ = pipeline(key, metrics)
        assert [s.metrics.ticker for s in selected] == SELECTION[key]

    @pytest.mark.parametrize("key", PROFILE_KEYS)
    def test_four_stocks_one_per_sector(self, key, metrics):
        _, _, selected, _ = pipeline(key, metrics)
        sectors = [s.metrics.sector for s in selected]
        assert len(selected) == config.PORTFOLIO_SIZE
        assert len(set(sectors)) == len(sectors) >= config.MIN_SECTORS
        assert all(s.eligible for s in selected)

    def test_skips_a_higher_scoring_stock_from_a_taken_sector(self, metrics):
        _, scored, selected, _ = pipeline("balanced", metrics)
        tickers = [s.metrics.ticker for s in selected]
        assert "AAA" not in tickers and "BBB" in tickers
        aaa = next(s for s in scored if s.metrics.ticker == "AAA")
        hhh = next(s for s in scored if s.metrics.ticker == "HHH")
        assert aaa.score_rank < hhh.score_rank

    def test_falls_back_to_non_positive_returns_when_too_few_sectors(self):
        metrics = analyze_universe(FakeRepository(stocks=FALLBACK_STOCKS))
        strategy = get_strategy("balanced")
        scored = strategy.score(metrics)
        selected = strategy.select(scored)
        ineligible_by_score = [s.metrics.ticker for s in scored if not s.eligible]
        assert len(selected) == 4
        assert len({s.metrics.sector for s in selected}) == 4
        assert [s.eligible for s in selected] == [True, True, False, False]
        assert {s.metrics.ticker for s in selected[:2]} & {"TUP", "TUQ"}
        assert "HUP" in [s.metrics.ticker for s in selected]
        assert [s.metrics.ticker for s in selected[2:]] == ineligible_by_score[:2]
        explanation = " ".join(strategy.explain_selection(scored))
        assert "Too few sectors" in explanation
        for stock in selected[2:]:
            assert stock.metrics.ticker in explanation
            assert "not positive" in strategy.explain_holding(stock, 0.25, len(metrics))

    def test_allows_a_second_stock_per_sector_when_only_three_sectors_exist(self):
        metrics = analyze_universe(FakeRepository(stocks=THREE_SECTOR_STOCKS))
        strategy = get_strategy("growth")
        scored = strategy.score(metrics)
        selected = strategy.select(scored)
        sectors = [s.metrics.sector for s in selected]
        assert len(selected) == 4
        assert len(set(sectors)) == config.MIN_SECTORS == 3
        assert max(sectors.count(s) for s in sectors) == 2
        assert len(set(sectors[:3])) == 3
        best_remaining = next(s for s in scored if s not in selected[:3])
        assert selected[3] == best_remaining
        explanation = " ".join(strategy.explain_selection(scored))
        assert f"{selected[3].metrics.ticker} is a second stock" in explanation
        reason = strategy.explain_holding(selected[3], 0.2, 5, second_in_sector=True)
        assert "second" in reason and selected[3].metrics.sector in reason

    def test_all_negative_universe_still_builds_a_diversified_portfolio(self):
        falling = dict(FALLBACK_STOCKS)
        for ticker in ("TUP", "TUQ", "HUP"):
            name, sector, prices = falling[ticker]
            falling[ticker] = (name, sector, prices[::-1])
        metrics = analyze_universe(FakeRepository(stocks=falling))
        assert all(m.historical_return < 0 for m in metrics)
        strategy = get_strategy("conservative")
        scored = strategy.score(metrics)
        selected = strategy.select(scored)
        assert len(selected) == 4 and len({s.metrics.sector for s in selected}) == 4
        assert not any(s.eligible for s in selected)
        text = " ".join(strategy.explain_selection(scored))
        assert "none of them had a positive return" in text

    def test_raises_when_fewer_than_three_sectors_exist(self):
        metrics = analyze_universe(FakeRepository(stocks=TWO_SECTOR_STOCKS))
        strategy = get_strategy("conservative")
        with pytest.raises(StrategyError):
            strategy.select(strategy.score(metrics))

    def test_raises_when_fewer_than_four_stocks_exist(self):
        stocks = [make_metrics("A", "X", 0.1, 0.2), make_metrics("B", "Y", 0.1, 0.3),
                  make_metrics("C", "Z", 0.1, 0.4)]
        strategy = get_strategy("growth")
        with pytest.raises(StrategyError):
            strategy.select(strategy.score(stocks))


class TestWeights:
    @pytest.mark.parametrize("key", PROFILE_KEYS)
    def test_bounded_rounded_and_summing_to_one(self, key, metrics):
        _, _, selected, weights = pipeline(key, metrics)
        assert list(weights) == [s.metrics.ticker for s in selected]
        assert sum(round(w * 10_000) for w in weights.values()) == 10_000
        assert sum(weights.values()) == pytest.approx(1.0, abs=1e-12)
        for w in weights.values():
            assert config.MIN_WEIGHT <= w <= config.MAX_WEIGHT
            assert round(w, config.WEIGHT_DECIMALS) == w

    def test_raw_weight_formulas(self, metrics):
        scored = {s.metrics.ticker: s for s in get_strategy("growth").score(metrics)}
        picks = [scored[t] for t in ("AAA", "DDD", "EEE")]
        vol = {t: scored[t].metrics.volatility for t in ("AAA", "DDD", "EEE")}
        assert ConservativeStrategy().raw_weights(picks) == pytest.approx(
            {t: 1 / vol[t] for t in vol}
        )
        assert BalancedStrategy().raw_weights(picks) == pytest.approx(
            {"AAA": 0.51 / vol["AAA"], "DDD": 0.01 / vol["DDD"], "EEE": 0.06 / vol["EEE"]}
        )
        assert GrowthStrategy().raw_weights(picks) == pytest.approx(
            {"AAA": 0.51, "DDD": 0.01, "EEE": 0.06}
        )

    def test_conservative_weights_hand_checked(self, metrics, manual_vols):
        _, _, _, weights = pipeline("conservative", metrics)
        assert weights["EEE"] == 0.4
        inverse = {t: 1 / manual_vols[t] for t in ("HHH", "BBB", "CCC")}
        for ticker, value in inverse.items():
            assert weights[ticker] == pytest.approx(0.6 * value / sum(inverse.values()), abs=1e-4)
        assert weights == {"EEE": 0.4, "HHH": 0.3213, "BBB": 0.146, "CCC": 0.1327}

    def test_balanced_weights_hand_checked(self, metrics, manual_vols):
        _, _, _, weights = pipeline("balanced", metrics)
        assert weights["EEE"] == 0.4
        returns = {"BBB": 0.10, "CCC": 0.10, "HHH": 0.04}
        ratio = {t: (r + 0.01) / manual_vols[t] for t, r in returns.items()}
        for ticker, value in ratio.items():
            assert weights[ticker] == pytest.approx(0.6 * value / sum(ratio.values()), abs=1e-4)

    def test_growth_weights_hand_checked(self, metrics):
        # Raw 0.51, 0.21, 0.11, 0.11: AAA is capped at 40% and the other 60% split 21:11:11.
        _, _, _, weights = pipeline("growth", metrics)
        assert weights == {"AAA": 0.4, "FFF": 0.293, "CCC": 0.1535, "GGG": 0.1535}

    def test_conservative_favors_the_calmest_pick(self, metrics):
        _, _, selected, weights = pipeline("conservative", metrics)
        calmest = min(selected, key=lambda s: s.metrics.volatility).metrics.ticker
        assert max(weights, key=weights.get) == calmest

    def test_growth_favors_the_best_performer(self, metrics):
        _, _, selected, weights = pipeline("growth", metrics)
        best = max(selected, key=lambda s: s.metrics.historical_return).metrics.ticker
        assert max(weights, key=weights.get) == best

    def test_growth_and_conservative_portfolios_differ(self, metrics):
        _, _, _, growth = pipeline("growth", metrics)
        _, _, _, conservative = pipeline("conservative", metrics)
        assert set(growth) != set(conservative)

        def weighted(weights, field):
            by_ticker = {m.ticker: getattr(m, field) for m in metrics}
            return sum(w * by_ticker[t] for t, w in weights.items())

        assert weighted(conservative, "volatility") < weighted(growth, "volatility")
        assert weighted(conservative, "historical_return") < weighted(growth, "historical_return")

    @pytest.mark.parametrize("cls", [ConservativeStrategy, BalancedStrategy])
    def test_zero_volatility_cannot_be_risk_weighted(self, cls):
        strategy = cls()
        stocks = [make_metrics("A", "X", 0.1, 0.0), make_metrics("B", "Y", 0.1, 0.2)]
        with pytest.raises(StrategyError):
            strategy.raw_weights(strategy.score(stocks))


class TestDeterminism:
    @pytest.mark.parametrize("key", PROFILE_KEYS)
    def test_same_input_same_output(self, key, metrics):
        assert pipeline(key, metrics)[1:] == pipeline(key, metrics)[1:]

    @pytest.mark.parametrize("key", PROFILE_KEYS)
    def test_input_order_does_not_matter(self, key, metrics):
        shuffled = metrics[:]
        random.Random(7).shuffle(shuffled)
        _, scored_a, selected_a, weights_a = pipeline(key, metrics)
        _, scored_b, selected_b, weights_b = pipeline(key, shuffled)
        assert scored_a == scored_b
        assert selected_a == selected_b
        assert weights_a == weights_b


class TestExplanations:
    @pytest.mark.parametrize("key", PROFILE_KEYS)
    def test_holding_explanations(self, key, metrics):
        strategy, _, selected, weights = pipeline(key, metrics)
        for stock in selected:
            m = stock.metrics
            text = strategy.explain_holding(stock, weights[m.ticker], len(metrics))
            assert 2 <= len(sentences(text)) <= 3
            assert text.startswith(f"{m.ticker} ranks #{stock.score_rank} of 8")
            assert PROFILES[key].label in text
            assert m.sector in text
            assert f"{weights[m.ticker]:.1%}" in text
            assert f"{m.historical_return:+.1%}" in text
            assert f"{m.volatility:.1%}" in text
            assert volatility_level(stock.volatility_rank) in text

    def test_holding_explanation_mentions_the_cap_and_floor(self, metrics):
        strategy, _, selected, weights = pipeline("conservative", metrics)
        eee = selected[0]
        assert weights["EEE"] == config.MAX_WEIGHT
        assert "the most any one stock may hold" in strategy.explain_holding(eee, 0.4, 8)
        assert "the least any holding may receive" in strategy.explain_holding(eee, 0.1, 8)
        assert "most" not in strategy.explain_holding(eee, 0.25, 8).split("receives")[1]

    def test_holding_explanation_describes_the_weighting_rule(self, metrics):
        for key, phrase in [("conservative", "calmer"), ("balanced", "per unit of volatility"),
                            ("growth", "stronger performers")]:
            strategy, _, selected, weights = pipeline(key, metrics)
            stock = selected[1]
            assert phrase in strategy.explain_holding(stock, weights[stock.metrics.ticker], 8)

    @pytest.mark.parametrize("key", PROFILE_KEYS)
    def test_profile_explanation(self, key):
        strategy = get_strategy(key)
        text = strategy.explain_profile()
        alpha = strategy.profile.return_appetite
        assert 3 <= len(text) <= 4
        joined = " ".join(text)
        assert strategy.profile.label in joined
        assert f"{alpha:.2f}" in joined and f"{1 - alpha:.2f}" in joined
        assert strategy.profile.weighting_label.lower() in joined
        assert "at most one from each sector" in joined
        assert "10%" in joined and "40%" in joined

    def test_selection_explanation_names_the_top_skipped_stock(self, metrics):
        strategy, scored, _, _ = pipeline("balanced", metrics)
        text = " ".join(strategy.explain_selection(scored))
        assert "All 8 stocks" in text and "7 of them had a positive return" in text
        assert "no zero- or negative-return stock was needed" in text
        assert "AAA (#4)" in text and "BBB already represents Technology" in text
        assert "Utilities (EEE), Technology (BBB), Healthcare (CCC) and Consumer Defensive (HHH)" in text

    def test_selection_explanation_without_skips(self, metrics):
        strategy, scored, _, _ = pipeline("conservative", metrics)
        assert "No stock had to be skipped" in " ".join(strategy.explain_selection(scored))
