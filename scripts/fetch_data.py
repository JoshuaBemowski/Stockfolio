"""Offline ETL that builds the committed dataset snapshot in data/.

Downloads daily prices and company profiles for `config.UNIVERSE` from Yahoo Finance
(through the yfinance library), cleans the adjusted closes, and writes the four files
described in docs/DESIGN.md section 2. Run it from the repository root:

    .venv/bin/python -m scripts.fetch_data

The web app never runs this script; it only reads the files the script writes.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Any

import pandas as pd

from stockfolio import config
from stockfolio.models import DataError

RAW_COLUMNS = ["Date", "Ticker", "Open", "High", "Low", "Close", "Adj Close", "Volume"]
STOCK_COLUMNS = ["ticker", "company_name", "sector", "industry", "sector_source"]
PRICE_FIELD = "Adj Close"
PRICE_DECIMALS = 4
LARGE_MOVE_THRESHOLD = 0.25
RAW_SUBDIR = "raw"
RAW_FILE = "yfinance_raw.csv"
LIBRARY = "yfinance"
MAX_ATTEMPTS = 3
RETRY_DELAY_SECONDS = 2.0
DOWNLOAD_TIMEOUT_SECONDS = 30

YFINANCE_SECTOR_SOURCE = "yfinance Ticker.info['sector']"
FALLBACK_SECTOR_SOURCE = (
    "fallback: FALLBACK_COMPANY_INFO in scripts/fetch_data.py "
    "(Yahoo Finance label recorded 2026-11-30, used because Ticker.info had no sector)"
)

# Used only when Yahoo Finance returns no profile for a ticker after every retry. The
# labels were copied from yfinance Ticker.info on 2026-11-30, so a fallback row keeps
# Yahoo's sector taxonomy.
FALLBACK_COMPANY_INFO: dict[str, dict[str, str]] = {
    "AAPL": {"company_name": "Apple Inc.", "sector": "Technology",
             "industry": "Consumer Electronics"},
    "MSFT": {"company_name": "Microsoft Corporation", "sector": "Technology",
             "industry": "Software - Infrastructure"},
    "NVDA": {"company_name": "NVIDIA Corporation", "sector": "Technology",
             "industry": "Semiconductors"},
    "GOOGL": {"company_name": "Alphabet Inc.", "sector": "Communication Services",
              "industry": "Internet Content & Information"},
    "META": {"company_name": "Meta Platforms, Inc.", "sector": "Communication Services",
             "industry": "Internet Content & Information"},
    "AMZN": {"company_name": "Amazon.com, Inc.", "sector": "Consumer Cyclical",
             "industry": "Internet Retail"},
    "TSLA": {"company_name": "Tesla, Inc.", "sector": "Consumer Cyclical",
             "industry": "Auto Manufacturers"},
    "JNJ": {"company_name": "Johnson & Johnson", "sector": "Healthcare",
            "industry": "Drug Manufacturers - General"},
    "UNH": {"company_name": "UnitedHealth Group Incorporated", "sector": "Healthcare",
            "industry": "Healthcare Plans"},
    "LLY": {"company_name": "Eli Lilly and Company", "sector": "Healthcare",
            "industry": "Drug Manufacturers - General"},
    "JPM": {"company_name": "JPMorgan Chase & Co.", "sector": "Financial Services",
            "industry": "Banks - Diversified"},
    "V": {"company_name": "Visa Inc.", "sector": "Financial Services",
          "industry": "Credit Services"},
    "PG": {"company_name": "The Procter & Gamble Company", "sector": "Consumer Defensive",
           "industry": "Household & Personal Products"},
    "KO": {"company_name": "The Coca-Cola Company", "sector": "Consumer Defensive",
           "industry": "Beverages - Non-Alcoholic"},
    "WMT": {"company_name": "Walmart Inc.", "sector": "Consumer Defensive",
            "industry": "Discount Stores"},
    "XOM": {"company_name": "ExxonMobil Holdings Corporation", "sector": "Energy",
            "industry": "Oil & Gas Integrated"},
    "CVX": {"company_name": "Chevron Corporation", "sector": "Energy",
            "industry": "Oil & Gas Integrated"},
    "NEE": {"company_name": "NextEra Energy, Inc.", "sector": "Utilities",
            "industry": "Utilities - Regulated Electric"},
    "DUK": {"company_name": "Duke Energy Corporation", "sector": "Utilities",
            "industry": "Utilities - Regulated Electric"},
    "CAT": {"company_name": "Caterpillar Inc.", "sector": "Industrials",
            "industry": "Farm & Heavy Construction Machinery"},
}


def _yfinance() -> ModuleType:
    # yfinance is a tools-only dependency (requirements-tools.txt), so it is imported
    # lazily: the pure cleaning code must stay importable and testable without it.
    import yfinance

    return yfinance


def _retry[T](action: Callable[[], T], what: str, attempts: int, delay: float) -> T:
    """Run `action`, retrying with exponential backoff; raise DataError if every attempt fails."""
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return action()
        except Exception as exc:  # yfinance raises many network and parsing error types
            last_error = exc
            if attempt < attempts:
                time.sleep(delay * 2 ** (attempt - 1))
    raise DataError(f"{what} failed after {attempts} attempts: {last_error}") from last_error


def to_long(frame: pd.DataFrame) -> pd.DataFrame:
    """Convert a yfinance frame with (Price, Ticker) columns to long RAW_COLUMNS format."""
    long = frame.rename_axis(index="Date").stack(level="Ticker").reset_index()
    long.columns.name = None
    missing = [c for c in RAW_COLUMNS if c not in long.columns]
    if missing:
        raise DataError(f"Download is missing the columns: {', '.join(missing)}")
    return long.loc[:, RAW_COLUMNS]


def download_raw(
    tickers: Sequence[str] = config.UNIVERSE,
    start: str = config.PERIOD_START,
    end_exclusive: str = config.PERIOD_END_EXCLUSIVE,
    attempts: int = MAX_ATTEMPTS,
    delay: float = RETRY_DELAY_SECONDS,
) -> pd.DataFrame:
    """Download daily Open, High, Low, Close, Adj Close and Volume for `tickers`, in long format."""
    yf = _yfinance()

    def attempt() -> pd.DataFrame:
        frame = yf.download(
            list(tickers), start=start, end=end_exclusive, auto_adjust=False,
            actions=False, keepna=True, group_by="column", multi_level_index=True,
            progress=False, threads=True, timeout=DOWNLOAD_TIMEOUT_SECONDS,
        )
        if frame is None or frame.empty:
            raise DataError("Yahoo Finance returned no rows")
        long = to_long(frame)
        returned = set(long.loc[long[PRICE_FIELD].notna(), "Ticker"])
        missing = [t for t in tickers if t not in returned]
        if missing:
            raise DataError(f"Yahoo Finance returned no prices for {', '.join(missing)}")
        return long

    return _retry(attempt, "Downloading prices from Yahoo Finance", attempts, delay)


def clean_prices(
    raw_long: pd.DataFrame,
    tickers: Sequence[str] = config.UNIVERSE,
    min_trading_days: int = config.MIN_TRADING_DAYS,
    move_threshold: float = LARGE_MOVE_THRESHOLD,
) -> tuple[pd.DataFrame, dict[str, int], list[dict[str, Any]]]:
    """Turn the raw long download into a clean, wide frame of adjusted closes.

    Pure function (no I/O). Returns `(prices, cleaning_log, flags)`: `prices` has a
    DatetimeIndex named Date and one float column per ticker in `tickers` order,
    `cleaning_log` holds a count for every step, and `flags` lists the daily moves
    beyond +/- `move_threshold`, which are kept in the data. Raises DataError when a
    ticker is missing, a price is not positive, or too few trading days remain.
    """
    absent_columns = [c for c in ("Date", "Ticker", PRICE_FIELD) if c not in raw_long.columns]
    if absent_columns:
        raise DataError(f"Raw data is missing the columns: {', '.join(absent_columns)}")

    records = raw_long.loc[:, ["Date", "Ticker", PRICE_FIELD]].copy()
    records["Date"] = pd.to_datetime(records["Date"])
    records[PRICE_FIELD] = pd.to_numeric(records[PRICE_FIELD], errors="coerce")
    log: dict[str, int] = {"raw_rows": len(records), "raw_dates": int(records["Date"].nunique())}

    present = set(records.loc[records[PRICE_FIELD].notna(), "Ticker"])
    missing = [t for t in tickers if t not in present]
    if missing:
        raise DataError(f"No {PRICE_FIELD} values in the raw data for: {', '.join(missing)}")
    log["tickers_expected"] = len(tickers)
    log["tickers_found"] = len(tickers) - len(missing)

    records = records.sort_values("Date", kind="stable")
    duplicated = records.duplicated(subset=["Date", "Ticker"], keep="first")
    log["duplicate_dates_dropped"] = int(records.loc[duplicated, "Date"].nunique())
    records = records.loc[~duplicated]

    prices = records.pivot(index="Date", columns="Ticker", values=PRICE_FIELD)
    prices = prices.reindex(columns=list(tickers)).sort_index()
    prices.columns.name = None

    all_missing = prices.isna().all(axis=1)
    log["all_missing_dates_dropped"] = int(all_missing.sum())
    prices = prices.loc[~all_missing]

    isolated_gap = prices.isna() & prices.shift(1).notna() & prices.shift(-1).notna()
    log["single_day_gaps_filled"] = int(isolated_gap.to_numpy().sum())
    prices = prices.mask(isolated_gap, prices.shift(1))

    incomplete = prices.isna().any(axis=1)
    log["incomplete_dates_dropped"] = int(incomplete.sum())
    prices = prices.loc[~incomplete]

    non_positive = int((prices <= 0).to_numpy().sum())
    if non_positive:
        raise DataError(f"{non_positive} adjusted closes are zero or negative")
    log["non_positive_prices"] = non_positive

    flags = flag_large_moves(prices, move_threshold)
    log["large_moves_flagged"] = len(flags)

    prices = prices.round(PRICE_DECIMALS).astype("float64")
    prices.index.name = "Date"
    log["trading_days"] = len(prices)
    if len(prices) < min_trading_days:
        raise DataError(
            f"Only {len(prices)} trading days remain after cleaning; "
            f"at least {min_trading_days} are required"
        )
    return prices, log, flags


def flag_large_moves(prices: pd.DataFrame, threshold: float) -> list[dict[str, Any]]:
    """List every day-over-day change in a ticker's price larger than +/- `threshold`."""
    returns = prices.pct_change().iloc[1:]
    previous = prices.shift(1).iloc[1:]
    hits = (returns.abs() > threshold).stack()
    return [
        {
            "date": date.strftime("%Y-%m-%d"),
            "ticker": ticker,
            "previous_close": round(float(previous.at[date, ticker]), PRICE_DECIMALS),
            "close": round(float(prices.at[date, ticker]), PRICE_DECIMALS),
            "daily_return": round(float(returns.at[date, ticker]), 6),
        }
        for date, ticker in hits[hits].index
    ]


