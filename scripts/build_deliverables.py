"""Build the report DOCX and the 10-slide PowerPoint from the committed text.

    .venv/bin/python -m scripts.build_deliverables
"""

from __future__ import annotations

import sys
from pathlib import Path

from docx import Document
from docx.shared import Pt
from pptx import Presentation
from pptx.dml.color import RGBColor as PptRGB
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Inches as PInches, Pt as PPt

ROOT = Path(__file__).resolve().parent.parent
REPORT_MD = ROOT / "docs" / "report" / "final-report.md"
REPORT_DOCX = ROOT / "docs" / "report" / "final-report.docx"
SLIDES_PPTX = ROOT / "docs" / "presentation" / "Stockfolio-Presentation.pptx"

TEAL = PptRGB(0x1F, 0x6F, 0x6A)
INK = PptRGB(0x1C, 0x24, 0x30)
MUTED = PptRGB(0x3D, 0x4A, 0x57)
PAPER = PptRGB(0xF7, 0xF8, 0xF6)
WHITE = PptRGB(0xFF, 0xFF, 0xFF)


def build_docx() -> None:
    document = Document()
    style = document.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)
    for line in REPORT_MD.read_text().splitlines():
        if line.startswith("# "):
            document.add_heading(line[2:], level=0)
        elif line.startswith("## "):
            document.add_heading(line[3:], level=1)
        elif line.startswith("- "):
            document.add_paragraph(line[2:], style="List Bullet")
        elif line.startswith("score =") or line.startswith("Historical return ="):
            paragraph = document.add_paragraph(line)
            paragraph.runs[0].italic = True
        elif line.strip():
            document.add_paragraph(line)
    note = document.add_paragraph("Architecture diagram: docs/report/architecture.svg")
    note.runs[0].italic = True
    document.save(REPORT_DOCX)


def _rect(slide, x, y, w, h, color):
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, x, y, w, h)
    shape.fill.solid()
    shape.fill.fore_color.rgb = color
    shape.line.fill.background()
    return shape


def _text(slide, text, x, y, w, h, size, color, bold=False, align=PP_ALIGN.LEFT):
    box = slide.shapes.add_textbox(x, y, w, h)
    frame = box.text_frame
    frame.word_wrap = True
    paragraph = frame.paragraphs[0]
    paragraph.alignment = align
    run = paragraph.add_run()
    run.text = text
    run.font.size = PPt(size)
    run.font.color.rgb = color
    run.font.bold = bold
    run.font.name = "Calibri"
    return box


def _bullets(slide, items, x, y, w, h, size=20):
    box = slide.shapes.add_textbox(x, y, w, h)
    frame = box.text_frame
    frame.word_wrap = True
    for index, item in enumerate(items):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.alignment = PP_ALIGN.LEFT
        paragraph.space_after = PPt(10)
        run = paragraph.add_run()
        run.text = item
        run.font.size = PPt(size)
        run.font.color.rgb = INK
        run.font.name = "Calibri"
    return box


