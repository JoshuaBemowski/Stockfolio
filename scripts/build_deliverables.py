"""Build the report (DOCX, HTML, PDF) and the 8-slide deck (PPTX, HTML, PDF).

    .venv/bin/pip install -r requirements-tools.txt
    .venv/bin/python -m scripts.build_deliverables

The Markdown report, the slide definitions below, and the speaker scripts in
docs/presentation/speaker-scripts.md (copied into the PowerPoint notes) are the sources. The PDFs
need Google Chrome (report) and LibreOffice (slides) on the PATH; if either is
missing, that PDF is skipped and a message is printed. The Word copy embeds the
architecture SVG as a PNG, which needs rsvg-convert (librsvg) or cairosvg.
"""

from __future__ import annotations

import html
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn as dqn
from docx.oxml import OxmlElement
from docx.shared import Inches, Pt, RGBColor
from pptx import Presentation
from pptx.dml.color import RGBColor as PptRGB
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches as PInches, Pt as PPt

ROOT = Path(__file__).resolve().parent.parent
REPORT_DIR = ROOT / "docs" / "report"
REPORT_MD = REPORT_DIR / "final-report.md"
REPORT_DOCX = REPORT_DIR / "final-report.docx"
REPORT_HTML = REPORT_DIR / "final-report.html"
REPORT_PDF = REPORT_DIR / "final-report.pdf"
ARCH_SVG = REPORT_DIR / "architecture.svg"
SLIDES_DIR = ROOT / "docs" / "presentation"
SLIDES_PPTX = SLIDES_DIR / "Stockfolio-Presentation.pptx"
SLIDES_HTML = SLIDES_DIR / "slides.html"
SLIDES_PDF = SLIDES_DIR / "Stockfolio-Presentation.pdf"
SCRIPTS_MD = SLIDES_DIR / "speaker-scripts.md"

TEAL = PptRGB(0x1F, 0x6F, 0x6A)
TEAL_SOFT = PptRGB(0xE3, 0xF1, 0xEE)
INK = PptRGB(0x1C, 0x24, 0x30)
MUTED = PptRGB(0x3D, 0x4A, 0x57)
PAPER = PptRGB(0xF7, 0xF8, 0xF6)
WHITE = PptRGB(0xFF, 0xFF, 0xFF)
LINE = PptRGB(0xC9, 0xD3, 0xD1)

INLINE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`)")


# --------------------------------------------------------------------------
# Markdown parsing (the small subset the report uses)
# --------------------------------------------------------------------------


def parse_markdown(text: str) -> list[tuple]:
    """Return blocks: (kind, payload). Kinds: h1, h2, p, bullet, number, table, image, formula."""
    blocks: list[tuple] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.startswith("# "):
            blocks.append(("h1", line[2:]))
        elif line.startswith("## "):
            blocks.append(("h2", line[3:]))
        elif line.startswith("!["):
            match = re.match(r"!\[(.*)\]\((.*)\)", line)
            blocks.append(("image", (match.group(1), match.group(2))))
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                if not re.match(r"^\|[-:| ]+\|$", lines[i]):
                    rows.append([c.strip() for c in lines[i].strip("|").split("|")])
                i += 1
            blocks.append(("table", rows))
            continue
        elif line.startswith("- "):
            blocks.append(("bullet", line[2:]))
        elif re.match(r"^\d+\. ", line):
            number, rest = line.split(". ", 1)
            blocks.append(("number", (number, rest)))
        elif line.startswith("score =") or line.startswith("Historical return ="):
            blocks.append(("formula", line))
        else:
            blocks.append(("p", line))
        i += 1
    return blocks


def inline_parts(text: str) -> list[tuple[str, str]]:
    """Split text into (style, text) with style in {'', 'b', 'code'}."""
    parts = []
    for piece in INLINE.split(text):
        if not piece:
            continue
        if piece.startswith("**"):
            parts.append(("b", piece[2:-2]))
        elif piece.startswith("`"):
            parts.append(("code", piece[1:-1]))
        else:
            parts.append(("", piece))
    return parts


def inline_html(text: str) -> str:
    out = []
    for style, piece in inline_parts(text):
        escaped = html.escape(piece)
        if style == "b":
            out.append(f"<strong>{escaped}</strong>")
        elif style == "code":
            out.append(f"<code>{escaped}</code>")
        else:
            out.append(escaped)
    return "".join(out)


# --------------------------------------------------------------------------
# Report: DOCX
# --------------------------------------------------------------------------


def _add_runs(paragraph, text: str, size: float | None = None) -> None:
    for style, piece in inline_parts(text):
        run = paragraph.add_run(piece)
        if style == "b":
            run.bold = True
        elif style == "code":
            run.font.name = "Consolas"
            run.element.rPr.rFonts.set(dqn("w:eastAsia"), "Consolas")
            run.font.size = Pt((size or 11) - 1)
        if size and style != "code":
            run.font.size = Pt(size)