def describe_cleaning(
    log: dict[str, int],
    flags: list[dict[str, Any]],
    min_trading_days: int = config.MIN_TRADING_DAYS,
) -> list[str]:
    """Human-readable sentence for each cleaning step, with the counts from `log`."""
    if flags:
        moves = "; ".join(
            f"{f['ticker']} on {f['date']} ({f['daily_return']:+.2%}, "
            f"{f['previous_close']:.2f} -> {f['close']:.2f})"
            for f in flags
        )
        flag_text = f"{len(flags)} found and kept: {moves}."
    else:
        flag_text = "none found."
    return [
        f"Used only the '{PRICE_FIELD}' field (close adjusted for splits and dividends); "
        f"the other downloaded fields stay in data/raw/{RAW_FILE} for auditing.",
        f"Verified that all {log['tickers_expected']} tickers in the universe are present "
        f"({log['tickers_found']} found).",
        f"Sorted by date and dropped {log['duplicate_dates_dropped']} duplicate dates.",
        f"Dropped {log['all_missing_dates_dropped']} dates on which every ticker was missing.",
        f"Forward-filled {log['single_day_gaps_filled']} isolated single-day gaps "
        "(one missing price between two valid prices of the same ticker).",
        f"Dropped {log['incomplete_dates_dropped']} dates still missing a price, so every "
        "ticker shares the same trading calendar.",
        f"Verified that every adjusted close is greater than zero "
        f"({log['non_positive_prices']} were not).",
        f"Flagged daily moves larger than +/-{LARGE_MOVE_THRESHOLD:.0%} for review "
        f"without removing them: {flag_text}",
        f"Rounded adjusted closes to {PRICE_DECIMALS} decimal places.",
        f"Checked that at least {min_trading_days} trading days remain: "
        f"{log['trading_days']} do.",
    ]


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _yahoo_info(ticker: str) -> dict[str, Any]:
    return _yfinance().Ticker(ticker).info or {}


