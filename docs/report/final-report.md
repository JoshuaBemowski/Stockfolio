# Stockfolio: an educational stock portfolio suggestion engine

**Course final project.** Add each group member's name here before the in-class presentation. Prepared from the Seaphant GitHub account.

Stockfolio is a small website for a first-time investor. The visitor enters a dollar amount, picks Conservative, Balanced, or Growth, and sees four stocks, a reason for each, and what that mix did over the past year. It does not place trades or promise a future return.

## 1. Problem and target users

A financial-literacy organization wants beginners to see how a portfolio is built before they invest. Our user can name an amount and how much up-and-down movement they can stand. They should not need words like volatility until the page explains them.

The useful result is a short example, not a stock tip: four familiar companies, a reason for each, dollars beside each percentage, a comparison with splitting the money equally, and a 10% drop. Afterward the visitor should be able to say that, in this example, more risk went with a higher past return, and that several sectors did not soften a loss that hit every stock by the same amount.

## 2. Project objective and requirements

The objective is a working educational application. Inputs are an investment amount and one risk profile. The engine uses about one year of prices and a diversification rule. It must compute historical return, show the sector from the data source, and compute portfolio return as the weighted sum of the stock returns.

Invalid amounts (blank, negative, non-numeric) and a missing or unknown profile must be rejected. The suggestion must hold four stocks from at least three sectors, allocate 100% of the money, show percentages and dollars, explain the picks and the profile, compare an equal-weight portfolio, and show the loss and remaining value after a 10% decline in every selected stock. No login. While it runs, the app must not call an AI service to pick stocks or write the recommendation.

## 3. Project scope and assumptions

The universe is 20 large U.S. companies, chosen by hand across nine sectors so a beginner recognizes the names. The window is 251 trading days, 28 November 2025 through 27 November 2026. Bonds, funds, and names outside the list are out of scope. "Estimated final value" means what these weights would have produced over that past window. It is not a forecast.

Adjusted closes include dividends and splits. Fees and taxes are ignored, and dollars round to the cent. Volatility is the annualized sample standard deviation of daily returns. The profile settings were tuned so these three portfolios come out in risk order on this window only.

## 4. Data source and historical period

Prices and company profiles come from Yahoo Finance through yfinance 1.8.0, so the adjusted close and the sector come from one place. The download asks for 28 November 2025 through 28 November 2026. yfinance treats the end date as exclusive, so the last row is 27 November 2026, and all 251 dates were kept.

We use Adjusted Close because a dividend makes the raw price fall even though the shareholder received the cash. Eighteen stocks paid dividends in the window; Amazon and Tesla paid none. Sector and industry text comes from `yfinance.Ticker(t).info`, with no fallback. The stock table is in `docs/DATA.md`.

`scripts/fetch_data.py` cleans offline and writes the CSVs the site actually reads. It does not call Yahoo during a page view. In this snapshot every repair count is zero, and one move was flagged and kept: NVIDIA rose 31.48% on 23 November 2026. Details are in `docs/DATA.md`. A later download can differ slightly, because Yahoo revises adjusted closes.

## 5. Stock-analysis calculations

Historical return is (final adjusted close − initial adjusted close) / initial adjusted close. Coca-Cola goes from 71.2265 to 97.4000, which is +36.75%. The same identity is shown for all 20 names, with company, sector, start and end prices, volatility, and the worst peak-to-trough drop.

Volatility and drawdown are extra. They show that risk is not the same number as return. Portfolio return is the weighted sum of the four historical returns. Estimated final value is the amount times one plus that return, in cents. The equal-weight comparison uses the same formula with equal weights. The 10% case does not use past returns: each holding loses 10% of its dollars, and the portfolio loss is the sum.

## 6. Portfolio-suggestion strategy

Each stock receives a return rank and a volatility rank from 0 to 1 across the 20 names. Each profile has a target risk, tau, and a return appetite, alpha:

score = alpha × return rank − (1 − alpha) × |volatility rank − tau|

Conservative uses tau 0.00 and alpha 0.30, so the calmest stocks are preferred. Balanced uses tau 0.50 and alpha 0.50. Growth uses tau 1.00 and alpha 0.65, so past return counts more, while a jumpier stock still beats a calmer stock with the same return. Positive-return stocks come first. The builder then takes the best stock from a sector it does not yet hold, until it has four. Weights stay between 10% and 40% and sum to 100%. Conservative weights follow 1 / volatility, Balanced follows return per unit of volatility, and Growth follows past return.

Simply buying the four highest returns would ignore sectors and make every profile the same list. A score that only punishes volatility also failed this year: jumpy stocks had often lost money, so Growth looked like Conservative. The risk target separates them. We checked the constants on this snapshot so volatility rises from Conservative to Balanced to Growth. The methodology page says that order was calibrated here, not discovered as a market law.

For $10,000:

- Conservative: Duke Energy 29.84%, Coca-Cola 26.49%, Johnson & Johnson 23.41%, Chevron 20.26%. Return +30.44% ($13,043.98), volatility 13.49%.
- Balanced: Johnson & Johnson 32.11%, ExxonMobil 29.20%, Apple 22.49%, Walmart 16.20%. Return +33.77% ($13,377.46), volatility 14.33%.
- Growth: ExxonMobil 30.20%, Coca-Cola 26.61%, Eli Lilly 22.03%, Apple 21.16%. Return +35.22% ($13,522.11), volatility 14.93%.