def _shade(cell, hex_color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shading = OxmlElement("w:shd")
    shading.set(dqn("w:val"), "clear")
    shading.set(dqn("w:color"), "auto")
    shading.set(dqn("w:fill"), hex_color)
    tc_pr.append(shading)


def render_svg_to_png(svg: Path, png: Path) -> None:
    """Rasterise a diagram for Word, which cannot embed SVG reliably."""
    converter = shutil.which("rsvg-convert")
    if converter:
        subprocess.run([converter, "-w", "1100", "-o", str(png), str(svg)], check=True)
    else:
        try:
            import cairosvg
        except ImportError as error:
            raise SystemExit("Install rsvg-convert (librsvg) or cairosvg to render the architecture diagram") from error
        cairosvg.svg2png(url=str(svg), write_to=str(png), output_width=1100)
    from PIL import Image  # installed with python-pptx

    Image.open(png).convert("RGB").quantize(colors=16).save(png, optimize=True)


def build_docx(blocks: list[tuple]) -> None:
    document = Document()
    section = document.sections[0]
    section.left_margin = section.right_margin = Inches(1)
    style = document.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)
    style.paragraph_format.space_after = Pt(6)

    for kind, payload in blocks:
        if kind == "h1":
            document.add_heading(payload, level=0)
        elif kind == "h2":
            document.add_heading(payload, level=1)
        elif kind == "p":
            _add_runs(document.add_paragraph(), payload)
        elif kind == "bullet":
            _add_runs(document.add_paragraph(style="List Bullet"), payload)
        elif kind == "number":
            number, rest = payload
            paragraph = document.add_paragraph()
            paragraph.paragraph_format.left_indent = Inches(0.35)
            paragraph.paragraph_format.first_line_indent = Inches(-0.25)
            paragraph.add_run(f"{number}. ")
            _add_runs(paragraph, rest)
        elif kind == "formula":
            paragraph = document.add_paragraph()
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = paragraph.add_run(payload)
            run.italic = True
        elif kind == "image":
            caption, src = payload
            with tempfile.TemporaryDirectory() as tmp:
                png = Path(tmp) / "figure.png"
                render_svg_to_png(REPORT_DIR / src, png)
                document.add_picture(str(png), width=Inches(6.3))
            document.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
            cap = document.add_paragraph()
            cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = cap.add_run(caption)
            run.italic = True
            run.font.size = Pt(10)
            run.font.color.rgb = RGBColor(0x3D, 0x4A, 0x57)
        elif kind == "table":
            rows = payload
            table = document.add_table(rows=len(rows), cols=len(rows[0]))
            table.style = "Table Grid"
            table.alignment = WD_TABLE_ALIGNMENT.CENTER
            table.autofit = False
            weights = []
            for c in range(len(rows[0])):
                cells = [row[c].replace("`", "").replace("*", "") for row in rows]
                longest_word = max(len(word) for cell in cells for word in cell.split() or [""])
                typical = sorted(len(cell) for cell in cells)[len(cells) // 2]
                weights.append(max(longest_word * 1.25, typical, 5) + 2)
            widths = [Inches(6.5 * w / sum(weights)) for w in weights]
            for c, column in enumerate(table.columns):
                column.width = widths[c]
            for row in table.rows:
                for c, cell in enumerate(row.cells):
                    cell.width = widths[c]
            for r, row in enumerate(rows):
                for c, value in enumerate(row):
                    cell = table.cell(r, c)
                    cell.text = ""
                    paragraph = cell.paragraphs[0]
                    paragraph.paragraph_format.space_after = Pt(0)
                    if r == 0:
                        run = paragraph.add_run(value)
                        run.bold = True
                        run.font.size = Pt(9.5)
                        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                        _shade(cell, "1F6F6A")
                    else:
                        _add_runs(paragraph, value, size=9.5)
            document.add_paragraph()
    document.save(REPORT_DOCX)
    _slim_docx(REPORT_DOCX)


def _slim_docx(path: Path) -> None:
    """Drop the template's unused thumbnail and stylesWithEffects parts (smaller file, same document)."""
    import zipfile

    drop = {"docProps/thumbnail.jpeg", "word/stylesWithEffects.xml"}
    with zipfile.ZipFile(path) as source:
        items = [(info, source.read(info.filename)) for info in source.infolist() if info.filename not in drop]
    fixed = []
    for info, data in items:
        if info.filename in ("[Content_Types].xml", "_rels/.rels", "word/_rels/document.xml.rels"):
            text = data.decode("utf-8")
            text = re.sub(r'<Override PartName="/(docProps/thumbnail\.jpeg|word/stylesWithEffects\.xml)"[^>]*/>', "", text)
            text = re.sub(r'<Relationship [^>]*Target="(docProps/thumbnail\.jpeg|stylesWithEffects\.xml)"[^>]*/>', "", text)
            data = text.encode("utf-8")
        fixed.append((info, data))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as target:
        for info, data in fixed:
            target.writestr(info.filename, data)


# --------------------------------------------------------------------------
# Report: HTML and PDF
# --------------------------------------------------------------------------


REPORT_CSS = """
  @page { size: letter; margin: 0.75in; }
  body { font-family: Georgia, serif; font-size: 11.5pt; line-height: 1.45; color: #1c2430; max-width: 7.2in; margin: 0 auto; }
  h1 { font-size: 20pt; line-height: 1.2; }
  h2 { font-size: 14pt; margin-top: 1.3em; color: #1f6f6a; break-after: avoid-page; }
  p, li { orphans: 2; widows: 2; }
  code { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 0.88em; }
  figure { margin: 1em 0; text-align: center; break-inside: avoid; }
  figure svg { width: 88%; height: auto; }
  figcaption { font-size: 10pt; color: #3d4a57; font-style: italic; }
  .formula { text-align: center; font-style: italic; }
  table { border-collapse: collapse; width: 100%; font-size: 9.5pt; line-height: 1.3; margin: 0.6em 0 1em; break-inside: avoid; }
  th { background: #1f6f6a; color: #fff; text-align: left; }
  th, td { border: 1px solid #c9d3d1; padding: 4px 6px; vertical-align: top; }
  ol { padding-left: 1.4em; }
"""


def build_report_html(blocks: list[tuple]) -> None:
    out = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8">',
        "<title>Stockfolio final report</title>",
        f"<style>{REPORT_CSS}</style></head><body>",
    ]
    in_list = False
    for kind, payload in blocks:
        if kind != "number" and in_list:
            out.append("</ol>")
            in_list = False
        if kind == "h1":
            out.append(f"<h1>{inline_html(payload)}</h1>")
        elif kind == "h2":
            out.append(f"<h2>{inline_html(payload)}</h2>")
        elif kind == "p":
            out.append(f"<p>{inline_html(payload)}</p>")
        elif kind == "bullet":
            out.append(f"<ul><li>{inline_html(payload)}</li></ul>")
        elif kind == "number":
            if not in_list:
                out.append("<ol>")
                in_list = True
            out.append(f"<li>{inline_html(payload[1])}</li>")
        elif kind == "formula":
            out.append(f'<p class="formula">{html.escape(payload)}</p>')
        elif kind == "image":
            caption, src = payload
            svg = (REPORT_DIR / src).read_text()
            out.append(f"<figure>{svg}<figcaption>{html.escape(caption)}</figcaption></figure>")
        elif kind == "table":
            header, *body = payload
            out.append("<table><thead><tr>" + "".join(f"<th>{inline_html(c)}</th>" for c in header) + "</tr></thead><tbody>")
            for row in body:
                out.append("<tr>" + "".join(f"<td>{inline_html(c)}</td>" for c in row) + "</tr>")
            out.append("</tbody></table>")
    if in_list:
        out.append("</ol>")
    out.append("</body></html>")
    REPORT_HTML.write_text("\n".join(out) + "\n")