def _profile_with_sector(get_info: Callable[[str], dict[str, Any]], ticker: str) -> dict[str, Any]:
    info = get_info(ticker)
    if not _text(info.get("sector")):
        raise DataError(f"Ticker.info for {ticker} has no sector")
    return info


def _company_row(ticker: str, info: dict[str, Any] | None) -> dict[str, str]:
    fallback = FALLBACK_COMPANY_INFO.get(ticker)
    if info is None:
        if fallback is None:
            raise DataError(f"No Yahoo Finance profile and no fallback entry for {ticker}")
        return {"ticker": ticker, **fallback, "sector_source": FALLBACK_SECTOR_SOURCE}
    fallback = fallback or {}
    return {
        "ticker": ticker,
        "company_name": _text(info.get("longName")) or _text(info.get("shortName"))
        or fallback.get("company_name", ticker),
        "sector": _text(info["sector"]),
        "industry": _text(info.get("industry")) or fallback.get("industry", ""),
        "sector_source": YFINANCE_SECTOR_SOURCE,
    }


def fetch_company_info(
    tickers: Sequence[str] = config.UNIVERSE,
    get_info: Callable[[str], dict[str, Any]] = _yahoo_info,
    attempts: int = MAX_ATTEMPTS,
    delay: float = RETRY_DELAY_SECONDS,
) -> pd.DataFrame:
    """Company name, sector and industry per ticker (STOCK_COLUMNS), in `tickers` order."""
    rows = []
    for ticker in tickers:
        try:
            info = _retry(partial(_profile_with_sector, get_info, ticker),
                          f"Fetching the Yahoo Finance profile of {ticker}", attempts, delay)
        except DataError as exc:
            print(f"warning: {exc}; using FALLBACK_COMPANY_INFO", file=sys.stderr)
            info = None
        rows.append(_company_row(ticker, info))
    return pd.DataFrame(rows, columns=STOCK_COLUMNS)


