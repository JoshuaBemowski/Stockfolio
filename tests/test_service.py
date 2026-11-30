"""PortfolioService facade: end-to-end suggestions on the fake dataset (and the real snapshot)."""

import json
import math
import statistics

import pandas as pd
import pytest

from conftest import FAKE_STOCKS, FakeRepository
from stockfolio import config
from stockfolio.models import DatasetInfo, PortfolioSuggestion, StockInfo, StrategyError, ValidationError
from stockfolio.service import PortfolioService
from stockfolio.strategies import PROFILES

PROFILE_KEYS = ["conservative", "balanced", "growth"]
RETURNS = {"AAA": 0.50, "BBB": 0.10, "CCC": 0.10, "DDD": -0.25,
           "EEE": 0.05, "FFF": 0.20, "GGG": 0.10, "HHH": 0.04}


def to_cents(value: float) -> int:
    return round(value * 100)


def manual_daily_returns(prices: list[float]) -> list[float]:
    return [prices[i] / prices[i - 1] - 1 for i in range(1, len(prices))]


def assert_json_native(value) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            assert type(key) is str
            assert_json_native(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            assert_json_native(item)
    else:
        assert type(value) in (str, int, float, bool), f"{value!r} is {type(value)}"


class CountingRepository(FakeRepository):
    def __init__(self, stocks=None):
        super().__init__(stocks)
        self.stock_loads = 0

    def load_stocks(self):
        self.stock_loads += 1
        return super().load_stocks()


class LongRepository:
    """300 trading days of a steadily rising price, for sampling tests."""

    def load_prices(self) -> pd.DataFrame:
        dates = pd.bdate_range("2024-01-01", periods=300)
        return pd.DataFrame({"LNG": [100.0 + i for i in range(300)]}, index=dates)

    def load_stocks(self) -> list[StockInfo]:
        return [StockInfo("LNG", "Long Co.", "Industrials", "Machinery", "test fixture")]

    def dataset_info(self) -> DatasetInfo:
        return DatasetInfo("Test", "", "2024-01-01", "2025-02-23", 300, 1, 1, "")


@pytest.fixture(params=PROFILE_KEYS)
def suggestion(request, fake_service) -> PortfolioSuggestion:
    return fake_service.suggest("$10,000", request.param)


class TestSuggestionOnFakeData:
    def test_four_holdings_across_at_least_three_sectors(self, suggestion):
        assert len(suggestion.holdings) == config.PORTFOLIO_SIZE
        assert suggestion.sectors == tuple(h.sector for h in suggestion.holdings)
        assert len(set(suggestion.sectors)) >= config.MIN_SECTORS

    def test_weights_sum_to_one_within_bounds(self, suggestion):
        weights = [h.weight for h in suggestion.holdings]
        assert sum(round(w * 10_000) for w in weights) == 10_000
        assert sum(weights) == pytest.approx(1.0, abs=1e-12)
        assert all(config.MIN_WEIGHT <= w <= config.MAX_WEIGHT for w in weights)

    def test_dollars_sum_to_the_amount_exactly(self, suggestion):
        assert suggestion.amount == 10_000.0
        assert sum(to_cents(h.amount) for h in suggestion.holdings) == 1_000_000
        for h in suggestion.holdings:
            assert abs(h.amount - h.weight * 10_000) < 0.01

    def test_portfolio_return_and_final_value(self, suggestion):
        expected = sum(h.weight * RETURNS[h.ticker] for h in suggestion.holdings)
        assert suggestion.portfolio_return == pytest.approx(expected, abs=1e-12)
        assert suggestion.final_value == round(10_000 * (1 + suggestion.portfolio_return), 2)
        assert suggestion.gain == round(suggestion.final_value - 10_000, 2)

    def test_holding_fields(self, suggestion, fake_repo):
        names = {s.ticker: s.name for s in fake_repo.load_stocks()}
        for h in suggestion.holdings:
            assert h.name == names[h.ticker]
            assert h.historical_return == pytest.approx(RETURNS[h.ticker], abs=1e-12)
            assert h.estimated_value == round(h.amount * (1 + RETURNS[h.ticker]), 2)
            assert h.reason and h.sector in h.reason
            assert h.score_rank >= 1

    def test_equal_weight_comparison_uses_the_same_four_stocks(self, suggestion):
        comparison = suggestion.equal_weight
        tickers = tuple(h.ticker for h in suggestion.holdings)
        assert comparison.label == "Equal-weight (same 4 stocks)"
        assert comparison.tickers == tickers
        assert comparison.weights == {t: 0.25 for t in tickers}
        assert comparison.portfolio_return == pytest.approx(statistics.mean(RETURNS[t] for t in tickers))
        assert comparison.final_value == round(10_000 * (1 + comparison.portfolio_return), 2)
        assert comparison.gain == round(comparison.final_value - 10_000, 2)

    def test_universe_equal_weight_uses_all_eight_stocks(self, suggestion):
        comparison = suggestion.universe_equal_weight
        assert comparison.label == "Equal-weight (all 8 stocks)"
        assert comparison.tickers == tuple(FAKE_STOCKS)
        assert comparison.portfolio_return == pytest.approx(statistics.mean(RETURNS.values()))
        assert comparison.portfolio_return == pytest.approx(0.105)
        assert comparison.final_value == 11_050.0

    def test_decline_scenario(self, suggestion):
        scenario = suggestion.scenario
        assert scenario.decline_pct == 0.10
        assert scenario.starting_value == 10_000.0
        assert scenario.estimated_loss == 1_000.0
        assert scenario.remaining_value == 9_000.0
        assert [(l.ticker, l.amount) for l in scenario.lines] == [
            (h.ticker, h.amount) for h in suggestion.holdings
        ]
        assert sum(to_cents(l.loss) for l in scenario.lines) == 100_000

    def test_volatilities(self, suggestion, fake_repo):
        weights = {h.ticker: h.weight for h in suggestion.holdings}
        assert suggestion.weighted_avg_volatility == pytest.approx(
            sum(h.weight * h.volatility for h in suggestion.holdings)
        )
        prices = fake_repo.load_prices()
        returns = {t: manual_daily_returns(prices[t].tolist()) for t in weights}
        variance = sum(
            weights[a] * weights[b] * statistics.covariance(returns[a], returns[b])
            for a in weights for b in weights
        )
        assert suggestion.portfolio_volatility == pytest.approx(math.sqrt(variance) * math.sqrt(252))
        assert suggestion.portfolio_volatility <= suggestion.weighted_avg_volatility

    def test_explanations_and_metadata(self, suggestion, fake_repo):
        assert suggestion.profile is PROFILES[suggestion.profile.key]
        assert 3 <= len(suggestion.profile_explanation) <= 4
        assert len(suggestion.selection_explanation) >= 3
        assert all(isinstance(s, str) and s for s in suggestion.selection_explanation)
        assert suggestion.dataset == fake_repo.dataset_info()
        assert "Not financial advice" in suggestion.disclaimer

    def test_to_dict_is_json_serializable(self, suggestion):
        data = suggestion.to_dict()
        assert_json_native(data)
        decoded = json.loads(json.dumps(data))
        assert decoded["amount"] == 10_000.0
        assert len(decoded["holdings"]) == 4
        assert decoded["profile"]["key"] == suggestion.profile.key
        assert decoded["scenario"]["estimated_loss"] == 1_000.0


def test_growth_suggestion_hand_checked(fake_service):
    result = fake_service.suggest("10000", "growth")
    assert [(h.ticker, h.weight, h.amount, h.estimated_value) for h in result.holdings] == [
        ("AAA", 0.4, 4000.0, 6000.0),
        ("FFF", 0.293, 2930.0, 3516.0),
        ("GGG", 0.1535, 1535.0, 1688.5),
        ("CCC", 0.1535, 1535.0, 1688.5),
    ]
    assert result.portfolio_return == pytest.approx(0.4 * 0.5 + 0.293 * 0.2 + 2 * 0.1535 * 0.1)
    assert (result.final_value, result.gain) == (12_893.0, 2_893.0)
    assert result.equal_weight.portfolio_return == pytest.approx((0.5 + 0.2 + 0.1 + 0.1) / 4)
    assert result.equal_weight.final_value == 12_250.0


def test_conservative_is_calmer_and_growth_earns_more(fake_service):
    conservative = fake_service.suggest(10_000, "conservative")
    growth = fake_service.suggest(10_000, "growth")
    assert conservative.portfolio_volatility < growth.portfolio_volatility
    assert conservative.portfolio_return < growth.portfolio_return


@pytest.mark.parametrize(
    "amount", ["1", "$100.01", "33.33", "$10,000.50", 1234.56, "1,000,000", "100000000"]
)
@pytest.mark.parametrize("profile", PROFILE_KEYS)
def test_dollars_always_sum_exactly(fake_service, amount, profile):
    result = fake_service.suggest(amount, profile)
    total = to_cents(result.amount)
    assert sum(to_cents(h.amount) for h in result.holdings) == total
    assert to_cents(result.scenario.starting_value) == total
    assert to_cents(result.scenario.estimated_loss) == round(total * 0.10)
    assert to_cents(result.scenario.remaining_value) == total - to_cents(result.scenario.estimated_loss)


@pytest.mark.parametrize(
    "amount, profile, errors",
    [
        ("", "growth", {"amount": "Enter an investment amount."}),
        ("-5", "growth", {"amount": "The amount must be greater than $0."}),
        ("abc", "growth", {"amount": "Enter the amount as a number, for example 10000."}),
        ("10000", "aggressive", {"profile": "Choose Conservative, Balanced, or Growth."}),
        ("10000", None, {"profile": "Choose a risk profile."}),
        (None, "", {"amount": "Enter an investment amount.", "profile": "Choose a risk profile."}),
    ],
)
def test_invalid_input_raises_validation_error(fake_service, amount, profile, errors):
    with pytest.raises(ValidationError) as caught:
        fake_service.suggest(amount, profile)
    assert caught.value.errors == errors


def test_profile_and_amount_forms_are_normalized(fake_service):
    a = fake_service.suggest(" $10,000.00 ", "  GROWTH ")
    b = fake_service.suggest(10000, "growth")
    assert a == b


def test_suggest_is_deterministic(fake_service):
    assert fake_service.suggest("2500", "balanced") == fake_service.suggest("2500", "balanced")


def test_stock_analysis_is_cached_and_ordered():
    repo = CountingRepository()
    service = PortfolioService(repo)
    first = service.stock_analysis()
    first.clear()
    for key in PROFILE_KEYS:
        service.suggest("1000", key)
    service.price_history()
    assert [m.ticker for m in service.stock_analysis()] == list(FAKE_STOCKS)
    assert repo.stock_loads == 1


def test_profiles_and_dataset_info(fake_service, fake_repo):
    assert [p.key for p in fake_service.profiles()] == PROFILE_KEYS
    assert fake_service.dataset_info() == fake_repo.dataset_info()


class TestPriceHistory:
    def test_short_series_returns_every_point(self, fake_service, fake_repo):
        history = fake_service.price_history()
        prices = fake_repo.load_prices()
        assert list(history) == list(FAKE_STOCKS)
        for ticker, values in history.items():
            assert values == prices[ticker].tolist()
            assert all(type(v) is float for v in values)

    def test_samples_evenly_including_first_and_last(self, fake_service):
        assert fake_service.price_history(points=3)["AAA"] == [100.0, 105.0, 150.0]
        assert fake_service.price_history(points=4)["AAA"] == [100.0, 110.0, 120.0, 150.0]

    def test_long_series_is_downsampled(self):
        values = PortfolioService(LongRepository()).price_history(points=52)["LNG"]
        assert len(values) == 52
        assert values[0] == 100.0 and values[-1] == 399.0
        steps = [b - a for a, b in zip(values, values[1:])]
        assert all(5 <= step <= 6 for step in steps)

    def test_needs_at_least_two_points(self, fake_service):
        with pytest.raises(ValueError):
            fake_service.price_history(points=1)


def test_fallback_and_second_in_sector_flow_through_the_service():
    from test_strategies import FALLBACK_STOCKS, THREE_SECTOR_STOCKS

    fallback = PortfolioService(FakeRepository(stocks=FALLBACK_STOCKS)).suggest("5000", "growth")
    assert len(fallback.holdings) == 4 and len(set(fallback.sectors)) == 4
    assert sum(1 for h in fallback.holdings if h.historical_return <= 0) == 2
    assert any("Too few sectors" in s for s in fallback.selection_explanation)

    doubled = PortfolioService(FakeRepository(stocks=THREE_SECTOR_STOCKS)).suggest("5000", "growth")
    assert len(doubled.holdings) == 4
    assert len(doubled.sectors) == 3
    assert "second" in doubled.holdings[3].reason
    json.dumps(doubled.to_dict())


def test_impossible_portfolio_raises_strategy_error():
    from test_strategies import TWO_SECTOR_STOCKS

    with pytest.raises(StrategyError):
        PortfolioService(FakeRepository(stocks=TWO_SECTOR_STOCKS)).suggest("5000", "balanced")


def test_default_source_is_the_committed_snapshot(real_repo):
    assert PortfolioService().dataset_info() == real_repo.dataset_info()


@pytest.mark.parametrize("profile", PROFILE_KEYS)
def test_real_snapshot_suggestions_are_valid(real_service, profile):
    result = real_service.suggest("10000", profile)
    stocks = real_service.stock_analysis()
    assert len(stocks) == len(config.UNIVERSE)
    assert len(result.holdings) == 4
    assert len(set(result.sectors)) == len(result.sectors) >= config.MIN_SECTORS
    assert sum(to_cents(h.amount) for h in result.holdings) == 1_000_000
    assert sum(round(h.weight * 10_000) for h in result.holdings) == 10_000
    assert result.portfolio_volatility <= result.weighted_avg_volatility + 1e-12
    assert result.universe_equal_weight.label == f"Equal-weight (all {len(config.UNIVERSE)} stocks)"
    assert result.scenario.estimated_loss == 1_000.0
    json.dumps(result.to_dict())


# Regression tests on the committed snapshot: the calibrated risk targets must keep the three
# profiles distinct and ordered by risk on this dataset.
REAL_PICKS = {
    "conservative": {"KO", "DUK", "JNJ", "CVX"},
    "balanced": {"XOM", "AAPL", "WMT", "JNJ"},
    "growth": {"XOM", "LLY", "KO", "AAPL"},
}


@pytest.fixture
def real_suggestions(real_service) -> dict[str, PortfolioSuggestion]:
    return {key: real_service.suggest("10000", key) for key in PROFILE_KEYS}


def test_real_snapshot_picks(real_suggestions):
    picks = {key: {h.ticker for h in s.holdings} for key, s in real_suggestions.items()}
    assert picks == REAL_PICKS


def test_real_snapshot_portfolios_are_pairwise_different(real_suggestions):
    picks = [frozenset(h.ticker for h in real_suggestions[key].holdings) for key in PROFILE_KEYS]
    assert len(set(picks)) == 3


def test_real_snapshot_portfolios_span_four_sectors(real_suggestions):
    for suggestion in real_suggestions.values():
        assert len(suggestion.sectors) == len({h.sector for h in suggestion.holdings}) == 4


def test_real_snapshot_risk_rises_from_conservative_to_growth(real_suggestions):
    c, b, g = (real_suggestions[key] for key in PROFILE_KEYS)
    assert c.portfolio_volatility < b.portfolio_volatility < g.portfolio_volatility
    assert c.weighted_avg_volatility < b.weighted_avg_volatility < g.weighted_avg_volatility
    assert g.portfolio_return > c.portfolio_return


def test_real_snapshot_headline_numbers(real_suggestions):
    expected = {
        "conservative": (0.1349, 0.2019, 0.3044),
        "balanced": (0.1433, 0.2479, 0.3377),
        "growth": (0.1493, 0.2644, 0.3522),
    }
    for key, (port_vol, avg_vol, ret) in expected.items():
        s = real_suggestions[key]
        assert s.portfolio_volatility == pytest.approx(port_vol, abs=5e-5)
        assert s.weighted_avg_volatility == pytest.approx(avg_vol, abs=5e-5)
        assert s.portfolio_return == pytest.approx(ret, abs=5e-5)