def html_to_pdf(source: Path, target: Path) -> bool:
    chrome = next((shutil.which(n) for n in ("google-chrome", "chromium", "chromium-browser") if shutil.which(n)), None)
    if not chrome:
        print(f"Skipped {target.name}: Chrome or Chromium not found")
        return False
    subprocess.run(
        [chrome, "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
         f"--print-to-pdf={target}", source.resolve().as_uri()],
        check=True, capture_output=True,
    )
    return True


# --------------------------------------------------------------------------
# Slides
# --------------------------------------------------------------------------

BALANCED_ROWS = [
    ["Ticker", "Sector", "Weight", "Dollars"],
    ["JNJ", "Healthcare", "32.11%", "$3,211"],
    ["XOM", "Energy", "29.20%", "$2,920"],
    ["AAPL", "Technology", "22.49%", "$2,249"],
    ["WMT", "Consumer Defensive", "16.20%", "$1,620"],
]

API_ROWS = [
    ["Module", "Main internal API", "Responsibility"],
    ["Service facade", "PortfolioService.suggest(amount, profile)", "One entry point for pages and JSON"],
    ["Validation", "validate_inputs(amount_raw, profile_raw)", "Clean values, or one message per bad field"],
    ["Analytics", "historical_return(prices), annualized_volatility(prices)", "Per-stock return, volatility, drawdown"],
    ["Strategies", "get_strategy(profile) → .score() .select() .weights()", "Pick 4 stocks in ≥ 3 sectors, weight, explain"],
    ["Portfolio math", "allocate_dollars(), portfolio_return(), equal_weight_comparison(), decline_scenario()", "Dollars, weighted return, comparisons, 10% case"],
    ["Data", "StockRepository.load_prices(), load_stocks()", "Read and check the committed snapshot"],
    ["Web (HTTP)", "GET /portfolio, /methodology, /api/stocks, /api/portfolio", "Pages, JSON, HTTP 400 on bad input"],
]