def build_metadata(
    prices: pd.DataFrame,
    stocks: pd.DataFrame,
    cleaning_log: dict[str, int],
    flags: list[dict[str, Any]],
    library_version: str,
    fetched_at: datetime,
    min_trading_days: int = config.MIN_TRADING_DAYS,
) -> dict[str, Any]:
    """The metadata.json document (keys per docs/DESIGN.md section 2)."""
    return {
        "source": config.DATA_SOURCE_NAME,
        "source_url": config.DATA_SOURCE_URL,
        "library": LIBRARY,
        "library_version": library_version,
        "price_field": PRICE_FIELD,
        "requested_start": config.PERIOD_START,
        "requested_end_exclusive": config.PERIOD_END_EXCLUSIVE,
        "start_date": prices.index[0].strftime("%Y-%m-%d"),
        "end_date": prices.index[-1].strftime("%Y-%m-%d"),
        "trading_days": len(prices),
        "tickers": list(prices.columns),
        "sectors": sorted(stocks["sector"].unique().tolist()),
        "fetched_at_utc": fetched_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cleaning_steps": describe_cleaning(cleaning_log, flags, min_trading_days),
        "cleaning_log": dict(cleaning_log),
    }


def write_outputs(
    prices: pd.DataFrame,
    stocks: pd.DataFrame,
    metadata: dict[str, Any],
    raw_long: pd.DataFrame,
    data_dir: Path | str = config.DATA_DIR,
) -> list[Path]:
    """Write prices.csv, stocks.csv, metadata.json and raw/yfinance_raw.csv; return their paths."""
    data_dir = Path(data_dir)
    (data_dir / RAW_SUBDIR).mkdir(parents=True, exist_ok=True)
    paths = [
        data_dir / config.PRICES_FILE,
        data_dir / config.STOCKS_FILE,
        data_dir / config.METADATA_FILE,
        data_dir / RAW_SUBDIR / RAW_FILE,
    ]

    wide = prices.copy()
    wide.index = wide.index.strftime("%Y-%m-%d")
    wide.index.name = "Date"
    wide.to_csv(paths[0], float_format=f"%.{PRICE_DECIMALS}f", lineterminator="\n")

    stocks.to_csv(paths[1], columns=STOCK_COLUMNS, index=False, lineterminator="\n")

    paths[2].write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

    raw = raw_long.copy()
    raw["Date"] = pd.to_datetime(raw["Date"]).dt.strftime("%Y-%m-%d")
    raw.to_csv(paths[3], columns=RAW_COLUMNS, index=False, lineterminator="\n")
    return paths


