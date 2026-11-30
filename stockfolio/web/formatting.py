"""Jinja filters and small presentation helpers.

Every function here is pure: it turns a number from the domain layer into display text
(or SVG/CSS geometry) and never changes the underlying value.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MISSING = "—"

SECTOR_SLUGS = {
    "basic-materials",
    "communication-services",
    "consumer-cyclical",
    "consumer-defensive",
    "energy",
    "financial-services",
    "healthcare",
    "industrials",
    "real-estate",
    "technology",
    "utilities",
}


def _to_decimal(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _quantize(number: Decimal, digits: int) -> Decimal:
    rounded = number.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return rounded if rounded != 0 else abs(rounded)


def _dollars(value: object, digits: int, signed: bool) -> str:
    number = _to_decimal(value)
    if number is None:
        return MISSING
    rounded = _quantize(number, digits)
    text = f"${abs(rounded):,.{digits}f}"
    if rounded < 0:
        return f"-{text}"
    if signed and rounded > 0:
        return f"+{text}"
    return text


def money(value: object) -> str:
    """10000 -> "$10,000.00"; -1000 -> "-$1,000.00"."""
    return _dollars(value, 2, signed=False)


def signed_money(value: object) -> str:
    """1234.5 -> "+$1,234.50"; -1000 -> "-$1,000.00"; 0 -> "$0.00"."""
    return _dollars(value, 2, signed=True)


def price(value: object) -> str:
    """123.454 -> "$123.45"."""
    return _dollars(value, 2, signed=False)


def _percent(value: object, digits: int, signed: bool) -> str:
    number = _to_decimal(value)
    if number is None:
        return MISSING
    rounded = _quantize(number * 100, digits)
    text = f"{abs(rounded):,.{digits}f}%"
    if rounded < 0:
        return f"-{text}"
    if signed and rounded > 0:
        return f"+{text}"
    return text


def pct(value: object, digits: int = 2) -> str:
    """Signed percentage from a fraction: 0.1234 -> "+12.34%"; -0.031 -> "-3.10%"."""
    return _percent(value, digits, signed=True)


def pct_plain(value: object, digits: int = 2) -> str:
    """Unsigned percentage from a fraction: 0.1234 -> "12.34%"."""
    return _percent(value, digits, signed=False)


def points(value: object, digits: int = 2) -> str:
    """Absolute difference of two fractions in percentage points: 0.0321 -> "3.21"."""
    number = _to_decimal(value)
    if number is None:
        return MISSING
    return f"{abs(_quantize(number * 100, digits)):,.{digits}f}"


def tone(value: object, places: int = 4) -> str:
    """CSS tone for a signed number after rounding to `places` decimals."""
    number = _to_decimal(value)
    if number is None:
        return "neutral"
    rounded = _quantize(number, places)
    if rounded > 0:
        return "positive"
    if rounded < 0:
        return "negative"
    return "neutral"


def long_date(value: object) -> str:
    """"2026-11-27" -> "Nov 27, 2026"."""
    if not value:
        return MISSING
    try:
        parsed = date.fromisoformat(str(value)[:10])
    except ValueError:
        return str(value)
    return f"{parsed:%b} {parsed.day}, {parsed.year}"


def risk_target(value: object) -> str:
    """Plain words for a target-risk percentile (tau): 0 -> "the calmest stocks"."""
    number = _to_decimal(value)
    if number is None:
        return MISSING
    tau = float(number)
    if tau <= 0.15:
        return "the calmest stocks"
    if tau <= 0.4:
        return "calmer-than-average stocks"
    if tau < 0.6:
        return "middle-of-the-pack volatility"
    if tau < 0.85:
        return "livelier-than-average stocks"
    return "the most dynamic stocks"


def sector_slug(sector: object) -> str:
    """Stable CSS modifier for a sector badge; unknown sectors get the neutral style."""
    slug = re.sub(r"[^a-z0-9]+", "-", str(sector or "").lower()).strip("-")
    return slug if slug in SECTOR_SLUGS else "other"


def web_url(value: object) -> str:
    """Only http(s) links are rendered as hrefs; anything else becomes plain text."""
    text = str(value or "").strip()
    return text if text.lower().startswith(("https://", "http://")) else ""


def plural(count: int, singular: str, plural_form: str | None = None) -> str:
    """plural(4, "sector") -> "4 sectors"."""
    word = singular if count == 1 else (plural_form or f"{singular}s")
    return f"{count} {word}"


def sparkline_points(values: Sequence[float] | None, width: float = 100, height: float = 30,
                     pad: float = 3) -> str:
    """SVG polyline `points` for a price series, scaled to fill the box."""
    clean = [float(v) for v in (values or []) if v is not None and math.isfinite(float(v))]
    if len(clean) < 2:
        return ""
    low, high = min(clean), max(clean)
    span = high - low or 1.0
    step = (width - 2 * pad) / (len(clean) - 1)
    usable = height - 2 * pad
    coords = []
    for index, value in enumerate(clean):
        x = pad + index * step
        y = pad + (usable / 2 if high == low else (high - value) / span * usable)
        coords.append(f"{x:.1f},{y:.1f}")
    return " ".join(coords)


def bar_width(value: object, scale: object, minimum: float = 2.0) -> float:
    """Bar length in percent of the track for |value| relative to |scale|."""
    number = _to_decimal(value)
    largest = _to_decimal(scale)
    if number is None or largest is None or largest == 0:
        return 0.0
    share = float(abs(number) / abs(largest)) * 100
    if share == 0:
        return 0.0
    return round(min(100.0, max(minimum, share)), 2)


def conic_stops(weights: Iterable[float], colors: Sequence[str]) -> str:
    """CSS conic-gradient stops so each weight gets a slice of the donut."""
    stops = []
    start = 0.0
    for index, weight in enumerate(weights):
        end = min(100.0, start + float(weight) * 100)
        color = colors[index % len(colors)]
        stops.append(f"{color} {start:.2f}% {end:.2f}%")
        start = end
    if start < 100.0:
        stops.append(f"var(--track) {start:.2f}% 100%")
    return ", ".join(stops)


FILTERS = {
    "money": money,
    "signed_money": signed_money,
    "price": price,
    "pct": pct,
    "pct_plain": pct_plain,
    "points": points,
    "tone": tone,
    "long_date": long_date,
    "sector_slug": sector_slug,
    "web_url": web_url,
    "risk_target": risk_target,
}

GLOBALS = {
    "plural": plural,
    "sparkline_points": sparkline_points,
    "bar_width": bar_width,
    "conic_stops": conic_stops,
}


def register(app) -> None:
    app.jinja_env.filters.update(FILTERS)
    app.jinja_env.globals.update(GLOBALS)