STRATEGY_ROWS = [
    ["Profile", "τ", "α", "Weights follow", "$10,000 result", "Volatility"],
    ["Conservative", "0.00", "0.30", "1 / volatility", "+30.44% → $13,043.98", "13.49%"],
    ["Balanced", "0.50", "0.50", "return ÷ volatility", "+33.77% → $13,377.46", "14.33%"],
    ["Growth", "1.00", "0.65", "past return", "+35.22% → $13,522.11", "14.93%"],
]

TEST_ROWS = [
    ["Acceptance-criteria category", "Criteria", "How it was tested", "Result"],
    ["Data and reproducibility", "AC 1, 3", "test_data_loader (53), snapshot tests in test_service", "Pass"],
    ["Input validation", "AC 2", "test_validation (92); web tests expect HTTP 400 + message", "Pass"],
    ["Calculation accuracy", "AC 3, 7", "test_analytics (46), test_portfolio (121), Excel formulas", "Pass"],
    ["Portfolio rules", "AC 4", "test_strategies (87): 4 stocks, ≥ 3 sectors, 100%, 10–40%", "Pass"],
    ["Output and comparison", "AC 5, 6", "test_web (124), test_service (81), screenshots", "Pass"],
    ["Explanation and limits", "AC 8", "methodology-page tests", "Pass"],
]

# Eight slides, two in a row per presenter. The same text drives the PPTX and the HTML copy.
SLIDES: list[dict] = [
    {"title": "Stockfolio: what did we build and why?",
     "subtitle": "Team: William Nguyen, Amy Wong, Bryce Brewster, and Joshua Bemowski",
     "presenter": "William Nguyen",
     "bullets": [
         "Problem: beginners rarely see how return, risk, and diversification trade off; they get stock tips instead.",
         "Client: a financial-literacy organization. User: a first-time investor with an amount and a comfort level.",
         "Goal: one worked example. Enter an amount, pick Conservative, Balanced, or Growth, get 4 stocks with reasons.",
         "No login, no trades, no promised return. Historical data only.",
     ]},
    {"title": "How does it work?",
     "subtitle": "Six steps from the form to the explanation",
     "presenter": "William Nguyen"},
    {"title": "How is it built?",
     "subtitle": "A layered monolith: one Flask process; pages only call PortfolioService",
     "presenter": "Amy Wong",
     "bullets": [
         "Short workflow, no accounts, data fits in memory.",
         "A separate API service or database would add failure points.",
         "Only the Data layer reads the CSV snapshot.",
         "The site never calls Yahoo or an AI service while running.",
     ]},
    {"title": "What does each module expose?",
     "subtitle": "Each layer only calls the one below it, so every module is tested alone",
     "presenter": "Amy Wong"},
    {"title": "How does it pick the stocks?",
     "subtitle": "One scoring pipeline, three risk targets",
     "presenter": "Bryce Brewster",
     "formula": "score = α × return rank − (1 − α) × |volatility rank − τ|",
     "bullets": [
         "Positive-return stocks first; add the best stock from each new sector until there are 4.",
         "Each weight between 10% and 40%; weights sum to 100%.",
     ],
     "note": "Calibrated on this one-year snapshot so volatility rises Conservative → Balanced → Growth."},
    {"title": "What was our key design decision?",
     "subtitle": "The Strategy pattern for the three risk profiles",
     "presenter": "Bryce Brewster",
     "bullets": [
         "RiskStrategy holds the shared pipeline: scoring, sector rule, explanations.",
         "Subclasses change only the weight rule and the wording.",
         "Benefit: a new profile is one class plus one config row; no if-profile branches; each profile tested alone.",
         "Trade-off: more types than a dict of functions.",
     ]},
    {"title": "How did we test it?",
     "subtitle": "604 automated tests passed · 8 acceptance criteria in 6 categories",
     "presenter": "Joshua Bemowski",
     "note": "Spreadsheet check: Coca-Cola $71.2265 → $97.40 = +36.75%; the workbook recomputes the $10,000 case and matches the app."},
    {"title": "What did we learn, and where does it stop?",
     "subtitle": "$10,000, 28 Nov 2025 – 27 Nov 2026. Historical, not a forecast.",
     "presenter": "Joshua Bemowski",
     "results": [
         "Conservative +30.44% · Balanced +33.77% · Growth +35.22%; equal split of all 20: +14.33%.",
         "Conservative trails its own equal split (+32.14%): less return for a smoother ride.",
         "A 10% drop in every holding loses $1,000 and leaves $9,000, however many sectors.",
     ],
     "limits": [
         "One year of data; a hand-picked list of large companies.",
         "No fees or taxes; a teaching tool, not personal advice.",
         "Real-data checks use one snapshot; the UI was checked in one browser.",
     ]},
]


