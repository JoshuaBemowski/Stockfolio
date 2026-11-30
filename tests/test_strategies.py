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
    target_relation,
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

# score = alpha * return_rank - (1 - alpha) * |volatility_rank - tau|, in sevenths:
#   Conservative (tau 0, alpha 0.30): EEE 0.6, BBB -0.2, HHH -0.4, CCC -0.9, GGG -1.6,
#     AAA -2.1, FFF -3.1, DDD -3.5
#   Balanced (tau 0.5, alpha 0.50): AAA 2.25, CCC = GGG 1.75, BBB = FFF 1.25,
#     EEE = HHH = DDD -0.75
#   Growth (tau 1, alpha 0.65): AAA 4.2, FFF 3.9, GGG 1.55, CCC 1.2, BBB 0.85, DDD -0.7,
#     EEE -1.15, HHH -1.45
# Ties go to the lower volatility.
SCORES_IN_SEVENTHS = {
    "conservative": {"EEE": 0.6, "BBB": -0.2, "HHH": -0.4, "CCC": -0.9, "GGG": -1.6,
                     "AAA": -2.1, "FFF": -3.1, "DDD": -3.5},
    "balanced": {"AAA": 2.25, "CCC": 1.75, "GGG": 1.75, "BBB": 1.25, "FFF": 1.25,
                 "EEE": -0.75, "HHH": -0.75, "DDD": -0.75},
    "growth": {"AAA": 4.2, "FFF": 3.9, "GGG": 1.55, "CCC": 1.2, "BBB": 0.85, "DDD": -0.7,
               "EEE": -1.15, "HHH": -1.45},
}
SCORE_ORDER = {key: list(scores) for key, scores in SCORES_IN_SEVENTHS.items()}
SELECTION = {
    "conservative": ["EEE", "BBB", "HHH", "CCC"],
    "balanced": ["AAA", "CCC", "GGG", "FFF"],
    "growth": ["AAA", "FFF", "GGG", "CCC"],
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


@pytest.mark.parametrize(
    "rank, target, relation",
    [
        (0.5, 0.5, "exactly at"),
        (0.42, 0.5, "close to"),
        (0.7, 0.5, "close to"),
        (0.1, 0.5, "calmer than"),
        (0.9, 0.5, "more volatile than"),
        (0.37, 0.0, "more volatile than"),
        (0.53, 1.0, "calmer than"),
    ],
)
def test_target_relation(rank, target, relation):
    assert target_relation(rank, target) == relation


class TestProfilesAndRegistry:
    def test_profiles_follow_config(self):
        assert list(PROFILES) == list(config.RISK_PROFILES) == PROFILE_KEYS
        for key, profile in PROFILES.items():
            params = config.RISK_PROFILES[key]
            assert profile.key == key
            assert profile.label == params["label"]
            assert profile.target_risk == params["target_risk"]
            assert profile.return_appetite == params["return_appetite"]
            assert profile.weighting == params["weighting"]
            assert type(profile.target_risk) is float and type(profile.return_appetite) is float
            assert profile.weighting_label and profile.summary
            assert 2 <= len(sentences(profile.description)) <= 3

    def test_targets_and_alphas(self):
        assert [PROFILES[k].target_risk for k in PROFILE_KEYS] == [0.0, 0.5, 1.0]
        assert [PROFILES[k].return_appetite for k in PROFILE_KEYS] == [0.30, 0.50, 0.65]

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
        tau = PROFILES[key].target_risk
        for stock in get_strategy(key).score(metrics):
            t = stock.metrics.ticker
            assert stock.return_rank == pytest.approx(RETURN_RANKS[t])
            assert stock.volatility_rank == pytest.approx(VOLATILITY_RANKS[t])
            expected = alpha * RETURN_RANKS[t] - (1 - alpha) * abs(VOLATILITY_RANKS[t] - tau)
            assert stock.score == pytest.approx(expected, abs=1e-12)

    @pytest.mark.parametrize("key", PROFILE_KEYS)
    def test_hand_computed_scores(self, key, metrics):
        by_ticker = {s.metrics.ticker: s.score for s in get_strategy(key).score(metrics)}
        expected = {t: sevenths / 7 for t, sevenths in SCORES_IN_SEVENTHS[key].items()}
        assert by_ticker == pytest.approx(expected, abs=1e-12)

    def test_conservative_reduces_to_a_plain_volatility_penalty(self, metrics):
        for stock in get_strategy("conservative").score(metrics):
            assert stock.score == pytest.approx(
                0.30 * stock.return_rank - 0.70 * stock.volatility_rank, abs=1e-12
            )

    @pytest.mark.parametrize(
        "key, ticker", [("conservative", "EEE"), ("growth", "FFF")]
    )
    def test_volatility_rank_on_target_has_no_penalty(self, key, ticker, metrics):
        # EEE is the calmest stock (rank 0 = Conservative tau); FFF the most volatile (rank 1).
        stock = next(s for s in get_strategy(key).score(metrics) if s.metrics.ticker == ticker)
        assert stock.volatility_rank == PROFILES[key].target_risk
        assert stock.score == pytest.approx(PROFILES[key].return_appetite * stock.return_rank)

    def test_balanced_middle_stock_has_no_penalty(self):
        stocks = [make_metrics("LOW", "A", 0.10, 0.10), make_metrics("MID", "B", 0.10, 0.20),
                  make_metrics("HIGH", "C", 0.10, 0.30)]
        scored = {s.metrics.ticker: s for s in get_strategy("balanced").score(stocks)}
        assert scored["MID"].volatility_rank == 0.5
        assert scored["MID"].score == 0.5 * 0.5
        assert scored["LOW"].score == scored["HIGH"].score == pytest.approx(0.5 * 0.5 - 0.5 * 0.5)
        assert [s.metrics.ticker for s in get_strategy("balanced").score(stocks)] == [
            "MID", "LOW", "HIGH"
        ]

    def test_targets_pull_profiles_toward_different_risk(self):
        # Same return everywhere, so only the distance to tau decides the order.
        stocks = [make_metrics(t, s, 0.10, v) for t, s, v in
                  [("CALM", "A", 0.10), ("MID", "B", 0.20), ("WILD", "C", 0.30)]]
        top = {k: get_strategy(k).score(stocks)[0].metrics.ticker for k in PROFILE_KEYS}
        assert top == {"conservative": "CALM", "balanced": "MID", "growth": "WILD"}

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
        assert "BBB" not in tickers and "AAA" in tickers
        bbb = next(s for s in scored if s.metrics.ticker == "BBB")
        fff = next(s for s in scored if s.metrics.ticker == "FFF")
        assert bbb.score_rank < fff.score_rank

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
        # Raw (r + 1%) / vol: AAA 0.40, CCC 0.27, GGG 0.14, FFF 0.09 -> AAA (44.9%) is capped.
        _, _, _, weights = pipeline("balanced", metrics)
        assert weights["AAA"] == 0.4
        returns = {"CCC": 0.10, "GGG": 0.10, "FFF": 0.20}
        ratio = {t: (r + 0.01) / manual_vols[t] for t, r in returns.items()}
        for ticker, value in ratio.items():
            assert weights[ticker] == pytest.approx(0.6 * value / sum(ratio.values()), abs=1e-4)
        assert weights == {"AAA": 0.4, "CCC": 0.3232, "GGG": 0.1703, "FFF": 0.1065}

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
            tau = PROFILES[key].target_risk
            assert f"volatility rank of {stock.volatility_rank:.2f}" in text
            relation = target_relation(stock.volatility_rank, tau)
            assert f"{relation} the {PROFILES[key].label} risk target of {tau:.2f}" in text

    def test_holding_explanation_relates_risk_to_the_target(self, metrics):
        strategy, _, selected, weights = pipeline("conservative", metrics)
        eee = selected[0]
        assert "volatility rank of 0.00, exactly at the Conservative risk target of 0.00" in (
            strategy.explain_holding(eee, weights["EEE"], 8)
        )
        strategy, scored, _, _ = pipeline("balanced", metrics)
        ccc = next(s for s in scored if s.metrics.ticker == "CCC")
        assert "volatility rank of 0.43, close to the Balanced risk target of 0.50" in (
            strategy.explain_holding(ccc, 0.3232, 8)
        )

    def test_holding_explanation_mentions_the_cap_and_floor(self, metrics):
        strategy, _, selected, weights = pipeline("conservative", metrics)
        eee = selected[0]
        assert weights["EEE"] == config.MAX_WEIGHT
        assert "the most any one stock may hold" in strategy.explain_holding(eee, 0.4, 8)
        assert "the least any holding may receive" in strategy.explain_holding(eee, 0.1, 8)
        unbounded = strategy.explain_holding(eee, 0.25, 8)
        assert "may hold" not in unbounded and "may receive" not in unbounded

    def test_holding_explanation_describes_the_weighting_rule(self, metrics):
        for key, phrase in [("conservative", "calmest picks get the most money"),
                            ("balanced", "per unit of volatility"),
                            ("growth", "strongest performers get the most money")]:
            strategy, _, selected, weights = pipeline(key, metrics)
            stock = selected[1]
            assert phrase in strategy.explain_holding(stock, weights[stock.metrics.ticker], 8)

    @pytest.mark.parametrize(
        "key, target_words, effect",
        [
            ("conservative", "the calmest stocks",
             "staying close to the risk target counts about 2.3 times as much as past return"),
            ("balanced", "middle-of-the-pack volatility",
             "past return and staying close to the risk target count equally"),
            ("growth", "the most dynamic, higher-volatility stocks",
             "past return counts about 1.9 times as much as staying close to the risk target"),
        ],
    )
    def test_profile_explanation(self, key, target_words, effect):
        strategy = get_strategy(key)
        text = strategy.explain_profile()
        alpha = strategy.profile.return_appetite
        tau = strategy.profile.target_risk
        assert 3 <= len(text) <= 4
        assert all(len(sentences(s)) == 1 for s in text)
        joined = " ".join(text)
        assert text[0].startswith(f"{strategy.profile.label} is for beginners")
        assert target_words in text[0] and f"a risk target of {tau:.2f}" in text[0]
        assert (
            f"{alpha:.2f} × return rank − {1 - alpha:.2f} × distance between the stock's "
            f"volatility rank and {tau:.2f}"
        ) in joined
        assert effect in joined
        assert strategy.profile.weighting_label.lower() in joined
        assert "at most one from each sector" in joined
        assert "10%" in joined and "40%" in joined
        assert "on this dataset, the three profiles come out ordered by risk" in joined

    def test_balanced_formula_reads_as_documented(self):
        assert (
            "score is 0.50 × return rank − 0.50 × distance between the stock's volatility rank "
            "and 0.50"
        ) in get_strategy("balanced").explain_profile()[1]

    def test_selection_explanation_names_the_top_skipped_stock(self, metrics):
        strategy, scored, _, _ = pipeline("balanced", metrics)
        text = " ".join(strategy.explain_selection(scored))
        assert "All 8 stocks" in text and "7 of them had a positive return" in text
        assert "no zero- or negative-return stock was needed" in text
        assert "BBB (#4)" in text and "AAA already represents Technology" in text
        assert (
            "Technology (AAA), Healthcare (CCC), Financial Services (GGG) and Energy (FFF)" in text
        )

    def test_selection_explanation_without_skips(self, metrics):
        strategy, scored, _, _ = pipeline("conservative", metrics)
        assert "No stock had to be skipped" in " ".join(strategy.explain_selection(scored))
