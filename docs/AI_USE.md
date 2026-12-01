# AI-use disclosure

AI tools assisted the development of Stockfolio. They did not run inside the application.

## What was assisted

- The module split, Python implementation, templates, and tests.
- Wording of the report, the slides, and this disclosure.
- Review of the first strategy against the real price snapshot. That review showed Growth was not riskier than Conservative, and the score was changed. The change is described in the report.

## What was not assisted at runtime

The running site does not call an AI API. Stock selection, weights, portfolio return, the equal-weight comparison, the 10% scenario, and the explanation sentences are deterministic Python over the committed CSV snapshot. `PortfolioService.suggest` has no network call.

## Tools

- Cursor cloud agents. The first implementation pass used a Claude model. The finishing pass (report, slides, verification workbook, strategy wording, and requirements check) used Grok in Cursor.
- Claude (claude.ai) for a final check of the report and slides against the assignment brief. It added the architecture figure to the Word and PDF report, the acceptance-criteria test table, and the equal-weight figures for every profile, rebuilt the deck as eight slides (two per presenter), and drafted the speaker scripts. Its numbers were re-computed from `data/prices.csv`, and the group edited the scripts before presenting.
- No other AI product is called from the code.

The group is responsible for the result. Read the strategy in `stockfolio/strategies.py` and the numbers in `docs/verification` before presenting them.