def load_speaker_notes() -> list[str]:
    """Speaker notes for each slide, from docs/presentation/speaker-scripts.md."""
    text = SCRIPTS_MD.read_text()
    notes = []
    for section in re.split(r"^### ", text, flags=re.M)[1:]:
        heading, _, body = section.partition("\n")
        body = re.split(r"\n---|\n## ", body)[0].replace("**", "").strip()
        notes.append(heading.strip() + "\n\n" + body)
    return notes


def _rect(slide, x, y, w, h, fill, line=None, shape=MSO_SHAPE.RECTANGLE):
    box = slide.shapes.add_shape(shape, x, y, w, h)
    box.fill.solid()
    box.fill.fore_color.rgb = fill
    if line is None:
        box.line.fill.background()
    else:
        box.line.color.rgb = line
        box.line.width = PPt(1.25)
    box.shadow.inherit = False
    return box


def _text(slide, text, x, y, w, h, size, color=INK, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP):
    box = slide.shapes.add_textbox(x, y, w, h)
    frame = box.text_frame
    frame.word_wrap = True
    frame.vertical_anchor = anchor
    frame.margin_left = frame.margin_right = PInches(0.05)
    lines = text.split("\n")
    for index, line in enumerate(lines):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.alignment = align
        run = paragraph.add_run()
        run.text = line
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
        paragraph.space_after = PPt(10)
        bullet = paragraph.add_run()
        bullet.text = "▪  "
        bullet.font.size = PPt(size)
        bullet.font.color.rgb = TEAL
        run = paragraph.add_run()
        run.text = item
        run.font.size = PPt(size)
        run.font.color.rgb = INK
        run.font.name = "Calibri"
    return box


def _box(slide, title, sub, x, y, w, h, fill=WHITE, title_size=15, sub_size=11.5):
    shape = _rect(slide, x, y, w, h, fill, line=TEAL, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    shape.adjustments[0] = 0.12
    frame = shape.text_frame
    frame.word_wrap = True
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    frame.margin_left = frame.margin_right = PInches(0.06)
    first = frame.paragraphs[0]
    first.alignment = PP_ALIGN.CENTER
    run = first.add_run()
    run.text = title
    run.font.size = PPt(title_size)
    run.font.bold = True
    run.font.color.rgb = INK
    run.font.name = "Calibri"
    if sub:
        second = frame.add_paragraph()
        second.alignment = PP_ALIGN.CENTER
        run = second.add_run()
        run.text = sub
        run.font.size = PPt(sub_size)
        run.font.color.rgb = MUTED
        run.font.name = "Calibri"
    return shape


def _arrow(slide, x1, y1, x2, y2):
    connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, x1, y1, x2, y2)
    connector.line.color.rgb = TEAL
    connector.line.width = PPt(1.75)
    ln = connector.line._get_or_add_ln()
    tail = ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"})
    ln.append(tail)
    return connector


def _table(slide, rows, x, y, w, col_widths, size=13, row_height=0.42, bold_first_col=False):
    shape = slide.shapes.add_table(len(rows), len(rows[0]), x, y, w, PInches(row_height * len(rows)))
    table = shape.table
    for c, width in enumerate(col_widths):
        table.columns[c].width = PInches(width)
    for r, row in enumerate(rows):
        table.rows[r].height = PInches(row_height)
        for c, value in enumerate(row):
            cell = table.cell(r, c)
            cell.fill.solid()
            cell.fill.fore_color.rgb = TEAL if r == 0 else (WHITE if r % 2 else TEAL_SOFT)
            cell.margin_left = cell.margin_right = PInches(0.08)
            cell.margin_top = cell.margin_bottom = PInches(0.03)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            frame = cell.text_frame
            frame.word_wrap = True
            paragraph = frame.paragraphs[0]
            run = paragraph.add_run()
            run.text = value
            run.font.size = PPt(size)
            run.font.name = "Calibri"
            run.font.color.rgb = WHITE if r == 0 else INK
            run.font.bold = r == 0 or (bold_first_col and c == 0)
    return shape


def _frame(presentation, title, subtitle):
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    width, height = presentation.slide_width, presentation.slide_height
    _rect(slide, Emu(0), Emu(0), width, height, PAPER)
    _rect(slide, Emu(0), Emu(0), PInches(0.16), height, TEAL)
    _text(slide, title, PInches(0.55), PInches(0.35), PInches(12.2), PInches(0.75), 34, INK, bold=True)
    _text(slide, subtitle, PInches(0.55), PInches(1.1), PInches(12.2), PInches(0.5), 19, TEAL, bold=True)
    return slide


def _number(slide, index):
    _text(slide, str(index), PInches(12.4), PInches(7.0), PInches(0.6), PInches(0.35), 11, MUTED, align=PP_ALIGN.RIGHT)


