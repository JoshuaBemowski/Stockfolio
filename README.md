# Stockfolio

An educational website that suggests a four-stock portfolio from an investment amount and a risk profile (Conservative, Balanced, or Growth). It uses one year of adjusted closing prices for 20 U.S. companies across nine sectors. It explains the picks, compares an equal-weight portfolio, and shows a hypothetical 10% decline.

This is a teaching tool. It does not place trades and it does not promise a return. No account is required. No AI service is called while the site is running.

**Team members:** William Nguyen, Amy Wong, Bryce Brewster, and Joshua Bemowski.

**One-minute Loom video:** [View demo](https://www.loom.com/share/375e04e426a44efe89b3d10e42156b75)


## Features

- Investment amount and risk profile, with clear errors for blank, negative, zero, and non-numeric amounts and for a missing profile.
- Stock analysis for all 20 names: ticker, company, sector, historical return, volatility, max drawdown, and a price sparkline.
- A four-stock suggestion in at least three sectors, with percentages and dollars that sum to the amount entered, and a plain-language reason for each stock.
- How the risk profile changed the score and the weights.
- Comparison with an equal-weight mix of the same four stocks and with an equal-weight mix of all 20.
- A 10% decline scenario: estimated loss and remaining value.
- A side-by-side comparison of the three profiles and a risk-versus-return chart.
- A methodology page with the formulas, the data period, and the limitations.
- A small JSON API: `/api/stocks`, `/api/profiles`, `/api/portfolio`.

## Run it locally

Python 3.12 or newer.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

Open http://127.0.0.1:8742 . The default profile on the form is Balanced and the sample amount is 10,000.

To refresh the price snapshot (this does call Yahoo Finance, and adjusted closes can change slightly):

```bash
.venv/bin/pip install -r requirements-tools.txt
.venv/bin/python -m scripts.fetch_data
```

The website itself reads only the files in `data/`.

## Tests

```bash
.venv/bin/pytest -q
```

The last recorded run is **604 passed**. Details, the spreadsheet check, and the command that rebuilds it are in [docs/verification/TEST_RESULTS.md](docs/verification/TEST_RESULTS.md).

## Data

Yahoo Finance via yfinance 1.8.0. Adjusted closes from 28 November 2025 through 27 November 2026 (251 trading days). Sectors come from the Yahoo company profile. Full notes: [docs/DATA.md](docs/DATA.md).

## Report, slides, and disclosure

- Final report: [PDF](docs/report/final-report.pdf) · [Word](docs/report/final-report.docx) · [Markdown](docs/report/final-report.md)
- Presentation slides (8 slides, two per presenter, about 6 minutes): [PDF](docs/presentation/Stockfolio-Presentation.pdf) · [PowerPoint](docs/presentation/Stockfolio-Presentation.pptx)
- Speaker scripts for all four presenters: [docs/presentation/speaker-scripts.md](docs/presentation/speaker-scripts.md) (also in the PowerPoint speaker notes)
- Architecture diagram: [docs/report/architecture.svg](docs/report/architecture.svg)
- Test results and calculation verification: [docs/verification/](docs/verification/)
- Screenshots: [docs/screenshots/](docs/screenshots/)
- AI-use disclosure: [docs/AI_USE.md](docs/AI_USE.md)
- Design notes: [docs/DESIGN.md](docs/DESIGN.md)

## Layout

| Path | Role |
|---|---|
| `app.py` | Process entry point |
| `stockfolio/web/` | Pages, chart, JSON API |
| `stockfolio/service.py` | Facade the pages call |
| `stockfolio/validation.py` | Amount and profile checks |
| `stockfolio/analytics.py` | Return, volatility, drawdown |
| `stockfolio/strategies.py` | Conservative, Balanced, Growth |
| `stockfolio/portfolio.py` | Weights, dollars, comparison, 10% scenario |
| `stockfolio/data_loader.py` | Reads the committed snapshot |
| `scripts/fetch_data.py` | Offline download and cleaning |
| `data/` | Prices, sectors, raw download, metadata |
| `tests/` | Automated tests |

## Dependencies

Runtime: Flask, pandas, numpy, gunicorn (`requirements.txt`).

Tools used to build the snapshot, the workbook, the report, and the slides: yfinance, openpyxl, python-docx, python-pptx (`requirements-tools.txt`). The running site does not need those. To rebuild the report and slides from `docs/report/final-report.md` and the slide definitions, run `.venv/bin/python -m scripts.build_deliverables` (the PDFs also need Google Chrome and LibreOffice).
