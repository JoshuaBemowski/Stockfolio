# Stockfolio dataset

Stockfolio reads a committed, cleaned snapshot of one year of daily prices for 20 U.S. stocks. This document describes where the data comes from, how it was cleaned, what each file contains, and what the data cannot tell you. Every number below comes from the files in `data/`; `tests/test_data_loader.py` checks that the files still agree with each other.

## At a glance

| Item | Value |
|---|---|
| Source | Yahoo Finance, downloaded with the open-source [yfinance](https://github.com/ranaroussi/yfinance) Python library, version 1.8.0 |
| Requested period | `start=2025-11-28`, `end=2026-11-28` (the yfinance end date is exclusive) |
| Dataset period | 2025-11-28 to 2026-11-27, both included |
| Trading days | 251 |
| Stocks | 20 (`config.UNIVERSE`) |
| Sectors | 9 |
| Price field | Adjusted Close (`Adj Close`), U.S. dollars, rounded to 4 decimal places |
| Snapshot taken | 2026-11-30 02:38:24 UTC (`fetched_at_utc` in `data/metadata.json`) |

## 1. Data source and why it was chosen

Prices and company profiles come from Yahoo Finance through yfinance (`yfinance.download` for prices, `yfinance.Ticker(t).info` for company name, sector and industry). The library and its version are recorded in `data/metadata.json` (`library`, `library_version`).

It was chosen because:

- It is free and needs no API key or account, so anyone grading or extending the project can rebuild the snapshot with one command.
- One source supplies both the daily adjusted closes and the sector and industry labels, so prices and sectors are consistent with each other.
- It provides the adjusted close directly (see section 3), which is the right input for return calculations.
- yfinance is open source (Apache-2.0), so the exact download call is inspectable.

yfinance's own README states that it is not affiliated with, endorsed or vetted by Yahoo, Inc., that it is intended for research and educational purposes, and that the Yahoo Finance API is intended for personal use only. This project uses the data for an educational assignment on that basis.

## 2. Historical period

The download requests `start=2025-11-28` and `end=2026-11-28` (`config.PERIOD_START` and `config.PERIOD_END_EXCLUSIVE`). Because yfinance treats the end date as exclusive, the last row is 2026-11-27. Yahoo returned prices for 251 dates in that window, and all 251 survived cleaning, so every calculation in the app covers exactly these 251 trading days. The app requires at least `config.MIN_TRADING_DAYS` (240) trading days and refuses to load a shorter dataset.

## 3. Price field: Adjusted Close

Only the `Adj Close` column is used. Yahoo's adjusted close is the closing price adjusted for stock splits and dividends: past prices are scaled down by the value of every later dividend (and split), so the price series behaves as if dividends had been reinvested.

Adjusted prices are used for every return calculation because a dividend payment makes the raw price drop on the ex-dividend date even though the shareholder lost nothing (they received the cash). Using raw closes would understate the return of dividend-paying stocks and would make a split look like a crash.

In this snapshot:

- No stock splits occurred in the period for any of the 20 stocks (checked with `yfinance.Ticker(t).get_actions()` on 2026-11-30).
- 18 of the 20 stocks paid 4 dividends each during the period. AMZN and TSLA paid none, and for them `Adj Close` equals `Close` on every row of `data/raw/yfinance_raw.csv`.
- For the dividend payers, `Adj Close` on the first day is below `Close`: for example KO 71.2265 vs 73.12 (ratio 0.974) and CVX 145.8136 vs 151.13 (ratio 0.965). On the last day the two are equal for all 20, because the adjustment is applied backwards from the most recent price.

The historical return used by the app is `(last adjusted close - first adjusted close) / first adjusted close`, so it reflects price change plus dividends.

## 4. The 20 stocks

The universe is 20 large, well-known U.S. companies chosen by hand to span many sectors (`config.UNIVERSE`). All are quoted in U.S. dollars on Nasdaq or the NYSE. The company names, sectors and industries below are copied from `data/stocks.csv`, which the ETL script filled from Yahoo Finance.

| Ticker | Company | Sector | Industry |
|---|---|---|---|
| AAPL | Apple Inc. | Technology | Consumer Electronics |
| MSFT | Microsoft Corporation | Technology | Software - Infrastructure |
| NVDA | NVIDIA Corporation | Technology | Semiconductors |
| GOOGL | Alphabet Inc. | Communication Services | Internet Content & Information |
| META | Meta Platforms, Inc. | Communication Services | Internet Content & Information |
| AMZN | Amazon.com, Inc. | Consumer Cyclical | Internet Retail |
| TSLA | Tesla, Inc. | Consumer Cyclical | Auto Manufacturers |
| JNJ | Johnson & Johnson | Healthcare | Drug Manufacturers - General |
| UNH | UnitedHealth Group Incorporated | Healthcare | Healthcare Plans |
| LLY | Eli Lilly and Company | Healthcare | Drug Manufacturers - General |
| JPM | JPMorgan Chase & Co. | Financial Services | Banks - Diversified |
| V | Visa Inc. | Financial Services | Credit Services |
| PG | The Procter & Gamble Company | Consumer Defensive | Household & Personal Products |
| KO | The Coca-Cola Company | Consumer Defensive | Beverages - Non-Alcoholic |
| WMT | Walmart Inc. | Consumer Defensive | Discount Stores |
| XOM | ExxonMobil Holdings Corporation | Energy | Oil & Gas Integrated |
| CVX | Chevron Corporation | Energy | Oil & Gas Integrated |
| NEE | NextEra Energy, Inc. | Utilities | Utilities - Regulated Electric |
| DUK | Duke Energy Corporation | Utilities | Utilities - Regulated Electric |
| CAT | Caterpillar Inc. | Industrials | Farm & Heavy Construction Machinery |

Stocks per sector:

| Sector | Stocks | Tickers |
|---|---|---|
| Communication Services | 2 | GOOGL, META |
| Consumer Cyclical | 2 | AMZN, TSLA |
| Consumer Defensive | 3 | PG, KO, WMT |
| Energy | 2 | XOM, CVX |
| Financial Services | 2 | JPM, V |
| Healthcare | 3 | JNJ, UNH, LLY |
| Industrials | 1 | CAT |
| Technology | 3 | AAPL, MSFT, NVDA |
| Utilities | 2 | NEE, DUK |

First and last adjusted close from `data/prices.csv`, and the resulting historical return over the 251 trading days. These are useful for checking the app's calculations by hand.

| Ticker | 2025-11-28 | 2026-11-27 | Historical return |
|---|---:|---:|---:|
| AAPL | 277.8820 | 358.5400 | +29.03% |
| MSFT | 487.9657 | 492.8500 | +1.00% |
| NVDA | 176.5770 | 150.4900 | -14.77% |
| GOOGL | 319.3495 | 274.9600 | -13.90% |
| META | 645.7595 | 628.9600 | -2.60% |
| AMZN | 233.2200 | 254.1200 | +8.96% |
| TSLA | 430.1700 | 400.0000 | -7.01% |
| JNJ | 202.6340 | 275.5100 | +35.96% |
| UNH | 321.2168 | 351.4100 | +9.40% |
| LLY | 1069.0018 | 1392.3800 | +30.25% |
| JPM | 307.1641 | 322.9600 | +5.14% |
| V | 331.8295 | 429.5600 | +29.45% |
| PG | 143.9809 | 172.8600 | +20.06% |
| KO | 71.2265 | 97.4000 | +36.75% |
| WMT | 109.5873 | 133.1300 | +21.48% |
| XOM | 112.9275 | 160.1800 | +41.84% |
| CVX | 145.8136 | 212.4500 | +45.70% |
| NEE | 83.8314 | 84.9500 | +1.33% |
| DUK | 119.7595 | 131.9100 | +10.15% |
| CAT | 570.9052 | 561.7400 | -1.61% |

## 5. Where the sector labels come from

Sector and industry labels are not typed in by hand. For each ticker the ETL script calls `yfinance.Ticker(ticker).info` and reads:

| Field in `stocks.csv` | Taken from `Ticker.info` |
|---|---|
| `company_name` | `longName`, or `shortName` if `longName` is empty |
| `sector` | `sector` |
| `industry` | `industry` |

These are the labels shown on Yahoo Finance's company profile pages. Each row records where its sector came from in `sector_source`. For this snapshot, all 20 rows say `yfinance Ticker.info['sector']`: no fallback was needed.

The script retries each lookup up to 3 times. If Yahoo still returns no sector, it uses the `FALLBACK_COMPANY_INFO` table in `scripts/fetch_data.py`, which holds the same Yahoo labels recorded on 2026-11-30, and writes a `sector_source` that starts with `fallback:` so the substitution is visible in the data and in the app.

## 6. Cleaning

`scripts/fetch_data.py` keeps the download untouched in `data/raw/yfinance_raw.csv` and builds `data/prices.csv` from it with the pure function `clean_prices`. The steps run in this order. The counts are from `cleaning_log` in `data/metadata.json`.

| # | Step | Count in this snapshot |
|---|---|---|
| 1 | Use only the `Adj Close` field; the other fields stay in the raw file for auditing. | 5,020 raw rows (251 dates x 20 tickers) |
| 2 | Verify that every ticker in `config.UNIVERSE` has prices; stop with an error otherwise. | 20 of 20 found |
| 3 | Sort by date and drop duplicate dates (keep the first record). | 0 dropped |
| 4 | Drop dates on which every ticker is missing. | 0 dropped |
| 5 | Forward-fill isolated single-day gaps: one missing price with a valid price on both sides, for the same ticker. Longer gaps are not filled. | 0 filled |
| 6 | Drop dates still missing any price, so all tickers share one trading calendar. | 0 dropped |
| 7 | Verify every price is greater than zero; stop with an error otherwise. | 0 non-positive |
| 8 | Flag (do not remove) daily moves larger than +/-25%. | 1 flagged |
| 9 | Round to 4 decimal places. | all 5,020 prices |
| 10 | Require at least 240 trading days; stop with an error otherwise. | 251 trading days |

The download was complete: steps 3 to 7 changed nothing in this snapshot. They exist so that a refresh with a worse download is either repaired in a documented way or rejected. `tests/test_data_loader.py` exercises each step on a synthetic download that contains a duplicate date, a holiday row with no prices, a single-day gap, a two-day gap, and large moves in both directions.

### Flagged move

| Date | Ticker | Previous adjusted close | Adjusted close | Daily change |
|---|---|---:|---:|---:|
| 2026-11-23 | NVDA | 125.53 | 165.05 | +31.48% |

It was kept. The day before (2026-11-20), NVDA fell from 145.98 to 125.53 (-14.01%). Yahoo's other fields agree with the jump: on 2026-11-23 NVDA opened at 167.04, traded between 156.93 and 171.50, and closed at 165.05. Volume was 633.4 million shares on 2026-11-20 and 782.6 million on 2026-11-23, against a median of 148.6 million for the year. That is consistent with a genuine market move rather than a bad tick, but it was not checked against a second data source. The move affects NVDA's volatility and maximum drawdown. It does not affect NVDA's historical return, which only uses the first and last prices.

## 7. Data dictionary

### `data/prices.csv`

Wide table, 251 rows and 21 columns.

| Column | Type | Meaning |
|---|---|---|
| `Date` | string `YYYY-MM-DD` | Trading date. Ascending and unique. |
| `AAPL` ... `CAT` (20 columns, in `config.UNIVERSE` order) | float, 4 decimals | Adjusted close for that ticker on that date, in U.S. dollars. No blanks. |

### `data/stocks.csv`

One row per ticker, 20 rows, in `config.UNIVERSE` order.

| Column | Type | Meaning |
|---|---|---|
| `ticker` | string | Yahoo Finance ticker symbol; matches a column in `prices.csv`. |
| `company_name` | string | Company name from `Ticker.info['longName']` (or `shortName`). |
| `sector` | string | Yahoo Finance sector from `Ticker.info['sector']`. |
| `industry` | string | Yahoo Finance industry from `Ticker.info['industry']`. |
| `sector_source` | string | Where `sector` came from: `yfinance Ticker.info['sector']`, or a `fallback: ...` note (see section 5). |

### `data/metadata.json`

| Key | Meaning |
|---|---|
| `source` | Human-readable data source (`config.DATA_SOURCE_NAME`). |
| `source_url` | Link to the library used (`config.DATA_SOURCE_URL`). |
| `library` | `yfinance`. |
| `library_version` | yfinance version used for the download (`1.8.0`). |
| `price_field` | Column of the download used for prices (`Adj Close`). |
| `requested_start` | Start date passed to yfinance (inclusive). |
| `requested_end_exclusive` | End date passed to yfinance (exclusive). |
| `start_date` | First date in `prices.csv`. |
| `end_date` | Last date in `prices.csv`. |
| `trading_days` | Number of rows in `prices.csv`. |
| `tickers` | Tickers in column order. |
| `sectors` | Distinct sectors in `stocks.csv`, sorted. |
| `fetched_at_utc` | When the snapshot was downloaded (ISO 8601, UTC). |
| `cleaning_steps` | One sentence per cleaning step, with its count and the flagged moves. |
| `cleaning_log` | Counts per step: `raw_rows`, `raw_dates`, `tickers_expected`, `tickers_found`, `duplicate_dates_dropped`, `all_missing_dates_dropped`, `single_day_gaps_filled`, `incomplete_dates_dropped`, `non_positive_prices`, `large_moves_flagged`, `trading_days`. |

### `data/raw/yfinance_raw.csv`

The download exactly as yfinance returned it (`auto_adjust=False`), reshaped to long format: one row per date and ticker, 5,020 rows. Values are written at full precision.

| Column | Type | Meaning |
|---|---|---|
| `Date` | string `YYYY-MM-DD` | Trading date. |
| `Ticker` | string | Ticker symbol. |
| `Open`, `High`, `Low` | float | Daily open, high and low as reported by Yahoo, U.S. dollars. |
| `Close` | float | Daily close as reported by Yahoo, not adjusted for dividends. |
| `Adj Close` | float | Close adjusted for splits and dividends; the only field used downstream. |
| `Volume` | integer | Shares traded that day. |

## 8. Refreshing the snapshot

From the repository root, with the tools requirements installed (`requirements-tools.txt`):

```bash
.venv/bin/python -m scripts.fetch_data
```

The script downloads the same period and universe from `stockfolio/config.py`, re-runs the cleaning, overwrites the four files in `data/`, and prints a summary (tickers, sectors, period, cleaning counts, flagged moves). `--data-dir PATH` writes somewhere else instead. Update the numbers in this document after a refresh.

A refresh does not reproduce the committed prices bit for bit, even for the same period:

- Yahoo recomputes adjusted closes on every request. Repeat downloads of the same period, made minutes apart on 2026-11-30, returned identical `Close` values, but `Adj Close` values differed around the seventh significant digit. After rounding to 4 decimals, a little over 200 of the 5,020 cleaned prices differed from the committed snapshot by 0.0001 to 0.0003. In one such comparison, the largest change in any stock's historical return was 0.000015 percentage points.
- Yahoo revises past adjusted closes whenever a later dividend or split is applied, so a refresh after a new ex-dividend date shifts the earlier prices of that stock.

This is why the app reads the committed snapshot rather than downloading prices itself.

Running `pytest tests/test_data_loader.py` afterwards checks the new snapshot, including that re-running `clean_prices` on `data/raw/yfinance_raw.csv` reproduces `data/prices.csv` and the recorded `cleaning_log`.

## 9. How the app uses the data

The web app never calls Yahoo Finance or any other API at runtime. `stockfolio/data_loader.py` (`StockRepository`) reads only the committed files in `data/`, so every run gives the same results and the app works offline. Only `scripts/fetch_data.py` touches the network, and only when someone runs it.

On first use, `StockRepository` validates the files and raises `DataError` with a specific message if a file or column is missing, a date is invalid, duplicated or out of order, a price is blank, non-numeric or not positive, a stock has a blank name, sector or sector source, the tickers in `prices.csv` and `stocks.csv` disagree, `metadata.json` disagrees with `prices.csv`, or there are fewer than 240 trading days. It then caches the data for the life of the process.

## 10. Limitations

- **One year only.** 251 trading days is a short window. A single year's return and volatility say little about how a stock behaves over a full market cycle, and past results do not predict future ones.
- **Hand-picked, survivorship-biased universe.** The 20 stocks were chosen in 2026 because they are large, well-known companies today. Companies that shrank, were acquired or went bankrupt are not candidates, so the universe is tilted towards past winners. The portfolio suggestions only ever pick from these 20.
- **Sector labels are Yahoo's.** They follow Yahoo Finance's classification, which can differ from other schemes such as GICS. Each company has exactly one sector even when its business spans several.
- **Unofficial data for personal and educational use.** yfinance is not affiliated with Yahoo, and Yahoo Finance data is provided for personal use. The data has not been reconciled with an exchange or a second vendor, and adjusted closes can be revised by Yahoo after the snapshot date.
- **Snapshot in time.** Prices are as Yahoo reported them on 2026-11-30 (UTC). Company names, sectors and industries are the profile values on that date, not as of the start of the period.
- **Daily closes only.** Intraday moves, trading costs, taxes and currency effects are not modelled. All prices are in U.S. dollars.