def build_pptx() -> None:
    presentation = Presentation()
    presentation.slide_width = PInches(13.333)
    presentation.slide_height = PInches(7.5)
    blank = presentation.slide_layouts[6]
    width = presentation.slide_width
    height = presentation.slide_height

    slides = [
        (
            "Stockfolio",
            "An educational stock portfolio suggestion engine",
            [
                "Amount in, risk profile in, four stocks out.",
                "Historical illustration only. No trades. No promised return.",
                "Team: William Nguyen, Amy Wong, Bryce Brewster, and Joshua Bemowski.",
            ],
        ),
        (
            "The problem",
            "First-time investors need a worked example, not a stock tip",
            [
                "A literacy organization wants beginners to see return, risk, and diversification together.",
                "The user knows a dollar amount and a comfort level. They do not know the vocabulary yet.",
                "Success: they can explain the suggestion, the equal-weight comparison, and a 10% drop.",
            ],
        ),
        (
            "How the application works",
            "One form. One past year. One explanation.",
            [
                "Enter an amount and choose Conservative, Balanced, or Growth.",
                "The engine scores 20 stocks, picks 4 from at least 3 sectors, and allocates 100%.",
                "The page shows percentages, dollars, why each stock was picked, an equal-weight comparison, and a 10% decline.",
                "Invalid input (blank, negative, non-numeric, unknown profile) is rejected on the form.",
            ],
        ),
        (
            "Requirements and system model",
            "What goes in, what must come out",
            [
                "Inputs: investment amount and one of three risk profiles. No login.",
                "Data: 20 stocks, 9 sectors, 251 trading days, adjusted closes from Yahoo Finance via yfinance.",
                "Required math: historical return = (final − initial) / initial. Portfolio return = weighted sum.",
                "Output: 4 stocks, ≥ 3 sectors, 100% allocated, reasons, equal-weight comparison, 10% scenario.",
            ],
        ),
        (
            "Architecture and modules",
            "A layered monolith. The page never opens a CSV.",
            [
                "Presentation (Flask): GET /, /portfolio, /methodology, /api/stocks, /api/profiles, /api/portfolio.",
                "PortfolioService facade: validate → analyze → strategy → dollars, benchmarks, scenario.",
                "Domain modules: validation, analytics, strategies, portfolio math.",
                "Data: StockRepository reads the committed snapshot. fetch_data.py talks to yfinance offline only.",
            ],
        ),
        (
            "Suggestion strategy",
            "One pipeline. Three risk targets.",
            [
                "Score = α × return rank − (1 − α) × |volatility rank − τ|.",
                "Conservative τ 0.00, α 0.30, weights ∝ 1/volatility. Balanced τ 0.50, α 0.50, return per unit of risk. Growth τ 1.00, α 0.65, weights ∝ return.",
                "Take positive-return stocks first, at most one per sector, four stocks, weights 10–40% summing to 100%.",
                "On $10,000: Conservative +30.44%, Balanced +33.77%, Growth +35.22%. Volatility rises in that order.",
            ],
        ),
        (
            "One design decision",
            "Strategy pattern, plus a frozen data snapshot",
            [
                "RiskStrategy holds scoring, the sector rule, and the explanation shape. Three subclasses change only weights and wording.",
                "The service stays a coordinator. A new profile is a class plus a config row, not a new branch in the web layer.",
                "Cost: more types than a dict of functions. We accepted that so the shared pipeline and the varying policy stay obvious.",
                "The site reads committed CSVs. Yahoo is used only to refresh the snapshot, so a graded run is reproducible.",
            ],
        ),
        (
            "Testing",
            "604 tests passed. Six categories.",
            [
                "Input validation (92) and HTTP 400 for blank, negative, and non-numeric amounts.",
                "Calculation tests (46 analytics, 121 portfolio) against hand-computed fake prices.",
                "Strategy tests (87) for the score, four stocks, three sectors, and weight bounds.",
                "Data (53), service (81), and web/API (124), including a real-snapshot regression of the three published portfolios.",
                "A spreadsheet recomputes the $10,000 case with formulas. See docs/verification.",
            ],
        ),
        (
            "What $10,000 illustrated, and the limits",
            "28 Nov 2025 – 27 Nov 2026. Not a forecast.",
            [
                "Conservative: DUK, KO, JNJ, CVX. Balanced: JNJ, XOM, AAPL, WMT. Growth: XOM, KO, LLY, AAPL.",
                "Equal-weight of all 20 returned +14.33%. A 10% drop in every selected stock leaves $9,000.",
                "Limits: one year, a hand-picked large-cap list, no fees or taxes, not personal advice.",
                "Diversification lowered volatility versus the average stock. It did not soften the uniform 10% drop.",
            ],
        ),
        (
            "Before you submit",
            "The repository is the submission. The Loom link still has to be pasted in.",
            [
                "README: setup, data source, features, report, slides, and a line for the one-minute Loom URL.",
                "Report: docs/report. Slides: docs/presentation. Tests and the workbook: docs/verification.",
                "Screenshots: docs/screenshots. AI disclosure: docs/AI_USE.md.",
                "Team names are on the title slide and in the report. Paste the Loom URL into README.md.",
            ],
        ),
    ]

    for title, subtitle, bullets in slides:
        slide = presentation.slides.add_slide(blank)
        _rect(slide, Emu(0), Emu(0), width, height, PAPER)
        _rect(slide, Emu(0), Emu(0), PInches(0.16), height, TEAL)
        _text(slide, title, PInches(0.55), PInches(0.38), PInches(12.2), PInches(0.8), 36, INK, bold=True)
        _text(slide, subtitle, PInches(0.55), PInches(1.2), PInches(12.2), PInches(0.5), 20, TEAL, bold=True)
        _bullets(slide, bullets, PInches(0.55), PInches(2.0), PInches(12.2), PInches(4.8), 22)

    if len(presentation.slides) > 10:
        raise SystemExit("Presentation has more than 10 slides")
    SLIDES_PPTX.parent.mkdir(parents=True, exist_ok=True)
    presentation.save(SLIDES_PPTX)


def main() -> None:
    build_docx()
    build_pptx()
    print(f"Wrote {REPORT_DOCX.relative_to(ROOT)}")
    print(f"Wrote {SLIDES_PPTX.relative_to(ROOT)}")


if __name__ == "__main__":
    sys.exit(main())