def summarize(prices: pd.DataFrame, stocks: pd.DataFrame, metadata: dict[str, Any],
              flags: list[dict[str, Any]], paths: Sequence[Path]) -> str:
    """Short console report of what was written."""
    sector_counts = stocks["sector"].value_counts().sort_index()
    fallbacks = int((stocks["sector_source"] != YFINANCE_SECTOR_SOURCE).sum())
    lines = [
        f"Tickers:      {prices.shape[1]} ({', '.join(prices.columns)})",
        f"Sectors:      {len(sector_counts)} ("
        + ", ".join(f"{s} {n}" for s, n in sector_counts.items()) + ")",
        f"Period:       {metadata['start_date']} to {metadata['end_date']} "
        f"({metadata['trading_days']} trading days)",
        f"Sector fallbacks used: {fallbacks}",
        "Cleaning log: " + ", ".join(f"{k}={v}" for k, v in metadata["cleaning_log"].items()),
        f"Flagged moves: {len(flags)}",
        *(f"  {f['date']} {f['ticker']} {f['daily_return']:+.2%}" for f in flags),
        "Wrote:",
        *(f"  {p}" for p in paths),
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Download, clean and write the snapshot; print a summary."""
    parser = argparse.ArgumentParser(description="Rebuild the Stockfolio data snapshot.")
    parser.add_argument("--data-dir", type=Path, default=config.DATA_DIR,
                        help="output directory (default: %(default)s)")
    args = parser.parse_args(argv)

    raw_long = download_raw()
    prices, cleaning_log, flags = clean_prices(raw_long)
    stocks = fetch_company_info(list(prices.columns))
    metadata = build_metadata(prices, stocks, cleaning_log, flags,
                              library_version=_yfinance().__version__,
                              fetched_at=datetime.now(UTC))
    paths = write_outputs(prices, stocks, metadata, raw_long, args.data_dir)
    print(summarize(prices, stocks, metadata, flags, paths))
    return 0


if __name__ == "__main__":
    sys.exit(main())
