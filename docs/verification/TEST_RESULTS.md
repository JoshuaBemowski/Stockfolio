# Test results and calculation verification

Recorded after the strategy, data, and web layers were integrated. Re-run both commands from the repository root to reproduce them.

## Automated tests

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pytest -q
```

Latest run: **604 passed in 3.65s**. The raw pytest output is `pytest-output.txt` in this folder.

| File | Tests | What they lock down |
|---|---:|---|
| `tests/test_validation.py` | 92 | Blank, negative, zero, non-numeric, and out-of-range amounts; unknown and blank risk profiles; both errors reported together |
| `tests/test_analytics.py` | 46 | Historical return, daily returns, volatility, max drawdown, portfolio volatility |
| `tests/test_strategies.py` | 87 | Score formula, eligibility, four stocks, sector cap, weight bounds, profile differences |
| `tests/test_portfolio.py` | 121 | Weight caps, rounding to 100%, cent allocations, equal-weight comparison, 10% decline |
| `tests/test_service.py` | 81 | End-to-end suggestion on the fake dataset and the real snapshot |
| `tests/test_data_loader.py` | 53 | Cleaning steps and the committed snapshot (20 stocks, 9 sectors, 251 days) |
| `tests/test_web.py` | 124 | Pages, invalid-input HTTP 400, JSON API, escaping, the comparison card, the chart |

Domain tests use a small fake price history with hand-computed expected returns, so they do not depend on Yahoo. A separate group in `tests/test_service.py` loads `data/prices.csv` and checks the three published portfolios.

## Worked example, $10,000

`calculation_verification.xlsx` stores the first and last adjusted close of each stock and computes historical return with the spreadsheet formula `(last − first) / first`. Each profile sheet looks up those returns and computes dollars, contribution, estimated final value, the equal-weight return, and the 10% decline with formulas. `scripts/verify_calculations.py` rebuilds the workbook and refuses to write it if those formulas disagree with the application.

| Profile | Holdings | Portfolio return | Estimated final value | Portfolio volatility | Equal-weight return of the same 4 | 10% decline |
|---|---|---:|---:|---:|---:|---|
| Conservative | KO 26.49% ($2,649), DUK 29.84% ($2,984), JNJ 23.41% ($2,341), CVX 20.26% ($2,026) | +30.44% | $13,043.98 | 13.49% | +32.14% | loss $1,000, remaining $9,000 |
| Balanced | XOM 29.20% ($2,920), AAPL 22.49% ($2,249), WMT 16.20% ($1,620), JNJ 32.11% ($3,211) | +33.77% | $13,377.46 | 14.33% | +32.08% | loss $1,000, remaining $9,000 |
| Growth | XOM 30.20% ($3,020), LLY 22.03% ($2,203), KO 26.61% ($2,661), AAPL 21.16% ($2,116) | +35.22% | $13,522.11 | 14.93% | +34.47% | loss $1,000, remaining $9,000 |

Weights sum to 100.00% and dollars sum to $10,000.00 on every row. An equal split of all 20 stocks returned +14.33%, or $11,433.07. Conservative's portfolio volatility (13.49%) is below the weighted average volatility of its four stocks (20.19%), which is the diversification effect the page explains.

One stock-level check, Coca-Cola, from `data/prices.csv`: first adjusted close 71.2265 on 2025-11-28, last 97.4000 on 2026-11-27.

Historical return = (97.4000 − 71.2265) / 71.2265 = 0.367467 = +36.75%.

The same identity is asserted for all 20 tickers by the verification script and by `tests/test_data_loader.py`.