def _presenter(slide, name, index):
    _text(slide, f"Presenter: {name}", PInches(0.55), PInches(6.98), PInches(6.0), PInches(0.35), 12, MUTED)
    _text(slide, f"{index} / 8", PInches(12.2), PInches(6.98), PInches(0.8), PInches(0.35), 12, MUTED, align=PP_ALIGN.RIGHT)


def _system_model(slide, y=5.35):
    labels = [
        ("Input", "amount + profile"),
        ("Validate", "reject bad input"),
        ("Analyze", "20 stocks, 251 days"),
        ("Score & select", "4 stocks, ≥ 3 sectors"),
        ("Allocate", "100%, % and $"),
        ("Explain & compare", "equal weight, −10%"),
    ]
    w, gap, h = 1.78, 0.3, 1.0
    x = 0.55
    _text(slide, "System model", PInches(0.55), PInches(y - 0.45), PInches(4), PInches(0.4), 15, TEAL, bold=True)
    for index, (title, sub) in enumerate(labels):
        fill = TEAL_SOFT if index in (0, 5) else WHITE
        _box(slide, title, sub, PInches(x), PInches(y), PInches(w), PInches(h), fill=fill, title_size=14, sub_size=11)
        if index < len(labels) - 1:
            _arrow(slide, PInches(x + w), PInches(y + h / 2), PInches(x + w + gap), PInches(y + h / 2))
        x += w + gap


def _architecture(slide, ox=0.55, oy=1.8):
    mw, mg = 1.62, 0.13
    total = 4 * mw + 3 * mg
    cx = ox + total / 2
    _box(slide, "Browser", "form, results, methodology", PInches(cx - 1.3), PInches(oy), PInches(2.6), PInches(0.65),
         title_size=14, sub_size=11)
    _arrow(slide, PInches(cx), PInches(oy + 0.65), PInches(cx), PInches(oy + 0.85))
    _box(slide, "Presentation — stockfolio/web", "Flask routes, templates, chart", PInches(cx - 2.4), PInches(oy + 0.85),
         PInches(4.8), PInches(0.7), title_size=14, sub_size=11)
    _arrow(slide, PInches(cx), PInches(oy + 1.55), PInches(cx), PInches(oy + 1.75))
    _box(slide, "Service facade — PortfolioService", "validate → analyze → score → allocate → compare",
         PInches(cx - 2.4), PInches(oy + 1.75), PInches(4.8), PInches(0.7), fill=TEAL_SOFT, title_size=14, sub_size=11)
    modules = [("Validation", "amount, profile"), ("Analytics", "return, volatility"),
               ("Strategies", "Strategy pattern"), ("Portfolio math", "weights, 10% case")]
    for index, (title, sub) in enumerate(modules):
        mx = ox + index * (mw + mg)
        _box(slide, title, sub, PInches(mx), PInches(oy + 2.95), PInches(mw), PInches(0.8), title_size=13, sub_size=10.5)
        _arrow(slide, PInches(cx), PInches(oy + 2.45), PInches(mx + mw / 2), PInches(oy + 2.95))
    _arrow(slide, PInches(cx), PInches(oy + 2.45), PInches(cx), PInches(oy + 4.2))
    _box(slide, "Data — StockRepository", "reads data/*.csv · fetch_data.py refreshes offline via yfinance",
         PInches(ox), PInches(oy + 4.2), PInches(total), PInches(0.75), fill=TEAL_SOFT, title_size=14, sub_size=11)


def _class_diagram(slide, bx=8.3, label=True):
    if label:
        _text(slide, "Design decision: Strategy pattern", PInches(bx), PInches(1.75), PInches(4.6), PInches(0.4), 16, TEAL, bold=True)
    _box(slide, "RiskStrategy  «abstract»", "score() · select() · weights()\nexplain_profile() · raw_weights()",
         PInches(bx + 0.3), PInches(2.25), PInches(3.95), PInches(1.1), fill=TEAL_SOFT, title_size=14, sub_size=11)
    sw, sg = 1.45, 0.1
    names = ["Conservative", "Balanced", "Growth"]
    for index, name in enumerate(names):
        sx = bx + index * (sw + sg)
        _box(slide, name, "raw_weights()", PInches(sx), PInches(3.85), PInches(sw), PInches(0.8), title_size=13, sub_size=10.5)
        _arrow(slide, PInches(sx + sw / 2), PInches(3.85), PInches(bx + 2.27), PInches(3.35))
    _box(slide, "get_strategy(profile)", "used by PortfolioService", PInches(bx + 0.78), PInches(5.1), PInches(3.0),
         PInches(0.7), title_size=13, sub_size=10.5)
    _arrow(slide, PInches(bx + 2.27), PInches(5.1), PInches(bx + 2.27), PInches(4.65))


