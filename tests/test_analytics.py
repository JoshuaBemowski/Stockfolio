"""Per-stock and portfolio metrics, checked against independent hand calculations."""

import math
import statistics

import pandas as pd
import pytest

from stockfolio import config
from stockfolio.analytics import (
    analyze_stock,
    analyze_universe,
    annualized_volatility,
    daily_returns,
    historical_return,
    max_drawdown,
    portfolio_volatility,
)
from stockfolio.models import DataError, StockInfo

TICKERS = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH"]
EXPECTED_RETURNS = {
    "AAA": 0.50, "BBB": 0.10, "CCC": 0.10, "DDD": -0.25,
    "EEE": 0.05, "FFF": 0.20, "GGG": 0.10, "HHH": 0.04,
}
# Lowest point after the running peak, worked out by hand from the fixture prices.
EXPECTED_DRAWDOWNS = {
    "AAA": 105 / 110 - 1,
    "BBB": 51 / 52 - 1,
    "CCC": 21 / 21.5 - 1,
    "DDD": 60 / 80 - 1,
    "EEE": 0.0,
    "FFF": 57 / 66 - 1,
    "GGG": 30 / 31 - 1,
    "HHH": 10.2 / 10.3 - 1,
}


def manual_daily_returns(prices: list[float]) -> list[float]:
    return [prices[i] / prices[i - 1] - 1 for i in range(1, len(prices))]


def manual_volatility(prices: list[float]) -> float:
    return statistics.stdev(manual_daily_returns(prices)) * math.sqrt(252)


@pytest.fixture
def prices(fake_repo) -> pd.DataFrame:
    return fake_repo.load_prices()


@pytest.mark.parametrize("ticker", TICKERS)
def test_historical_return_is_exact(prices, ticker):
    assert historical_return(prices[ticker]) == pytest.approx(EXPECTED_RETURNS[ticker], abs=1e-12)


def test_historical_return_uses_only_first_and_last_price():
    series = pd.Series([10.0, 1000.0, 1.0, 12.0])
    assert historical_return(series) == pytest.approx(0.2)


def test_historical_return_needs_two_prices():
    with pytest.raises(ValueError):
        historical_return(pd.Series([10.0]))


def test_daily_returns_of_series(prices):
    returns = daily_returns(prices["AAA"])
    expected = [0.1, 105 / 110 - 1, 120 / 105 - 1, 130 / 120 - 1, 150 / 130 - 1]
    assert list(returns) == pytest.approx(expected)
    assert returns.index[0] == prices.index[1]


def test_daily_returns_of_frame(prices):
    returns = daily_returns(prices)
    assert returns.shape == (len(prices) - 1, len(TICKERS))
    assert not returns.isna().any().any()
    for ticker in TICKERS:
        assert list(returns[ticker]) == pytest.approx(manual_daily_returns(prices[ticker].tolist()))


@pytest.mark.parametrize("ticker", TICKERS)
def test_volatility_matches_manual_sample_stdev(prices, ticker):
    expected = manual_volatility(prices[ticker].tolist())
    assert annualized_volatility(prices[ticker]) == pytest.approx(expected, rel=1e-12)


def test_volatility_hand_computed_for_eee():
    series = pd.Series([40.0, 40.4, 40.8, 41.0, 41.4, 42.0])
    r = [0.4 / 40, 0.4 / 40.4, 0.2 / 40.8, 0.4 / 41.0, 0.6 / 41.4]
    mean = sum(r) / len(r)
    sample_variance = sum((x - mean) ** 2 for x in r) / (len(r) - 1)
    assert annualized_volatility(series) == pytest.approx(math.sqrt(sample_variance) * math.sqrt(252))


def test_volatility_uses_configured_trading_days(prices):
    daily_std = statistics.stdev(manual_daily_returns(prices["FFF"].tolist()))
    expected = daily_std * math.sqrt(config.TRADING_DAYS_PER_YEAR)
    assert annualized_volatility(prices["FFF"]) == pytest.approx(expected)


def test_constant_growth_has_zero_volatility():
    series = pd.Series([100.0, 110.0, 121.0, 133.1])
    assert annualized_volatility(series) == pytest.approx(0.0, abs=1e-12)


def test_volatility_needs_three_prices():
    with pytest.raises(ValueError):
        annualized_volatility(pd.Series([1.0, 2.0]))


@pytest.mark.parametrize("ticker", TICKERS)
def test_max_drawdown_values(prices, ticker):
    assert max_drawdown(prices[ticker]) == pytest.approx(EXPECTED_DRAWDOWNS[ticker], abs=1e-12)
    assert max_drawdown(prices[ticker]) <= 0


