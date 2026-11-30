"""Tests for the data layer: StockRepository, the offline ETL, and the committed snapshot."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scripts import fetch_data
from scripts.fetch_data import (
    FALLBACK_SECTOR_SOURCE,
    RAW_COLUMNS,
    YFINANCE_SECTOR_SOURCE,
    build_metadata,
    clean_prices,
    describe_cleaning,
    fetch_company_info,
    to_long,
)
from stockfolio import config
from stockfolio.data_loader import StockRepository
from stockfolio.models import DataError, DatasetInfo, StockInfo

PRICES_CSV = """\
Date,AAA,BBB,CCC
2025-01-02,10.0,20.0,30.0
2025-01-03,11.0,19.0,30.5
2025-01-06,12.0,21.0,31.0
2025-01-07,12.5,22.0,30.0
"""

STOCKS_CSV = """\
ticker,company_name,sector,industry,sector_source
CCC,Gamma Power Co.,Utilities,Utilities - Regulated Electric,test fixture
AAA,"Alpha Software, Inc.",Technology,Software - Application,test fixture
BBB,Beta Oil Corp.,Energy,Oil & Gas Integrated,test fixture
"""

METADATA = {
    "source": "Test source",
    "source_url": "https://example.test/data",
    "start_date": "2025-01-02",
    "end_date": "2025-01-07",
    "trading_days": 4,
    "fetched_at_utc": "2025-01-08T12:00:00Z",
}

DESIGN_METADATA_KEYS = {
    "source", "source_url", "library", "library_version", "price_field", "requested_start",
    "requested_end_exclusive", "start_date", "end_date", "trading_days", "tickers", "sectors",
    "fetched_at_utc", "cleaning_steps", "cleaning_log",
}


def make_repo(
    directory: Path,
    prices: str | None = PRICES_CSV,
    stocks: str | None = STOCKS_CSV,
    metadata: dict | str | None = None,
    min_trading_days: int = 3,
) -> StockRepository:
    """Write the given files (None = omit) into `directory` and return a repository over it."""
    if prices is not None:
        (directory / config.PRICES_FILE).write_text(prices)
    if stocks is not None:
        (directory / config.STOCKS_FILE).write_text(stocks)
    if metadata is not None:
        text = metadata if isinstance(metadata, str) else json.dumps(metadata)
        (directory / config.METADATA_FILE).write_text(text)
    return StockRepository(directory, min_trading_days=min_trading_days)


# --- StockRepository: happy path -------------------------------------------------------


def test_load_prices_returns_ascending_float_frame(tmp_path):
    prices = make_repo(tmp_path).load_prices()

    assert isinstance(prices.index, pd.DatetimeIndex)
    assert prices.index.name == "Date"
    assert prices.index.is_monotonic_increasing
    assert list(prices.columns) == ["AAA", "BBB", "CCC"]
    assert all(dtype == np.float64 for dtype in prices.dtypes)
    assert prices.loc["2025-01-03", "BBB"] == pytest.approx(19.0)
    assert prices.shape == (4, 3)


def test_load_stocks_follow_price_column_order(tmp_path):
    stocks = make_repo(tmp_path).load_stocks()

    assert [s.ticker for s in stocks] == ["AAA", "BBB", "CCC"]
    assert stocks[0] == StockInfo(
        ticker="AAA", name="Alpha Software, Inc.", sector="Technology",
        industry="Software - Application", sector_source="test fixture",
    )


def test_dataset_info_combines_metadata_with_computed_counts(tmp_path):
    info = make_repo(tmp_path, metadata=METADATA).dataset_info()

    assert info == DatasetInfo(
        source="Test source", source_url="https://example.test/data",
        start_date="2025-01-02", end_date="2025-01-07", trading_days=4,
        ticker_count=3, sector_count=3, fetched_at="2025-01-08T12:00:00Z",
    )


def test_dataset_info_falls_back_when_metadata_missing(tmp_path):
    info = make_repo(tmp_path, metadata=None).dataset_info()

    assert info.source == config.DATA_SOURCE_NAME
    assert info.source_url == config.DATA_SOURCE_URL
    assert (info.start_date, info.end_date) == ("2025-01-02", "2025-01-07")
    assert info.trading_days == 4
    assert info.fetched_at == "unknown"


def test_repository_reads_lazily_and_caches(tmp_path):
    StockRepository(tmp_path / "does-not-exist")

    repo = make_repo(tmp_path, metadata=METADATA)
    first = repo.load_prices()
    repo.load_stocks()
    repo.dataset_info()
    for name in (config.PRICES_FILE, config.STOCKS_FILE, config.METADATA_FILE):
        (tmp_path / name).unlink()

    first.iloc[0, 0] = -1.0
    assert repo.load_prices().iloc[0, 0] == pytest.approx(10.0)
    assert len(repo.load_stocks()) == 3
    assert repo.dataset_info().trading_days == 4


def test_whitespace_around_values_is_ignored(tmp_path):
    prices = PRICES_CSV.replace("2025-01-03,11.0", "2025-01-03, 11.0 ")
    repo = make_repo(tmp_path, prices=prices)

    assert repo.load_prices().loc["2025-01-03", "AAA"] == pytest.approx(11.0)


def test_default_minimum_comes_from_config():
    assert StockRepository().min_trading_days == config.MIN_TRADING_DAYS


# --- StockRepository: one DataError per failure mode ----------------------------------


def test_missing_prices_file(tmp_path):
    with pytest.raises(DataError, match=r"Data file not found: .*prices\.csv"):
        make_repo(tmp_path, prices=None).load_prices()


def test_missing_stocks_file(tmp_path):
    with pytest.raises(DataError, match=r"Data file not found: .*stocks\.csv"):
        make_repo(tmp_path, stocks=None).load_stocks()


def test_missing_date_column(tmp_path):
    prices = PRICES_CSV.replace("Date,", "Day,")
    with pytest.raises(DataError, match="no 'Date' column"):
        make_repo(tmp_path, prices=prices).load_prices()


@pytest.mark.parametrize("bad_date", ["2025-13-03", "03/01/2025", "yesterday", ""])
def test_unparseable_date(tmp_path, bad_date):
    prices = PRICES_CSV.replace("2025-01-03", bad_date)
    with pytest.raises(DataError, match="line 3: date .* is not a valid YYYY-MM-DD date"):
        make_repo(tmp_path, prices=prices).load_prices()


def test_duplicate_date(tmp_path):
    prices = PRICES_CSV.replace("2025-01-06", "2025-01-03")
    with pytest.raises(DataError, match="line 4: date 2025-01-03 appears more than once"):
        make_repo(tmp_path, prices=prices).load_prices()


def test_unsorted_dates(tmp_path):
    prices = PRICES_CSV.replace("2025-01-03", "2025-01-09")
    with pytest.raises(DataError, match="date 2025-01-06 comes after 2025-01-09; .*ascending"):
        make_repo(tmp_path, prices=prices).load_prices()


def test_blank_price(tmp_path):
    prices = PRICES_CSV.replace("2025-01-03,11.0,19.0", "2025-01-03,11.0,")
    with pytest.raises(DataError, match="line 3: BBB on 2025-01-03 has a blank price"):
        make_repo(tmp_path, prices=prices).load_prices()


@pytest.mark.parametrize("bad_value", ["abc", "NaN", "inf", "1,5"])
def test_non_numeric_price(tmp_path, bad_value):
    prices = PRICES_CSV.replace("2025-01-06,12.0", f'2025-01-06,"{bad_value}"')
    with pytest.raises(DataError, match="AAA on 2025-01-06 has a non-numeric price"):
        make_repo(tmp_path, prices=prices).load_prices()


@pytest.mark.parametrize("bad_value", ["0", "0.0", "-5.25"])
def test_price_not_positive(tmp_path, bad_value):
    prices = PRICES_CSV.replace("2025-01-07,12.5,22.0,30.0", f"2025-01-07,12.5,22.0,{bad_value}")
    with pytest.raises(DataError, match="CCC on 2025-01-07 has price .*must be greater than 0"):
        make_repo(tmp_path, prices=prices).load_prices()


def test_too_few_trading_days(tmp_path):
    with pytest.raises(DataError, match="has 4 trading days; at least 5 are required"):
        make_repo(tmp_path, min_trading_days=5).load_prices()


def test_missing_stocks_columns(tmp_path):
    stocks = "\n".join(line.rsplit(",", 1)[0] for line in STOCKS_CSV.splitlines())
    with pytest.raises(DataError, match="stocks.csv is missing the columns: sector_source"):
        make_repo(tmp_path, stocks=stocks).load_stocks()


def test_blank_company_name(tmp_path):
    stocks = STOCKS_CSV.replace("Beta Oil Corp.", " ")
    with pytest.raises(DataError, match=r"line 4 \(BBB\) has a blank company_name"):
        make_repo(tmp_path, stocks=stocks).load_stocks()


def test_blank_sector(tmp_path):
    stocks = STOCKS_CSV.replace(",Utilities,", ",,")
    with pytest.raises(DataError, match=r"line 2 \(CCC\) has a blank sector"):
        make_repo(tmp_path, stocks=stocks).load_stocks()


def test_ticker_mismatch_between_files(tmp_path):
    stocks = STOCKS_CSV.replace("CCC,", "DDD,")
    with pytest.raises(DataError, match="Ticker mismatch") as excinfo:
        make_repo(tmp_path, stocks=stocks).load_stocks()
    assert "in prices.csv but not stocks.csv: CCC" in str(excinfo.value)
    assert "in stocks.csv but not prices.csv: DDD" in str(excinfo.value)


def test_ticker_missing_from_stocks_file(tmp_path):
    stocks = "\n".join(STOCKS_CSV.splitlines()[:-1])
    with pytest.raises(DataError, match="in prices.csv but not stocks.csv: BBB"):
        make_repo(tmp_path, stocks=stocks).load_stocks()


def test_duplicate_ticker_in_stocks_file(tmp_path):
    stocks = STOCKS_CSV + "AAA,Alpha Again,Technology,Software,test fixture\n"
    with pytest.raises(DataError, match="lists these tickers more than once: AAA"):
        make_repo(tmp_path, stocks=stocks).load_stocks()


def test_invalid_metadata_json(tmp_path):
    with pytest.raises(DataError, match="metadata.json is not valid JSON"):
        make_repo(tmp_path, metadata="{not json").dataset_info()


def test_metadata_disagreeing_with_prices(tmp_path):
    stale = {**METADATA, "end_date": "2025-01-31"}
    with pytest.raises(DataError, match="end_date is '2025-01-31'.*gives '2025-01-07'"):
        make_repo(tmp_path, metadata=stale).dataset_info()


# --- ETL: clean_prices on a synthetic raw download (no network) -----------------------

D = pd.Timestamp
NAN = np.nan
SYNTHETIC_ADJ_CLOSE = [
    # date, AAA, BBB, CCC
    ("2025-01-02", 100.0, 50.0, NAN),  # CCC has no earlier price: date dropped as incomplete
    ("2025-01-03", 101.0, 51.0, 20.0),
    ("2025-01-06", NAN, NAN, NAN),  # holiday: every ticker missing
    ("2025-01-07", 102.0, NAN, 21.0),  # BBB single-day gap: filled with 51.0
    ("2025-01-08", 103.0, 52.0, 22.0),
    ("2025-01-09", 135.0, 53.0, 22.5),  # AAA +31.07%: flagged, kept
    ("2025-01-10", 136.0, 53.5, NAN),  # CCC two-day gap: not filled, both dates dropped
    ("2025-01-13", 137.0, 54.0, NAN),
    ("2025-01-14", 138.123456, 35.0, 23.0),  # BBB -35% vs 54.0: flagged; AAA rounds to 4 dp
]
SYNTHETIC_DUPLICATE = ("2025-01-03", 999.0, 999.0, 999.0)


def synthetic_raw() -> pd.DataFrame:
    """Raw long frame shaped like the yfinance download, with known defects."""
    rows = []
    for date, *closes in [*SYNTHETIC_ADJ_CLOSE[:2], SYNTHETIC_DUPLICATE, *SYNTHETIC_ADJ_CLOSE[2:]]:
        for ticker, adj in zip(("AAA", "BBB", "CCC"), closes, strict=True):
            rows.append({"Date": D(date), "Ticker": ticker, "Open": adj, "High": adj, "Low": adj,
                         "Close": adj * 1.5, "Adj Close": adj, "Volume": 1000})
    raw = pd.DataFrame(rows, columns=RAW_COLUMNS)
    return pd.concat([raw.iloc[-3:], raw.iloc[:-3]], ignore_index=True)


def clean_synthetic(**kwargs):
    kwargs.setdefault("tickers", ("AAA", "BBB", "CCC"))
    kwargs.setdefault("min_trading_days", 5)
    return clean_prices(synthetic_raw(), **kwargs)


def test_clean_prices_counts_every_step():
    _, log, _ = clean_synthetic()

    assert log == {
        "raw_rows": 30,
        "raw_dates": 9,
        "tickers_expected": 3,
        "tickers_found": 3,
        "duplicate_dates_dropped": 1,
        "all_missing_dates_dropped": 1,
        "single_day_gaps_filled": 1,
        "incomplete_dates_dropped": 3,
        "non_positive_prices": 0,
        "large_moves_flagged": 2,
        "trading_days": 5,
    }


def test_clean_prices_output_frame():
    prices, _, _ = clean_synthetic()

    expected = pd.DataFrame(
        {"AAA": [101.0, 102.0, 103.0, 135.0, 138.1235],
         "BBB": [51.0, 51.0, 52.0, 53.0, 35.0],
         "CCC": [20.0, 21.0, 22.0, 22.5, 23.0]},
        index=pd.DatetimeIndex(
            ["2025-01-03", "2025-01-07", "2025-01-08", "2025-01-09", "2025-01-14"], name="Date"),
    )
    pd.testing.assert_frame_equal(prices, expected, check_index_type=False, check_exact=True)


def test_clean_prices_flags_large_moves_without_removing_them():
    prices, _, flags = clean_synthetic()

    assert flags == [
        {"date": "2025-01-09", "ticker": "AAA", "previous_close": 103.0, "close": 135.0,
         "daily_return": round(135 / 103 - 1, 6)},
        {"date": "2025-01-14", "ticker": "BBB", "previous_close": 53.0, "close": 35.0,
         "daily_return": round(35 / 53 - 1, 6)},
    ]
    assert prices.loc["2025-01-09", "AAA"] == 135.0


def test_clean_prices_follows_requested_ticker_order():
    prices, _, _ = clean_synthetic(tickers=("CCC", "AAA", "BBB"))
    assert list(prices.columns) == ["CCC", "AAA", "BBB"]


def test_clean_prices_requires_every_ticker():
    with pytest.raises(DataError, match="No Adj Close values in the raw data for: ZZZ"):
        clean_synthetic(tickers=("AAA", "BBB", "CCC", "ZZZ"))


def test_clean_prices_rejects_non_positive_prices():
    raw = synthetic_raw()
    raw.loc[(raw["Ticker"] == "AAA") & (raw["Date"] == D("2025-01-08")), "Adj Close"] = 0.0
    with pytest.raises(DataError, match="1 adjusted closes are zero or negative"):
        clean_prices(raw, tickers=("AAA", "BBB", "CCC"), min_trading_days=5)


def test_clean_prices_enforces_minimum_trading_days():
    with pytest.raises(DataError, match="Only 5 trading days remain .* at least 6"):
        clean_synthetic(min_trading_days=6)


def test_clean_prices_does_not_modify_its_input():
    raw = synthetic_raw()
    before = raw.copy()
    clean_prices(raw, tickers=("AAA", "BBB", "CCC"), min_trading_days=5)
    pd.testing.assert_frame_equal(raw, before)


def test_describe_cleaning_reports_counts_and_flags():
    _, log, flags = clean_synthetic()
    steps = describe_cleaning(log, flags, min_trading_days=5)

    assert len(steps) == 10
    assert "dropped 1 duplicate dates" in steps[2]
    assert "Forward-filled 1 isolated single-day gaps" in steps[4]
    assert "Dropped 3 dates still missing a price" in steps[5]
    assert "AAA on 2025-01-09 (+31.07%" in steps[7]
    assert "BBB on 2025-01-14 (-33.96%" in steps[7]


def test_build_metadata_has_exactly_the_design_keys():
    prices, log, flags = clean_synthetic()
    stocks = pd.DataFrame({"ticker": ["AAA", "BBB", "CCC"],
                           "sector": ["Technology", "Energy", "Technology"]})
    metadata = build_metadata(prices, stocks, log, flags, library_version="9.9",
                              fetched_at=datetime(2025, 1, 15, 8, 30, tzinfo=UTC))

    assert set(metadata) == DESIGN_METADATA_KEYS
    assert metadata["price_field"] == "Adj Close"
    assert metadata["start_date"] == "2025-01-03"
    assert metadata["end_date"] == "2025-01-14"
    assert metadata["trading_days"] == 5
    assert metadata["tickers"] == ["AAA", "BBB", "CCC"]
    assert metadata["sectors"] == ["Energy", "Technology"]
    assert metadata["fetched_at_utc"] == "2025-01-15T08:30:00Z"
    assert metadata["cleaning_log"] == log
    json.dumps(metadata)


def test_to_long_converts_yfinance_column_layout():
    columns = pd.MultiIndex.from_product(
        [["Adj Close", "Close", "High", "Low", "Open", "Volume"], ["AAA", "BBB"]],
        names=["Price", "Ticker"],
    )
    frame = pd.DataFrame(
        [np.arange(12, dtype=float), np.full(12, np.nan)],
        columns=columns,
        index=pd.DatetimeIndex(["2025-01-02", "2025-01-03"], name="Date"),
    )
    long = to_long(frame)

    assert list(long.columns) == RAW_COLUMNS
    assert len(long) == 4
    first = long.iloc[0]
    assert first["Ticker"] == "AAA"
    assert (first["Adj Close"], first["Close"], first["Volume"]) == (0, 2, 10)


def test_fetch_company_info_uses_yahoo_profile_and_fallback():
    profiles = {
        "KO": {"longName": "The Coca-Cola Company", "sector": "Consumer Defensive",
               "industry": "Beverages - Non-Alcoholic"},
        "NEE": {"longName": None, "shortName": "NextEra Energy", "sector": "Utilities"},
        "CAT": {"longName": "Caterpillar Inc."},
    }
    calls: list[str] = []

    def fake_info(ticker: str) -> dict:
        calls.append(ticker)
        if ticker == "XOM":
            raise ConnectionError("network down")
        return profiles[ticker]

    stocks = fetch_company_info(["KO", "NEE", "CAT", "XOM"], get_info=fake_info,
                                attempts=2, delay=0)

    assert list(stocks.columns) == ["ticker", "company_name", "sector", "industry", "sector_source"]
    rows = stocks.set_index("ticker")
    assert rows.loc["KO", "sector"] == "Consumer Defensive"
    assert rows.loc["KO", "sector_source"] == YFINANCE_SECTOR_SOURCE
    assert rows.loc["NEE", "company_name"] == "NextEra Energy"
    assert rows.loc["NEE", "industry"] == "Utilities - Regulated Electric"
    for fallback_ticker in ("CAT", "XOM"):
        assert rows.loc[fallback_ticker, "sector_source"] == FALLBACK_SECTOR_SOURCE
        assert rows.loc[fallback_ticker, "sector"] == fetch_data.FALLBACK_COMPANY_INFO[
            fallback_ticker]["sector"]
    assert calls.count("XOM") == 2 and calls.count("CAT") == 2 and calls.count("KO") == 1


def test_fallback_table_covers_the_universe():
    assert set(fetch_data.FALLBACK_COMPANY_INFO) == set(config.UNIVERSE)
    for entry in fetch_data.FALLBACK_COMPANY_INFO.values():
        assert entry["company_name"] and entry["sector"] and entry["industry"]


# --- The committed snapshot in data/ --------------------------------------------------


@pytest.fixture
def real_metadata(real_repo) -> dict:
    return json.loads((config.DATA_DIR / config.METADATA_FILE).read_text(encoding="utf-8"))


def test_snapshot_has_the_configured_universe(real_repo):
    prices = real_repo.load_prices()
    stocks = real_repo.load_stocks()

    assert list(prices.columns) == list(config.UNIVERSE)
    assert [s.ticker for s in stocks] == list(config.UNIVERSE)


def test_snapshot_spans_at_least_three_sectors(real_repo):
    assert len({s.sector for s in real_repo.load_stocks()}) >= config.MIN_SECTORS


def test_snapshot_period_matches_config_and_metadata(real_repo, real_metadata):
    prices = real_repo.load_prices()
    first, last = prices.index[0], prices.index[-1]

    assert len(prices) >= config.MIN_TRADING_DAYS
    assert first == pd.Timestamp(config.PERIOD_START)
    assert last == pd.Timestamp(config.PERIOD_END_EXCLUSIVE) - pd.Timedelta(days=1)
    assert first.strftime("%Y-%m-%d") == real_metadata["start_date"]
    assert last.strftime("%Y-%m-%d") == real_metadata["end_date"]
    assert real_metadata["requested_start"] == config.PERIOD_START
    assert real_metadata["requested_end_exclusive"] == config.PERIOD_END_EXCLUSIVE


def test_snapshot_prices_are_complete_and_positive(real_repo):
    prices = real_repo.load_prices()

    assert not prices.isna().any().any()
    assert (prices > 0).all().all()
    assert all(dtype == np.float64 for dtype in prices.dtypes)
    assert prices.index.is_unique and prices.index.is_monotonic_increasing


def test_snapshot_stocks_document_their_sector(real_repo):
    for stock in real_repo.load_stocks():
        assert stock.name.strip()
        assert stock.sector.strip()
        assert stock.sector_source.strip()


def test_snapshot_metadata_matches_the_data(real_repo, real_metadata):
    prices = real_repo.load_prices()
    stocks = real_repo.load_stocks()
    info = real_repo.dataset_info()

    assert set(real_metadata) == DESIGN_METADATA_KEYS
    assert real_metadata["trading_days"] == len(prices)
    assert real_metadata["cleaning_log"]["trading_days"] == len(prices)
    assert real_metadata["tickers"] == list(config.UNIVERSE)
    assert real_metadata["sectors"] == sorted({s.sector for s in stocks})
    assert real_metadata["price_field"] == "Adj Close"
    assert len(real_metadata["cleaning_steps"]) == len(describe_cleaning(
        real_metadata["cleaning_log"], []))
    assert info.ticker_count == len(config.UNIVERSE)
    assert info.sector_count == len(real_metadata["sectors"])
    assert info.fetched_at == real_metadata["fetched_at_utc"]


def test_snapshot_is_reproducible_from_the_raw_download(real_repo, real_metadata):
    raw_path = config.DATA_DIR / fetch_data.RAW_SUBDIR / fetch_data.RAW_FILE
    raw = pd.read_csv(raw_path)
    assert list(raw.columns) == RAW_COLUMNS

    prices, log, flags = clean_prices(raw)

    assert log == real_metadata["cleaning_log"]
    assert len(flags) == log["large_moves_flagged"]
    pd.testing.assert_frame_equal(prices, real_repo.load_prices(), check_index_type=False,
                                  check_exact=False, rtol=0, atol=1e-9)
