# Stockfolio: an educational stock portfolio suggestion engine

**Course final project.** Team: William Nguyen, Amy Wong, Bryce Brewster, and Joshua Bemowski.

Stockfolio is a small website for a first-time investor. The visitor enters a dollar amount, picks Conservative, Balanced, or Growth, and sees four stocks, a reason for each, and what that mix did over the past year. It does not place trades or promise a future return.

## 1. Problem and target users

A financial-literacy organization wants beginners to see how a portfolio is built before they invest. Our user can name an amount and how much up-and-down movement they can stand. They should not need words like volatility until the page explains them.

The useful result is a worked example, not a stock tip. Afterward the visitor should be able to say that, here, more risk went with a higher past return, and that several sectors did not soften a loss that hit every stock equally.

## 2. Project objective and requirements

The objective is a working educational application. Inputs are an investment amount and one risk profile. The engine uses about one year of prices and a diversification rule. It must compute historical return, show the sector from the data source, and compute portfolio return as the weighted sum of the stock returns.

Invalid amounts and profiles must be rejected. The suggestion must hold four stocks from at least three sectors, allocate 100% of the money with percentages and dollars, explain the picks and the profile, compare an equal-weight portfolio, and show a 10% decline. No login, and no AI service at runtime.

## 3. Project scope and assumptions

The universe is 20 large U.S. companies, chosen by hand across nine sectors so a beginner recognizes the names. The window is 251 trading days, 28 November 2025 through 27 November 2026. Bonds, funds, and names outside the list are out of scope. "Estimated final value" means what these weights would have produced over that past window. It is not a forecast.

Fees and taxes are ignored, and dollars round to the cent. Volatility is the annualized sample standard deviation of daily returns. The profile settings were tuned so these three portfolios come out in risk order on this window only.

## 4. Data source and historical period

Prices and company profiles come from Yahoo Finance through yfinance 1.8.0, so the adjusted close and the sector come from one place. The download asks for 28 November 2025 through 28 November 2026; yfinance treats the end date as exclusive, so the last row is 27 November 2026.

We use Adjusted Close because a dividend makes the raw price fall even though the shareholder received the cash. Eighteen stocks paid dividends in the window; Amazon and Tesla paid none. Sector labels come from `yfinance.Ticker(t).info['sector']`, recorded per row in `data/stocks.csv`.

`scripts/fetch_data.py` keeps the raw download and cleans it offline in ten steps: keep only Adjusted Close; confirm all 20 tickers are present; sort and drop duplicate dates; drop dates with no prices; forward-fill single-day gaps only; drop dates still missing a price; reject non-positive prices; flag daily moves beyond ±25%; round to four decimals; and require at least 240 trading days. In this snapshot steps 3 to 7 changed nothing, and one move was flagged and kept: NVIDIA rose 31.48% on 23 November 2026. Full counts are in `docs/DATA.md`.

## 5. Stock-analysis calculations

Historical return is (final adjusted close − initial adjusted close) / initial adjusted close. Coca-Cola goes from 71.2265 to 97.4000, which is +36.75%. The site shows this for all 20 names with company, sector, volatility, and drawdown.

Volatility and drawdown are extra; they show that risk is not return. Portfolio return is the weighted sum of the four historical returns. Estimated final value is the amount times one plus that return, in cents. The equal-weight comparison uses the same formula with equal weights. The 10% case does not use past returns: each holding loses 10% of its dollars, and the portfolio loss is the sum.

## 6. Portfolio-suggestion strategy

Each stock receives a return rank and a volatility rank from 0 to 1 across the 20 names. Each profile has a target risk, tau, and a return appetite, alpha:

score = alpha × return rank − (1 − alpha) × |volatility rank − tau|

Conservative uses tau 0.00 and alpha 0.30, so the calmest stocks are preferred. Balanced uses tau 0.50 and alpha 0.50. Growth uses tau 1.00 and alpha 0.65, so past return counts more. Positive-return stocks come first. The builder then takes the best stock from a sector it does not yet hold, until it has four. Weights stay between 10% and 40% and sum to 100%. Conservative weights follow 1 / volatility, Balanced follows return per unit of volatility, and Growth follows past return.