def test_max_drawdown_takes_the_deepest_fall_from_any_peak():
    series = pd.Series([100.0, 120.0, 90.0, 130.0, 117.0, 140.0])
    assert max_drawdown(series) == pytest.approx(90 / 120 - 1)


def test_max_drawdown_of_rising_prices_is_zero():
    assert max_drawdown(pd.Series([1.0, 2.0, 3.0])) == 0.0


def test_analyze_stock_fields(fake_repo, prices):
    info = fake_repo.load_stocks()[0]
    metrics = analyze_stock(info, prices["AAA"])
    assert (metrics.ticker, metrics.name, metrics.sector, metrics.industry) == (
        "AAA", "Alpha Tech Inc.", "Technology", "Technology industry"
    )
    assert (metrics.start_date, metrics.end_date) == ("2025-01-02", "2025-01-09")
    assert (metrics.start_price, metrics.end_price) == (100.0, 150.0)
    assert metrics.historical_return == pytest.approx(0.5)
    assert metrics.volatility == pytest.approx(manual_volatility([100, 110, 105, 120, 130, 150]))
    assert metrics.max_drawdown == pytest.approx(105 / 110 - 1)
    assert metrics.trading_days == 6


def test_analyze_universe_keeps_source_order_and_native_types(fake_repo):
    metrics = analyze_universe(fake_repo)
    assert [m.ticker for m in metrics] == [s.ticker for s in fake_repo.load_stocks()] == TICKERS
    for m in metrics:
        assert m.historical_return == pytest.approx(EXPECTED_RETURNS[m.ticker], abs=1e-12)
        assert m.max_drawdown == pytest.approx(EXPECTED_DRAWDOWNS[m.ticker], abs=1e-12)
        for value in (m.start_price, m.end_price, m.historical_return, m.volatility, m.max_drawdown):
            assert type(value) is float
        assert type(m.trading_days) is int and m.trading_days == 6


def test_analyze_universe_requires_a_price_column_per_stock(fake_repo):
    class MissingColumn(type(fake_repo)):
        def load_stocks(self):
            extra = StockInfo("ZZZ", "Missing Co.", "Energy", "Oil", "test fixture")
            return super().load_stocks() + [extra]

    with pytest.raises(DataError, match="ZZZ"):
        analyze_universe(MissingColumn())


def test_single_stock_portfolio_volatility_equals_its_volatility(prices):
    for ticker in TICKERS:
        assert portfolio_volatility({ticker: 1.0}, prices) == pytest.approx(
            annualized_volatility(prices[ticker]), rel=1e-12
        )


def test_two_stock_portfolio_volatility_matches_manual_covariance(prices):
    a = manual_daily_returns(prices["AAA"].tolist())
    f = manual_daily_returns(prices["FFF"].tolist())
    wa, wf = 0.6, 0.4
    variance = (
        wa**2 * statistics.variance(a)
        + wf**2 * statistics.variance(f)
        + 2 * wa * wf * statistics.covariance(a, f)
    )
    expected = math.sqrt(variance) * math.sqrt(252)
    assert portfolio_volatility({"AAA": wa, "FFF": wf}, prices) == pytest.approx(expected, rel=1e-12)


def test_portfolio_volatility_ignores_unweighted_columns(prices):
    weights = {"BBB": 0.5, "HHH": 0.5}
    assert portfolio_volatility(weights, prices) == pytest.approx(
        portfolio_volatility(weights, prices[["BBB", "HHH"]])
    )


@pytest.mark.parametrize(
    "weights",
    [
        {"AAA": 0.25, "CCC": 0.25, "EEE": 0.25, "GGG": 0.25},
        {"EEE": 0.4, "HHH": 0.3213, "BBB": 0.146, "CCC": 0.1327},
        {"AAA": 0.4, "FFF": 0.293, "CCC": 0.1535, "GGG": 0.1535},
        {"DDD": 0.1, "FFF": 0.4, "AAA": 0.4, "BBB": 0.1},
    ],
)
def test_diversification_never_raises_volatility(prices, weights):
    weighted_average = sum(w * annualized_volatility(prices[t]) for t, w in weights.items())
    assert portfolio_volatility(weights, prices) <= weighted_average + 1e-12


def test_portfolio_volatility_rejects_unknown_ticker(prices):
    with pytest.raises(DataError):
        portfolio_volatility({"AAA": 0.5, "ZZZ": 0.5}, prices)


def test_portfolio_volatility_needs_weights(prices):
    with pytest.raises(ValueError):
        portfolio_volatility({}, prices)
