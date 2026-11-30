"""Independent check of the required formulas, written as an Excel workbook.

The workbook stores first and last adjusted closes as values and computes historical
return, portfolio return, dollar allocations, and the 10% decline with spreadsheet
formulas. Python then evaluates the same formulas and compares them with
PortfolioService. Run from the repo root:

    .venv/bin/python -m scripts.verify_calculations
"""

from __future__ import annotations

import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from stockfolio.data_loader import StockRepository  # noqa: E402
from stockfolio.service import PortfolioService  # noqa: E402

OUT = ROOT / "docs" / "verification" / "calculation_verification.xlsx"
AMOUNT = 10000.0
PROFILES = ("conservative", "balanced", "growth")


def _money(value: float) -> float:
    return round(value + 0.0, 2)


def main() -> None:
    repo = StockRepository()
    prices = repo.load_prices()
    service = PortfolioService(repo)
    metrics = service.stock_analysis()
    first = prices.iloc[0]
    last = prices.iloc[-1]

    book = Workbook()
    prices_sheet = book.active
    prices_sheet.title = "Stock returns"
    headers = [
        "Ticker",
        "Company",
        "Sector",
        "First adjusted close",
        "Last adjusted close",
        "Historical return",
        "App return",
        "Difference",
    ]
    prices_sheet.append(headers)
    for cell in prices_sheet[1]:
        cell.font = Font(bold=True)

    for row, stock in enumerate(metrics, start=2):
        prices_sheet.cell(row, 1, stock.ticker)
        prices_sheet.cell(row, 2, stock.name)
        prices_sheet.cell(row, 3, stock.sector)
        prices_sheet.cell(row, 4, float(first[stock.ticker]))
        prices_sheet.cell(row, 5, float(last[stock.ticker]))
        prices_sheet.cell(row, 6, f"=(E{row}-D{row})/D{row}")
        prices_sheet.cell(row, 7, stock.historical_return)
        prices_sheet.cell(row, 8, f"=G{row}-F{row}")
        independent = (float(last[stock.ticker]) - float(first[stock.ticker])) / float(first[stock.ticker])
        if abs(independent - stock.historical_return) > 1e-12:
            raise SystemExit(f"{stock.ticker} return mismatch: {independent} vs {stock.historical_return}")

    last_stock_row = 1 + len(metrics)
    suggestions = {key: service.suggest(AMOUNT, key) for key in PROFILES}

    for key in PROFILES:
        suggestion = suggestions[key]
        sheet = book.create_sheet(key.capitalize())
        sheet["A1"] = "Investment amount"
        sheet["B1"] = AMOUNT
        sheet["A2"] = "Profile"
        sheet["B2"] = suggestion.profile.label
        sheet.append([])
        sheet.append(["Ticker", "Weight", "Dollars", "Historical return", "Contribution", "Est. value"])
        for cell in sheet[4]:
            cell.font = Font(bold=True)
        start = 5
        for offset, holding in enumerate(suggestion.holdings):
            row = start + offset
            sheet.cell(row, 1, holding.ticker)
            sheet.cell(row, 2, holding.weight)
            sheet.cell(row, 3, f"=ROUND($B$1*B{row},2)")
            sheet.cell(row, 4, f"=VLOOKUP(A{row},'Stock returns'!A:F,6,FALSE)")
            sheet.cell(row, 5, f"=B{row}*D{row}")
            sheet.cell(row, 6, f"=C{row}*(1+D{row})")
            lookup = (float(last[holding.ticker]) - float(first[holding.ticker])) / float(first[holding.ticker])
            if abs(lookup - holding.historical_return) > 1e-12:
                raise SystemExit(f"{key} {holding.ticker} holding return mismatch")
            if abs(_money(AMOUNT * holding.weight) - holding.amount) > 0.011:
                raise SystemExit(f"{key} {holding.ticker} dollars {holding.amount} vs weight*amount")
        end = start + len(suggestion.holdings) - 1
        total = end + 1
        sheet.cell(total, 1, "Total")
        sheet.cell(total, 2, f"=SUM(B{start}:B{end})")
        sheet.cell(total, 3, f"=SUM(C{start}:C{end})")
        sheet.cell(total, 5, f"=SUM(E{start}:E{end})")
        sheet.cell(total, 5).font = Font(bold=True)
        weight_sum = sum(h.weight for h in suggestion.holdings)
        dollar_sum = sum(h.amount for h in suggestion.holdings)
        weighted_return = sum(h.weight * h.historical_return for h in suggestion.holdings)
        if abs(weight_sum - 1) > 1e-9 or abs(dollar_sum - AMOUNT) > 0.001:
            raise SystemExit(f"{key} does not allocate 100%: weights {weight_sum} dollars {dollar_sum}")
        if abs(weighted_return - suggestion.portfolio_return) > 1e-12:
            raise SystemExit(f"{key} portfolio return mismatch")
        if abs(_money(AMOUNT * (1 + weighted_return)) - suggestion.final_value) > 0.001:
            raise SystemExit(f"{key} final value mismatch")
        equal = sum(h.historical_return for h in suggestion.holdings) / len(suggestion.holdings)
        if abs(equal - suggestion.equal_weight.portfolio_return) > 1e-12:
            raise SystemExit(f"{key} equal-weight mismatch")
        loss = suggestion.scenario.estimated_loss
        remaining = suggestion.scenario.remaining_value
        if abs(loss - _money(AMOUNT * 0.10)) > 0.001 or abs(remaining - _money(AMOUNT * 0.90)) > 0.001:
            raise SystemExit(f"{key} decline scenario mismatch: {loss} {remaining}")
        if len({h.sector for h in suggestion.holdings}) < 3 or len(suggestion.holdings) != 4:
            raise SystemExit(f"{key} does not have 4 stocks across 3 sectors")

        sheet.cell(total + 2, 1, "Portfolio return (sum of contributions)")
        sheet.cell(total + 2, 2, f"=E{total}")
        sheet.cell(total + 3, 1, "Estimated final value")
        sheet.cell(total + 3, 2, f"=ROUND($B$1*(1+B{total + 2}),2)")
        sheet.cell(total + 4, 1, "Equal-weight return of these 4")
        sheet.cell(total + 4, 2, f"=AVERAGE(D{start}:D{end})")
        sheet.cell(total + 5, 1, "10% decline loss")
        sheet.cell(total + 5, 2, "=ROUND($B$1*0.1,2)")
        sheet.cell(total + 6, 1, "10% decline remaining")
        sheet.cell(total + 6, 2, "=$B$1-B" + str(total + 5))

    checks = book.create_sheet("Checks", 0)
    checks["A1"] = "Check"
    checks["B1"] = "Result"
    checks["A1"].font = checks["B1"].font = Font(bold=True)
    checks["A2"] = "Every stock return equals (last − first) / first"
    checks["B2"] = f'=IF(MAX(ABS(\'Stock returns\'!H2:H{last_stock_row}))<0.0000000001,"PASS","FAIL")'
    row = 3
    for key in PROFILES:
        title = key.capitalize()
        checks.cell(row, 1, f"{title}: weights sum to 100%")
        checks.cell(row, 2, f'=IF(ABS({title}!B9-1)<0.0000001,"PASS","FAIL")')
        checks.cell(row + 1, 1, f"{title}: dollars sum to the investment")
        checks.cell(row + 1, 2, f'=IF(ABS({title}!C9-$B$1)<0.001,"PASS","FAIL")')
        row += 2
    checks["A9"] = "Investment used on each profile sheet"
    checks["B9"] = AMOUNT
    checks["A11"] = (
        "Open this file in Excel or LibreOffice. Column F on 'Stock returns' and the "
        "portfolio sheets are formulas. Column H must be about 0. The Checks sheet reads those formulas."
    )

    for sheet in book.worksheets:
        for column in range(1, 9):
            sheet.column_dimensions[get_column_letter(column)].width = 28 if column > 1 else 42

    OUT.parent.mkdir(parents=True, exist_ok=True)
    book.save(OUT)
    print(f"Wrote {OUT.relative_to(ROOT)}")
    for key, suggestion in suggestions.items():
        holdings = ", ".join(f"{h.ticker} {h.weight:.2%} ${h.amount:,.2f}" for h in suggestion.holdings)
        print(
            f"{key}: {holdings} | return {suggestion.portfolio_return:.6%} | "
            f"final ${suggestion.final_value:,.2f} | vol {suggestion.portfolio_volatility:.4%} | "
            f"equal4 {suggestion.equal_weight.portfolio_return:.6%} | "
            f"loss ${suggestion.scenario.estimated_loss:,.2f} remaining ${suggestion.scenario.remaining_value:,.2f}"
        )


if __name__ == "__main__":
    main()
