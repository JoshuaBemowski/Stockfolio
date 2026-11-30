# Stockfolio design specification

This is the build contract for every module. Shared constants live in `stockfolio/config.py`, and shared record types live in `stockfolio/models.py`. Both are fixed; a module that needs a new constant or type adds it there and does not redefine it locally.

## 1. Architecture

A layered monolith in Python, served by Flask. Each layer only calls the layer below it.

```
Browser (HTML form, results page, JSON API clients)
        |
Presentation layer   stockfolio/web/        Flask routes, Jinja templates, CSS, JSON API
        |
Service layer        stockfolio/service.py  PortfolioService facade: validate -> analyze -> strategy -> portfolio math
        |
Domain layer         stockfolio/validation.py   input parsing and validation
                     stockfolio/analytics.py    per-stock metrics
                     stockfolio/strategies.py   risk-profile strategies (Strategy pattern)
                     stockfolio/portfolio.py    allocation, portfolio return, comparison, scenario
        |
Data layer           stockfolio/data_loader.py  StockRepository reads the committed CSV snapshot
                     scripts/fetch_data.py      offline ETL: yfinance -> clean -> data/*.csv
```

The web app never calls Yahoo Finance at runtime. It reads a committed, cleaned snapshot so results are reproducible and the app works offline. `scripts/fetch_data.py` regenerates the snapshot.

No module calls an AI API. Every number comes from deterministic code.

## 2. Data files (`data/`)

| File | Format |
|---|---|
| `data/prices.csv` | Wide CSV. First column `Date` (YYYY-MM-DD, ascending, unique). Then one column per ticker in `config.UNIVERSE` order, holding the **adjusted close** as a float. No blanks. |
| `data/stocks.csv` | Columns `ticker,company_name,sector,industry,sector_source`. One row per ticker, same order as `config.UNIVERSE`. `sector_source` is `yfinance Ticker.info['sector']` unless a documented fallback was needed. |
| `data/metadata.json` | Keys: `source`, `source_url`, `library`, `library_version`, `price_field` (`"Adj Close"`), `requested_start`, `requested_end_exclusive`, `start_date`, `end_date`, `trading_days`, `tickers`, `sectors`, `fetched_at_utc`, `cleaning_steps` (list of strings), `cleaning_log` (dict of counts). |
| `data/raw/yfinance_raw.csv` | The untouched download in long format (`Date,Ticker,Open,High,Low,Close,Adj Close,Volume`) so the cleaning can be audited. |

## 3. Module APIs

### 3.1 `stockfolio/data_loader.py` (data layer)

```python
class StockRepository:  # implements models.StockDataSource
    def __init__(self, data_dir: Path | str = config.DATA_DIR): ...
    def load_prices(self) -> pd.DataFrame      # DatetimeIndex ascending, columns = tickers, floats
    def load_stocks(self) -> list[StockInfo]   # same order as price columns
    def dataset_info(self) -> DatasetInfo
```

Reads lazily and caches. Raises `models.DataError` with a clear message when a file is missing, a column is missing, the tickers in the two files disagree, a price is blank or not positive, dates are not ascending, or there are fewer than `config.MIN_TRADING_DAYS` rows. (Tests may pass a smaller dataset by subclassing or by a `min_trading_days` keyword argument.)

### 3.2 `stockfolio/validation.py` (domain)

```python
def parse_amount(raw: object) -> float        # raises ValidationError({"amount": msg})
def parse_profile(raw: object) -> str         # returns a key of config.RISK_PROFILES; raises ValidationError({"profile": msg})
def validate_inputs(amount_raw, profile_raw) -> ValidatedInput   # collects BOTH field errors before raising
```

Amount rules: `None` or blank/whitespace is "Enter an investment amount." Accept an optional leading `$` and thousands commas (`"$10,000.50"`). Reject anything else that is not a plain decimal number (letters, `1e5`, `nan`, `inf`, `--5`) with "Enter the amount as a number, for example 10000." Reject zero or negative with "The amount must be greater than $0." Reject below `MIN_AMOUNT` or above `MAX_AMOUNT` with a message naming the limit. Reject more than 2 decimal places with "Use at most two decimal places (cents)." Return a float.

Profile rules: case-insensitive and whitespace-trimmed match on the keys of `config.RISK_PROFILES`. Blank is "Choose a risk profile." Unknown is "Choose Conservative, Balanced, or Growth."

### 3.3 `stockfolio/analytics.py` (domain)