Simply buying the four highest returns would ignore sectors and make every profile the same list. A score that only punishes volatility also failed this year: jumpy stocks had often lost money, so Growth looked like Conservative. The risk target separates them. We checked the constants on this snapshot so volatility rises from Conservative to Balanced to Growth, and the methodology page says that order was calibrated here, not discovered as a market law.

For $10,000, compared with an equal split of the same four stocks:

| Profile | Holdings and weights | Suggested return (final value) | Equal-weight, same four | Volatility |
|---|---|---|---|---|
| Conservative | DUK 29.84%, KO 26.49%, JNJ 23.41%, CVX 20.26% | +30.44% ($13,043.98) | +32.14% ($13,213.92) | 13.49% |
| Balanced | JNJ 32.11%, XOM 29.20%, AAPL 22.49%, WMT 16.20% | +33.77% ($13,377.46) | +32.08% ($13,207.92) | 14.33% |
| Growth | XOM 30.20%, KO 26.61%, LLY 22.03%, AAPL 21.16% | +35.22% ($13,522.11) | +34.47% ($13,446.66) | 14.93% |

Each list covers four sectors. Balanced and Growth beat their equal splits. Conservative trails its equal split by 1.70 points because it gives the most weight to the calmest holding, Duke Energy (+10.15%), and less to Chevron (+45.70%): it gave up return to lower volatility, which is the trade that profile is meant to show. An equal split of all 20 stocks returned +14.33% ($11,433.07). Portfolio volatility is below the weighted average volatility of the four stocks (20.19%, 24.79%, 26.44%), because they do not move together.

## 7. Architecture and application design

Stockfolio is a layered monolith. One Python process serves the pages and does the math. The workflow is short, there are no accounts, and the data fits in memory, so a separate service or database would add failure points without helping a grader. Each layer can still be tested alone with a fake dataset.

![Figure 1. Stockfolio layered architecture](architecture.svg)

Six modules:

1. **Data** (`scripts/fetch_data.py`, `StockRepository`) downloads, cleans, and loads prices and sectors, and refuses a broken or short snapshot.
2. **Validation** (`validate_inputs`) accepts an amount and a profile, or returns one message per bad field.
3. **Analytics** (`historical_return`, `annualized_volatility`, `analyze_universe`) computes return, volatility, drawdown, and portfolio volatility.
4. **Strategies** (`get_strategy`, `RiskStrategy.score/select/weights`) scores, selects, weights, and explains. Pages never branch on the profile name.
5. **Portfolio math** (`allocate_dollars`, `portfolio_return`, `equal_weight_comparison`, `decline_scenario`) caps weights, splits cents, builds both comparisons, and applies the 10% decline.
6. **Presentation** is Flask routes, templates, and the chart. It calls `PortfolioService` only.

`GET /portfolio` calls `PortfolioService.suggest`, which validates, reuses the cached analysis, asks the strategy to score and select, then asks the portfolio module for dollars, benchmarks, and the scenario. The other pages and the JSON API use the same service, so they agree.

We used the Strategy pattern. `RiskStrategy` holds scoring, the one-stock-per-sector rule, and the shape of the explanations. Three subclasses change the weight rule and the wording, reading alpha and tau from `config.py`, and `get_strategy` picks the class. We preferred this to `if profile == "growth"` inside the service: the service stays a coordinator, each profile has its own tests, and another profile would be a new class plus a config row. The cost is extra types; a dict of functions would have been shorter. We accepted that because Strategy puts the shared pipeline and the varying policy in obvious places.

## 8. Acceptance criteria