Each list covers four sectors. Growth still includes Coca-Cola, and the page explains why a strong return can outweigh the volatility target. An equal split of those four returned +34.47%, against +14.33% ($11,433.07) for an equal split of all 20. Most of that gap is which stocks were chosen, not a promise about next year. Portfolio volatility is also below the average volatility of the four stocks (20.19%, 24.79%, 26.44%), because they do not move together.

## 7. Architecture and application design

Stockfolio is a layered monolith. One Python process serves the pages and does the math. The workflow is short, there are no accounts, and the data fits in memory, so a separate service or database would add failures without helping a grader. The site and the math ship together. In return, each layer can be tested, and tests can substitute a fake dataset.

The diagram is `docs/report/architecture.svg`. Six modules:

1. **Data** (`scripts/fetch_data.py`, `StockRepository`) downloads, cleans, and loads prices and sectors, and it refuses a broken or short snapshot.
2. **Validation** accepts an amount and a profile, or returns one message per bad field.
3. **Analytics** computes return, volatility, drawdown, and portfolio volatility.
4. **Strategies** scores, selects, weights, and explains. Pages never branch on the profile name.
5. **Portfolio math** caps weights, splits cents, builds both equal-weight comparisons, and applies the 10% decline.
6. **Presentation** is Flask routes, templates, and the chart. It calls `PortfolioService` only.

`GET /portfolio` calls `suggest`, which validates, reuses the cached analysis, asks the strategy to score and select, then asks the portfolio module for dollars, benchmarks, and the scenario. Home, methodology, and `/api/stocks`, `/api/profiles`, and `/api/portfolio` use the same service, so the page and the JSON agree. `GET /healthz` reports that the process is up.

We used the Strategy pattern. `RiskStrategy` holds scoring, the one-stock-per-sector rule, and the shape of the explanations. Three subclasses change the weight rule and the wording, and they read alpha and tau from `config.py`. `get_strategy` picks the class. We preferred this to `if profile == "growth"` inside the service: the service stays a coordinator, each profile has its own tests, and another profile would be a new class plus a config row. The cost is extra types, and a dict of functions would have been shorter. We set that aside because Strategy puts the shared pipeline and the varying policy in obvious places. The web layer never contains a profile formula.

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

The suite is 604 tests, all passing: 92 validation, 46 analytics, 87 strategies, 121 portfolio math, 81 service, 53 data, and 124 web and API. Most use an eight-stock fake history with hand-computed returns, so a Yahoo change cannot silently retune them. A smaller group loads the real snapshot and checks the three portfolios in section 6, including the volatility order.

`docs/verification/calculation_verification.xlsx` stores the first and last adjusted closes and computes return, contribution, final value, equal weight, and the 10% loss with spreadsheet formulas. `scripts/verify_calculations.py` rebuilds that file and stops if it disagrees with the service. Those are the $10,000 figures above. HTTP tests cover each profile, invalid input, escaping, the comparison, and the chart. Screenshots are in `docs/screenshots`.

## 10. Project risks and responses

Yahoo revises adjusted closes, so a later download can disagree with this file. We commit the snapshot and the raw download, and the app never fetches on a page view.

This year favored energy and staples, so a high final value can look like proof the strategy works. Every page names the dates and calls the figure historical.

NVIDIA's 31% day moves its return and volatility. We flag it in `docs/DATA.md` and keep the row.

A beginner may treat the page as advice. There is no account, no trade button, a standing disclaimer, and a loss beside the gain.

The hand-picked list omits firms that failed. We say so, and we show the equal-weight result for all 20. yfinance is unofficial; we use it only to build the snapshot.

## 11. Ethical concerns and product limitations

A past return above 30% might tempt someone to move real savings. We cannot stop that. We can refuse a buy button, refuse to forecast, and show the equal-weight case and the loss beside the gain. The suggestion ignores age, debts, job, and other holdings. It is not tax advice, and fees would shrink the gain. Four sectors help when one company fails. They do nothing when every name falls 10%. A calm stock can still appear under Growth; these labels are ours, not a regulatory category. Nothing about the visitor is stored.

## 12. AI-assisted development

AI tools helped with the module split, the code, the tests, and the wording of this report and the slides. The first pass used a Cursor cloud agent on a Claude model. The finishing pass, including this report, the slides, the verification workbook, and the strategy wording, was done with Grok in Cursor. None of that runs inside the application. `suggest` is ordinary Python over the CSV. After the first version we compared the three profiles with the data, saw that Growth was not actually riskier, and changed the score. Generated code still had to be checked against the assignment.

## 13. Final reflection

The hard part was making Conservative and Growth differ in a year when the calm stocks were also the ones that rose. A risk target, shown side by side, does that: on this data a higher target went with a higher past return, and diversification cut portfolio volatility below the average of the holdings. The required path is in place, from documented data and checked inputs through the four-stock suggestion, the equal-weight comparison, and the 10% decline. Twenty familiar companies remain a biased sample.