```python
def historical_return(prices: pd.Series) -> float      # (last - first) / first
def daily_returns(prices: pd.DataFrame | pd.Series)    # simple returns, pct_change().dropna()
def annualized_volatility(prices: pd.Series) -> float  # std(daily returns, ddof=1) * sqrt(252)
def max_drawdown(prices: pd.Series) -> float           # min(price / running_max - 1), <= 0
def analyze_stock(info: StockInfo, prices: pd.Series) -> StockMetrics
def analyze_universe(source: StockDataSource) -> list[StockMetrics]   # same order as source.load_stocks()
def portfolio_volatility(weights: dict[str, float], prices: pd.DataFrame) -> float
    # sqrt(w^T * Cov(daily returns) * w) * sqrt(252), using only the tickers in weights
```

Historical return is the required definition: (final adjusted close − initial adjusted close) / initial adjusted close, over the whole dataset period.

### 3.4 `stockfolio/strategies.py` (domain, Strategy pattern)

```python
PROFILES: dict[str, RiskProfile]          # built from config.RISK_PROFILES plus summary/description text

class RiskStrategy(ABC):
    profile: RiskProfile
    def score(self, metrics: list[StockMetrics]) -> list[ScoredStock]     # sorted best first
    def select(self, scored: list[ScoredStock]) -> list[ScoredStock]      # exactly PORTFOLIO_SIZE
    @abstractmethod
    def raw_weights(self, selected: list[ScoredStock]) -> dict[str, float]
    def weights(self, selected: list[ScoredStock]) -> dict[str, float]    # bounded + rounded, sums to 1.0
    def explain_holding(self, stock: ScoredStock, weight: float, universe_size: int) -> str
    def explain_profile(self) -> list[str]

class ConservativeStrategy(RiskStrategy): ...
class BalancedStrategy(RiskStrategy): ...
class GrowthStrategy(RiskStrategy): ...

def get_strategy(profile_key: str) -> RiskStrategy    # factory / registry; raises ValidationError on unknown key
```

#### Scoring (all profiles)

1. Over the full analyzed universe (20 stocks), compute percentile ranks in [0, 1]: `rank_pct = (rank - 1) / (n - 1)` where rank 1 is the lowest value and ties take the average rank. `return_rank` ranks historical return (higher return, higher rank). `volatility_rank` ranks annualized volatility (higher volatility, higher rank).
2. `score = alpha * return_rank - (1 - alpha) * |volatility_rank - tau|`.
   - tau is the profile's `target_risk`: the volatility rank the investor is comfortable with. Conservative 0.0 (the calmest stocks), Balanced 0.5 (middle of the pack), Growth 1.0 (the most dynamic stocks).
   - alpha is the profile's `return_appetite`: how much past return counts against distance from the target risk. Conservative 0.30, Balanced 0.50, Growth 0.65.
   - For Conservative (tau = 0) this reduces to `alpha * return_rank - (1 - alpha) * volatility_rank`.
   - Rationale: in the one-year window, several high-volatility stocks lost money while calm stocks gained, so a score that only penalizes volatility gives every profile nearly the same stocks, and Growth can end up calmer than Conservative. Matching each stock's risk to the profile's risk target keeps the profiles distinct and ordered by risk, while the return term and the eligibility rule stop Growth from buying losers just because they are volatile. alpha and tau were calibrated on this dataset so that estimated portfolio volatility rises from Conservative to Balanced to Growth.
3. `eligible = historical_return > 0`.
4. Sort by score descending; ties broken by lower volatility, then ticker alphabetically. `score_rank` is the 1-based position in that order.

#### Selection (all profiles)

1. Walk the eligible stocks in score order. Take a stock when its sector has fewer than `MAX_PER_SECTOR` (1) picks. Stop at `PORTFOLIO_SIZE` (4).
2. If fewer than 4 were picked, continue through the ineligible stocks in score order with the same sector rule.
3. If still fewer than 4 (fewer than 4 sectors exist), allow a second stock per sector as long as the final portfolio still spans at least `MIN_SECTORS` (3).
4. If that is impossible, raise `StrategyError`.

Result: 4 stocks, normally 4 different sectors, never fewer than 3.

#### Weighting (profile-specific)

| Profile | Raw weight for each selected stock | Idea |
|---|---|---|
| Conservative | `1 / volatility` | Calmer stocks get more money (inverse-volatility). |
| Balanced | `(max(return, 0) + RETURN_FLOOR) / volatility` | Money follows return earned per unit of risk. |
| Growth | `max(return, 0) + RETURN_FLOOR` | Money follows past return (momentum tilt). |

Then for every profile:

1. Normalize raw weights to sum to 1.
2. Bound to [`MIN_WEIGHT`, `MAX_WEIGHT`] = [10%, 40%] by iterative capping: in each pass, fix the side (cap or floor) with the larger violation, pin those weights at the bound, and rescale the remaining free weights proportionally to their raw values so the total stays 1; repeat until nothing violates a bound. The result is the unique bounded split in which unpinned weights stay proportional to their raw weights.
3. Round to `WEIGHT_DECIMALS` (4) decimal places with the largest-remainder method so the rounded weights sum to exactly 1.0000.

The bounding and rounding helpers live in `portfolio.py` (`bound_weights`, `round_weights`) and the strategy calls them.

#### Explanations

`explain_holding` returns 2–3 plain-English sentences, for example: "Ranked #2 of 20 for the Conservative score. Volatility of 15.2% is among the lowest in the universe, and the stock returned +12.4%. It is the top-scoring Consumer Defensive stock, so it adds that sector. It receives 31.5% because Conservative weighting gives calmer stocks more money."

`explain_profile` returns 3–4 sentences: what the profile means for a beginner, its alpha and what that does to the score, its weighting rule, and the sector rule.

### 3.5 `stockfolio/portfolio.py` (domain)

```python
def bound_weights(raw: dict[str, float], min_w=MIN_WEIGHT, max_w=MAX_WEIGHT) -> dict[str, float]
def round_weights(weights: dict[str, float], decimals=WEIGHT_DECIMALS) -> dict[str, float]  # sums to exactly 1
def allocate_dollars(amount: float, weights: dict[str, float]) -> dict[str, float]
    # integer cents with largest remainder; values sum to exactly round(amount, 2)
def portfolio_return(weights: dict[str, float], returns: dict[str, float]) -> float  # sum(w_i * r_i)
def final_value(amount: float, portfolio_ret: float) -> float                        # amount * (1 + r)
def equal_weight_comparison(amount, tickers, returns, label, description) -> Comparison
def decline_scenario(allocations: dict[str, float], decline=DECLINE_SCENARIO) -> DeclineScenario
    # per holding: loss = amount * decline; remaining = amount - loss. Totals are sums.
```

Money values returned by these functions are rounded to cents. Returns and weights are not rounded except by `round_weights`.

### 3.6 `stockfolio/service.py` (service layer, Facade)

```python
class PortfolioService:
    def __init__(self, source: StockDataSource | None = None)   # default StockRepository()
    def dataset_info(self) -> DatasetInfo
    def profiles(self) -> list[RiskProfile]
    def stock_analysis(self) -> list[StockMetrics]              # cached; same order as source.load_stocks()
    def price_history(self, points: int = 52) -> dict[str, list[float]]   # evenly sampled adjusted closes per ticker, for sparklines
    def suggest(self, amount_raw: object, profile_raw: object) -> PortfolioSuggestion
```

`suggest` flow: `validate_inputs` -> `stock_analysis` -> `get_strategy` -> `score` -> `select` -> `weights` -> `allocate_dollars` -> `portfolio_return` / `final_value` -> `portfolio_volatility` -> two `equal_weight_comparison`s (same four stocks at 25% each; all universe stocks at equal weight) -> `decline_scenario` -> explanations -> `PortfolioSuggestion`. It raises `ValidationError` for bad input and never returns a partial result.

`weighted_avg_volatility` is `sum(w_i * volatility_i)`. Comparing it with `portfolio_volatility` shows the diversification benefit.

### 3.7 `stockfolio/web/` (presentation layer)

```python
def create_app(service: PortfolioService | None = None) -> Flask
```

| Route | Purpose |
|---|---|
| `GET /` | Input form, risk profile cards, and the stock-analysis table for all stocks. |
| `GET /portfolio?amount=&profile=` | Validates, then renders the suggestion. Invalid input re-renders the form with field errors (HTTP 400), keeping what the user typed. |
| `GET /methodology` | Data source, period, cleaning, formulas, strategy and profile definitions, limitations, ethics. |
| `GET /api/stocks` | JSON: dataset info plus a list of StockMetrics. |
| `GET /api/profiles` | JSON: the three RiskProfiles. |
| `GET /api/portfolio?amount=&profile=` | JSON PortfolioSuggestion (`to_dict()`), or HTTP 400 `{"errors": {...}}`. |
| `GET /healthz` | `{"status": "ok"}` |

Entry point: `app.py` at the repo root exposes `app = create_app()` for `flask --app app run` and `gunicorn app:app`. Default local port: **8742**.

## 4. Tests

`pytest` from the repo root runs everything in `tests/`. `tests/conftest.py` provides `FakeRepository` (small, hand-checkable dataset) and fixtures, so domain and web tests do not depend on the real snapshot. Tests that need the real snapshot use the `real_repo` fixture.