1. The app starts from the committed snapshot and does not call Yahoo while serving a page.
2. A valid amount and profile produce a suggestion. Blank, negative, zero, and non-numeric amounts, and a missing or unknown profile, return a specific message and HTTP 400.
3. Every historical return equals (final − initial) / initial, and the sector shown is the stored Yahoo Finance label.
4. A suggestion has four stocks, at least three sectors, weights summing to 100%, and dollars summing to the amount.
5. The page shows ticker, company, sector, return, percentage, dollars, a reason, and how the profile changed the result.
6. The same four stocks are also shown at equal weight, beside an equal-weight result for all 20.
7. The 10% decline shows a loss of 10% of the amount and a remaining value of 90%.
8. The methodology page states the formulas, the meaning of each profile, and the limitations.

## 9. Testing and calculation verification

The suite is 604 tests, all passing: 92 validation, 46 analytics, 87 strategies, 121 portfolio math, 81 service, 53 data, and 124 web and API. Most use an eight-stock fake history with hand-computed returns, so a Yahoo change cannot silently retune them. A smaller group loads the real snapshot and checks the three portfolios in section 6.

How each acceptance criterion was tested:

| AC | Test category | How it was tested | Result |
|---|---|---|---|
| 1 | Data | `test_default_source_is_the_committed_snapshot`; snapshot tests in `test_data_loader.py`; `stockfolio/` never imports yfinance | Pass |
| 2 | Input validation | `test_validation.py` (92 cases); web tests assert HTTP 400 and the field message | Pass |
| 3 | Calculation | `test_analytics.py` on fake prices; workbook formulas for all 20 tickers; sector-source snapshot test | Pass |
| 4 | Portfolio rules | `test_strategies.py`, `test_portfolio.py`, `test_four_holdings_across_at_least_three_sectors` | Pass |
| 5 | Output | `test_web.py` page-content tests; screenshots in `docs/screenshots` | Pass |
| 6 | Comparison | `test_equal_weight_comparison*`, `test_portfolio_page_has_comparison_section` | Pass |
| 7 | Scenario | `test_decline_scenario`; workbook shows $1,000 loss and $9,000 remaining | Pass |
| 8 | Explanation | `test_methodology_page_explains_data_formulas_and_profiles` | Pass |

`docs/verification/calculation_verification.xlsx` stores the first and last adjusted closes and recomputes return, contribution, final value, equal weight, and the 10% loss with spreadsheet formulas. `scripts/verify_calculations.py` rebuilds that file and stops if it disagrees with the service.

Limits of the testing: the real-data checks cover one snapshot only, the risk ordering is a calibration check rather than a proof, and the interface was checked by screenshots in one browser rather than by automated cross-browser tests.

## 10. Project risks and responses

Yahoo revises adjusted closes, so a later download can disagree with this file. We commit the snapshot and the raw download, and the app never fetches on a page view.

This year favored energy and staples, so a high final value can look like proof the strategy works. Every page names the dates and calls the figure historical.

NVIDIA's 31% day moves its volatility. We flag it in `docs/DATA.md` and keep the row.

A beginner may treat the page as advice. There is no account, no trade button, a standing disclaimer, and a loss beside the gain.

The hand-picked list omits firms that failed. We say so, and we show the equal-weight result for all 20.

## 11. Ethical concerns and product limitations

A past return above 30% might tempt someone to move real savings. We refuse a buy button and a forecast, and show the loss beside the gain. The suggestion ignores age, debts, job, and other holdings. It is not tax advice, and fees would shrink the gain. Four sectors help when one company fails; they do nothing when every name falls 10%. These labels are ours, not a regulatory category. Nothing about the visitor is stored.

## 12. AI-assisted development

AI tools helped with the module split, the code, the tests, and the wording of this report and the slides. The first pass used a Cursor cloud agent on a Claude model. The finishing pass was done with Grok in Cursor, and a final requirements review of the report and slides used Claude. None of that runs inside the application: `suggest` is ordinary Python over the CSV. After the first version we compared the three profiles with the data, saw that Growth was not actually riskier, and changed the score. Generated code still had to be checked against the assignment.

## 13. Final reflection

The hard part was making Conservative and Growth differ in a year when the calm stocks also rose. A risk target does that: on this data a higher target went with a higher past return, and diversification cut portfolio volatility below the holdings' average. Every required feature is in place and tested. Twenty familiar companies remain a biased sample, and one year is a short window.
