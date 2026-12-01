# Requirements check

Checked against the running app, the test suite (604 passed), and the files in this repository. Items the group still has to do by hand are marked **open**.

| Requirement | Evidence | Status |
|---|---|---|
| Runs from the documented data source | `data/prices.csv`, `docs/DATA.md`, app reads the snapshot and not Yahoo | Met |
| Amount and risk profile | `GET /portfolio?amount=10000&profile=growth` returns the Growth suggestion | Met |
| Invalid input | Blank, negative, zero, non-numeric, and missing profile return HTTP 400 with a message. Screenshot `docs/screenshots/04-invalid-input.png` | Met |
| Historical return | `(final − initial) / initial`, checked in tests and in `calculation_verification.xlsx` | Met |
| Sector from the data source | `data/stocks.csv`, source column `yfinance Ticker.info['sector']` | Met |
| Portfolio return | Weighted sum. Growth $10,000 → +35.22%, $13,522.11 | Met |
| Four stocks, at least three sectors | Conservative DUK/KO/JNJ/CVX, Balanced JNJ/XOM/AAPL/WMT, Growth XOM/KO/LLY/AAPL, each four sectors | Met |
| 100% allocated, percent and dollars | Weights sum to 1.0000 and dollars to the amount. Verified for $10,000 | Met |
| Why the stocks were selected, and how the profile mattered | Holding reasons and profile explanation on the results page | Met |
| Equal-weight comparison | Same four stocks and all 20, with return and final value | Met |
| 10% decline | $10,000 → loss $1,000.00, remaining $9,000.00, for every profile | Met |
| Strategy and limitations explained | Methodology page and report sections 6 and 11 | Met |
| No AI at runtime | No AI client in `stockfolio/`. Disclosure in `docs/AI_USE.md` | Met |
| Up to 20 stocks, at least 3 sectors, about one year, adjusted close | 20 stocks, 9 sectors, 251 days, Adj Close | Met |
| Report about 1,500–2,000 words with all 13 sections | `docs/report/final-report.md`, about 1,910 words of prose plus two tables | Met |
| Architecture diagram, pattern, 4–6 modules | Figure 1 in the report (Word, PDF, HTML), `docs/report/architecture.svg`, Strategy pattern, six modules | Met |
| Six to eight acceptance criteria, mapped to tests | Report section 8, the criterion-by-criterion table in section 9, and `docs/verification/TEST_RESULTS.md` | Met |
| At least four risks | Report section 10 lists five | Met |
| Slides, at most 10, covering architecture, modules, internal APIs, test categories | `docs/presentation/Stockfolio-Presentation.pptx` (8 slides, two per presenter): system model and architecture diagrams, module API table, strategy and Strategy-pattern diagram, acceptance-criteria categories with results and testing limitations; scripts in `speaker-scripts.md` | Met |
| Screenshots | `docs/screenshots/` | Met |
| Dataset or refresh instructions | `docs/DATA.md` and README | Met |
| Test cases and calculation verification | `tests/` and `docs/verification/` | Met |
| README contents required by the brief | `README.md`, with direct links to the report and slides | Met |
| Team-member names | README and report title: William Nguyen, Amy Wong, Bryce Brewster, Joshua Bemowski | Met |
| One-minute Loom URL in the README | Linked as "View demo" in `README.md` | Met |
| GitHub repository URL submitted on Canvas | This project is the source. Push it to the group repository if that remote is not this one. | **Open** if the group repo is not the remote this branch is pushed to. |

## What was exercised in the browser

Desktop and phone screenshots of the home page, a Balanced result, a Growth result on a narrow screen, the methodology page, and a rejected form (`amount=-50` and no profile). The Growth JSON API was requested directly and matched the report: XOM, LLY, KO, AAPL, final value $13,522.11, loss $1,000.