def build_pptx() -> None:
    presentation = Presentation()
    presentation.slide_width = PInches(13.333)
    presentation.slide_height = PInches(7.5)
    notes = load_speaker_notes()
    specs = iter(SLIDES)

    def next_slide():
        spec = next(specs)
        return spec, _frame(presentation, spec["title"], spec["subtitle"])

    # 1. Problem and users (William)
    spec, slide = next_slide()
    _bullets(slide, spec["bullets"], PInches(0.55), PInches(1.95), PInches(12.2), PInches(4.6), 22)

    # 2. How it works: system model + example (William)
    spec, slide = next_slide()
    _system_model(slide, y=2.25)
    _text(slide, "Example: Balanced, $10,000", PInches(0.55), PInches(3.75), PInches(6), PInches(0.4), 15, TEAL, bold=True)
    _table(slide, BALANCED_ROWS, PInches(0.55), PInches(4.15), PInches(6.6), [1.1, 2.7, 1.4, 1.4], size=14, row_height=0.44)
    _text(slide, "Return: +33.77% → $13,377.46\nEqual weight, same four: +32.08%\n10% decline: −$1,000, $9,000 left\n"
          "Invalid input (blank, negative, zero, non-numeric, no profile): HTTP 400 + a message per field",
          PInches(7.6), PInches(4.15), PInches(5.2), PInches(2.4), 16, INK)

    # 3. Architecture (Amy)
    spec, slide = next_slide()
    _architecture(slide, ox=0.55, oy=1.85)
    _text(slide, "Why a layered monolith", PInches(7.9), PInches(1.85), PInches(4.9), PInches(0.4), 16, TEAL, bold=True)
    _bullets(slide, spec["bullets"], PInches(7.9), PInches(2.3), PInches(4.9), PInches(4.2), 16)

    # 4. Modules and internal APIs (Amy)
    spec, slide = next_slide()
    _table(slide, API_ROWS, PInches(0.55), PInches(1.85), PInches(12.2), [2.0, 6.0, 4.2], size=14, row_height=0.6,
           bold_first_col=True)

    # 5. Strategy (Bryce)
    spec, slide = next_slide()
    _text(slide, spec["formula"], PInches(0.55), PInches(1.85), PInches(12.2), PInches(0.55), 22, INK, bold=True)
    _bullets(slide, spec["bullets"], PInches(0.55), PInches(2.55), PInches(12.2), PInches(1.2), 17)
    _table(slide, STRATEGY_ROWS, PInches(0.55), PInches(3.85), PInches(12.2), [2.2, 1.0, 1.0, 2.6, 3.6, 1.8], size=15,
           row_height=0.52, bold_first_col=True)
    _text(slide, spec["note"], PInches(0.55), PInches(6.05), PInches(12.2), PInches(0.5), 15, MUTED)

    # 6. Design decision (Bryce)
    spec, slide = next_slide()
    _bullets(slide, spec["bullets"], PInches(0.55), PInches(1.95), PInches(6.6), PInches(4.6), 18)
    _class_diagram(slide, bx=7.75, label=False)

    # 7. Testing (Joshua)
    spec, slide = next_slide()
    _table(slide, TEST_ROWS, PInches(0.55), PInches(1.85), PInches(12.2), [3.0, 1.2, 6.9, 1.1], size=14, row_height=0.5,
           bold_first_col=True)
    _text(slide, spec["note"], PInches(0.55), PInches(5.6), PInches(12.2), PInches(0.8), 15, INK)

    # 8. Results and limitations (Joshua)
    spec, slide = next_slide()
    _text(slide, "Results", PInches(0.55), PInches(1.85), PInches(6.0), PInches(0.4), 17, TEAL, bold=True)
    _bullets(slide, spec["results"], PInches(0.55), PInches(2.3), PInches(6.0), PInches(3.6), 17)
    _text(slide, "Limitations", PInches(6.95), PInches(1.85), PInches(5.8), PInches(0.4), 17, TEAL, bold=True)
    _bullets(slide, spec["limits"], PInches(6.95), PInches(2.3), PInches(5.8), PInches(3.6), 17)
    _text(slide, "Questions?", PInches(0.55), PInches(6.1), PInches(12.2), PInches(0.6), 24, TEAL, bold=True)

    for index, (slide, spec) in enumerate(zip(presentation.slides, SLIDES), start=1):
        _presenter(slide, spec["presenter"], index)
    for slide, note in zip(presentation.slides, notes):
        slide.notes_slide.notes_text_frame.text = note

    # Drop the theme style references so LibreOffice does not paint soft
    # shadows (rendered as images) behind every shape; colours are explicit.
    for slide in presentation.slides:
        for element in list(slide.shapes._spTree.iter(qn("p:style"))):
            element.getparent().remove(element)

    if len(presentation.slides) != 8:
        raise SystemExit("The presentation should have exactly 8 slides")
    SLIDES_DIR.mkdir(parents=True, exist_ok=True)
    presentation.save(SLIDES_PPTX)


