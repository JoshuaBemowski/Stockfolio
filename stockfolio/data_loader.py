"""Data layer: reads and validates the committed dataset snapshot in data/.

`StockRepository` implements `models.StockDataSource`. It never calls Yahoo Finance;
`scripts/fetch_data.py` produces the files it reads (see docs/DATA.md).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from stockfolio import config
from stockfolio.models import DataError, DatasetInfo, StockInfo

DATE_COLUMN = "Date"
DATE_FORMAT = "%Y-%m-%d"
STOCK_COLUMNS = ("ticker", "company_name", "sector", "industry", "sector_source")
REQUIRED_STOCK_TEXT = ("ticker", "company_name", "sector", "sector_source")
UNKNOWN_FETCHED_AT = "unknown"


def _line(position: int) -> int:
    """CSV line number (the header is line 1) of a 0-based data row."""
    return position + 2


class StockRepository:
    """Reads prices.csv, stocks.csv and metadata.json lazily and caches the results."""

    def __init__(
        self,
        data_dir: Path | str = config.DATA_DIR,
        min_trading_days: int = config.MIN_TRADING_DAYS,
    ):
        self.data_dir = Path(data_dir)
        self.min_trading_days = min_trading_days
        self._prices: pd.DataFrame | None = None
        self._stocks: list[StockInfo] | None = None
        self._info: DatasetInfo | None = None

    @property
    def prices_path(self) -> Path:
        return self.data_dir / config.PRICES_FILE

    @property
    def stocks_path(self) -> Path:
        return self.data_dir / config.STOCKS_FILE

    @property
    def metadata_path(self) -> Path:
        return self.data_dir / config.METADATA_FILE

    def load_prices(self) -> pd.DataFrame:
        """Adjusted closes: DatetimeIndex named Date (ascending), one float column per ticker."""
        if self._prices is None:
            self._prices = self._read_prices()
        return self._prices.copy()

    def load_stocks(self) -> list[StockInfo]:
        """One StockInfo per ticker, in the same order as the price columns."""
        if self._stocks is None:
            self._stocks = self._read_stocks(list(self.load_prices().columns))
        return list(self._stocks)

    def dataset_info(self) -> DatasetInfo:
        """Provenance from metadata.json plus counts computed from the loaded data."""
        if self._info is None:
            self._info = self._build_info()
        return self._info

    def _read_csv(self, path: Path) -> pd.DataFrame:
        if not path.is_file():
            raise DataError(
                f"Data file not found: {path}. "
                "Run `python -m scripts.fetch_data` to create the dataset snapshot."
            )
        try:
            return pd.read_csv(path, dtype=str, keep_default_na=False, skipinitialspace=True)
        except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as exc:
            raise DataError(f"{path.name} could not be read as CSV: {exc}") from exc

    def _read_prices(self) -> pd.DataFrame:
        name = self.prices_path.name
        table = self._read_csv(self.prices_path)
        if DATE_COLUMN not in table.columns:
            raise DataError(f"{name} has no '{DATE_COLUMN}' column.")
        tickers = [c for c in table.columns if c != DATE_COLUMN]
        if not tickers:
            raise DataError(f"{name} has no ticker columns after '{DATE_COLUMN}'.")
        if table.empty:
            raise DataError(f"{name} has no data rows.")
        if len(table) < self.min_trading_days:
            raise DataError(
                f"{name} has {len(table)} trading days; "
                f"at least {self.min_trading_days} are required."
            )

        dates = self._parse_dates(table[DATE_COLUMN], name)
        values = {ticker: self._parse_prices(table[ticker], ticker, dates, name)
                  for ticker in tickers}
        prices = pd.DataFrame(values, index=pd.DatetimeIndex(dates, name=DATE_COLUMN))
        prices.columns.name = None
        return prices

    @staticmethod
    def _parse_dates(raw: pd.Series, name: str) -> pd.Series:
        text = raw.str.strip()
        dates = pd.to_datetime(text, format=DATE_FORMAT, errors="coerce")
        bad = dates.isna()
        if bad.any():
            position = int(np.flatnonzero(bad)[0])
            raise DataError(
                f"{name} line {_line(position)}: date {text.iloc[position]!r} "
                f"is not a valid YYYY-MM-DD date."
            )
        duplicated = dates.duplicated()
        if duplicated.any():
            position = int(np.flatnonzero(duplicated)[0])
            raise DataError(
                f"{name} line {_line(position)}: date {text.iloc[position]} appears more than once."
            )
        backwards = dates.diff() < pd.Timedelta(0)
        if backwards.any():
            position = int(np.flatnonzero(backwards)[0])
            raise DataError(
                f"{name} line {_line(position)}: date {text.iloc[position]} comes after "
                f"{text.iloc[position - 1]}; dates must be in ascending order."
            )
        return dates

    @staticmethod
    def _parse_prices(raw: pd.Series, ticker: str, dates: pd.Series, name: str) -> np.ndarray:
        text = raw.str.strip()

        def where(position: int) -> str:
            return f"{name} line {_line(position)}: {ticker} on {dates.iloc[position]:%Y-%m-%d}"

        blank = text == ""
        if blank.any():
            raise DataError(f"{where(int(np.flatnonzero(blank)[0]))} has a blank price.")
        numbers = pd.to_numeric(text, errors="coerce").to_numpy(dtype="float64")
        not_numeric = ~np.isfinite(numbers)
        if not_numeric.any():
            position = int(np.flatnonzero(not_numeric)[0])
            raise DataError(f"{where(position)} has a non-numeric price {text.iloc[position]!r}.")
        not_positive = numbers <= 0
        if not_positive.any():
            position = int(np.flatnonzero(not_positive)[0])
            raise DataError(
                f"{where(position)} has price {text.iloc[position]}; prices must be greater than 0."
            )
        return numbers

    def _read_stocks(self, price_tickers: list[str]) -> list[StockInfo]:
        name = self.stocks_path.name
        table = self._read_csv(self.stocks_path)
        missing = [c for c in STOCK_COLUMNS if c not in table.columns]
        if missing:
            raise DataError(f"{name} is missing the columns: {', '.join(missing)}.")
        table = table.loc[:, list(STOCK_COLUMNS)].apply(lambda column: column.str.strip())

        for column in REQUIRED_STOCK_TEXT:
            blank = table[column] == ""
            if blank.any():
                position = int(np.flatnonzero(blank)[0])
                label = table["ticker"].iloc[position] or "(blank ticker)"
                raise DataError(f"{name} line {_line(position)} ({label}) has a blank {column}.")
        duplicated = table["ticker"].duplicated()
        if duplicated.any():
            dupes = sorted(set(table.loc[duplicated, "ticker"]))
            raise DataError(f"{name} lists these tickers more than once: {', '.join(dupes)}.")

        listed, priced = set(table["ticker"]), set(price_tickers)
        no_info = [t for t in price_tickers if t not in listed]
        no_prices = [t for t in table["ticker"] if t not in priced]
        if no_info or no_prices:
            problems = []
            if no_info:
                problems.append(f"in {config.PRICES_FILE} but not {name}: {', '.join(no_info)}")
            if no_prices:
                problems.append(f"in {name} but not {config.PRICES_FILE}: {', '.join(no_prices)}")
            raise DataError("Ticker mismatch between data files; " + "; ".join(problems) + ".")

        rows = table.set_index("ticker")
        return [
            StockInfo(
                ticker=ticker,
                name=rows.at[ticker, "company_name"],
                sector=rows.at[ticker, "sector"],
                industry=rows.at[ticker, "industry"],
                sector_source=rows.at[ticker, "sector_source"],
            )
            for ticker in price_tickers
        ]

    def _read_metadata(self) -> dict[str, Any] | None:
        if not self.metadata_path.is_file():
            return None
        try:
            metadata = json.loads(self.metadata_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise DataError(f"{self.metadata_path.name} is not valid JSON: {exc}") from exc
        if not isinstance(metadata, dict):
            raise DataError(f"{self.metadata_path.name} must contain a JSON object.")
        return metadata

    def _build_info(self) -> DatasetInfo:
        prices = self.load_prices()
        stocks = self.load_stocks()
        computed = {
            "start_date": prices.index[0].strftime(DATE_FORMAT),
            "end_date": prices.index[-1].strftime(DATE_FORMAT),
            "trading_days": len(prices),
        }
        metadata = self._read_metadata() or {}
        for key, actual in computed.items():
            if key in metadata and metadata[key] != actual:
                raise DataError(
                    f"{self.metadata_path.name} says {key} is {metadata[key]!r}, but "
                    f"{config.PRICES_FILE} gives {actual!r}; regenerate the snapshot."
                )
        return DatasetInfo(
            source=str(metadata.get("source", config.DATA_SOURCE_NAME)),
            source_url=str(metadata.get("source_url", config.DATA_SOURCE_URL)),
            start_date=computed["start_date"],
            end_date=computed["end_date"],
            trading_days=computed["trading_days"],
            ticker_count=len(stocks),
            sector_count=len({stock.sector for stock in stocks}),
            fetched_at=str(metadata.get("fetched_at_utc", UNKNOWN_FETCHED_AT)),
        )