def build_slides_html() -> None:
    css = """
@page { size: 13.333in 7.5in; margin: 0; }
html, body { margin: 0; padding: 0; }
section { width: 13.333in; min-height: 7.5in; padding: 0.45in 0.7in; box-sizing: border-box;
  page-break-after: always; font-family: Calibri, Carlito, sans-serif; color: #1c2430;
  border-left: 0.16in solid #1f6f6a; background: #f7f8f6; margin-bottom: 0.2in; }
h1 { font-size: 32pt; margin: 0 0 0.1in; }
.sub { color: #1f6f6a; font-size: 17pt; font-weight: 700; margin: 0 0 0.2in; }
li { font-size: 16pt; margin: 0.06in 0; }
table { border-collapse: collapse; font-size: 12.5pt; margin: 0.15in 0; }
th { background: #1f6f6a; color: #fff; text-align: left; }
th, td { border: 1px solid #c9d3d1; padding: 4px 8px; }
.note, .presenter { color: #3d4a57; font-size: 13pt; }
details { margin-top: 0.2in; font-size: 12pt; white-space: pre-wrap; }
"""

    def table_html(rows):
        head, *body = rows
        out = "<table><tr>" + "".join(f"<th>{html.escape(c)}</th>" for c in head) + "</tr>"
        for row in body:
            out += "<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in row) + "</tr>"
        return out + "</table>"

    def items(values):
        return "<ul>" + "".join(f"<li>{html.escape(v)}</li>" for v in values) + "</ul>"

    tables = [None, BALANCED_ROWS, None, API_ROWS, STRATEGY_ROWS, None, TEST_ROWS, None]
    notes = load_speaker_notes()
    sections = []
    for index, spec in enumerate(SLIDES):
        parts = [f"<h1>{html.escape(spec['title'])}</h1>", f"<p class='sub'>{html.escape(spec['subtitle'])}</p>"]
        if spec.get("formula"):
            parts.append(f"<p><strong>{html.escape(spec['formula'])}</strong></p>")
        for key in ("bullets", "results", "limits"):
            if spec.get(key):
                parts.append(items(spec[key]))
        if index == 1:
            parts.append("<p class='note'>System model: Input → Validate → Analyze → Score &amp; select → Allocate → "
                         "Explain &amp; compare</p>")
        if index == 2:
            parts.append("<p class='note'>Architecture: Browser → Presentation (Flask) → PortfolioService → "
                         "Validation · Analytics · Strategies · Portfolio math → Data (StockRepository)</p>")
        if index == 5:
            parts.append("<p class='note'>Strategy pattern: RiskStrategy ← Conservative, Balanced, Growth; "
                         "get_strategy(profile) picks one.</p>")
        if tables[index]:
            parts.append(table_html(tables[index]))
        if spec.get("note"):
            parts.append(f"<p class='note'>{html.escape(spec['note'])}</p>")
        parts.append(f"<p class='presenter'>Presenter: {html.escape(spec['presenter'])}</p>")
        if index < len(notes):
            parts.append(f"<details><summary>Speaker script</summary>{html.escape(notes[index])}</details>")
        sections.append("<section>" + "".join(parts) + "</section>")
    SLIDES_HTML.write_text(
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Stockfolio slides</title>"
        f"<style>{css}</style></head><body>\n" + "\n".join(sections) + "\n</body></html>\n"
    )


def pptx_to_pdf() -> bool:
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if not office:
        print(f"Skipped {SLIDES_PDF.name}: LibreOffice not found")
        return False
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", tmp, str(SLIDES_PPTX)],
                       check=True, capture_output=True)
        shutil.move(str(Path(tmp) / (SLIDES_PPTX.stem + ".pdf")), SLIDES_PDF)
    return True


def compact_pdf(path: Path) -> None:
    qpdf = shutil.which("qpdf")
    if qpdf and path.exists():
        tmp = path.with_suffix(".tmp.pdf")
        subprocess.run([qpdf, "--object-streams=generate", "--recompress-flate", "--compression-level=9",
                        str(path), str(tmp)], check=True)
        tmp.replace(path)


def main() -> None:
    blocks = parse_markdown(REPORT_MD.read_text())
    build_docx(blocks)
    build_report_html(blocks)
    build_pptx()
    build_slides_html()
    written = [REPORT_DOCX, REPORT_HTML, SLIDES_PPTX, SLIDES_HTML]
    if html_to_pdf(REPORT_HTML, REPORT_PDF):
        compact_pdf(REPORT_PDF)
        written.append(REPORT_PDF)
    if pptx_to_pdf():
        compact_pdf(SLIDES_PDF)
        written.append(SLIDES_PDF)
    for path in written:
        print(f"Wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    sys.exit(main())
