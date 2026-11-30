"""Geometry for the server-rendered risk vs. return scatter plot.

Pure functions: they map StockMetrics to SVG coordinates, axis ticks and label positions,
and the template only draws what they return. No JavaScript or charting library is needed.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from stockfolio.web.formatting import pct, pct_plain, sector_slug

WIDTH = 760
HEIGHT = 430
MARGIN_LEFT = 64
MARGIN_RIGHT = 24
MARGIN_TOP = 18
MARGIN_BOTTOM = 62
FONT_SIZE = 12
CHAR_WIDTH = 7.6
POINT_RADIUS = 6.0
SELECTED_RADIUS = 7.5
RING_GAP = 3.5
DOMAIN_PADDING = 0.04
OUT_OF_BOUNDS_COST = 1e6


@dataclass(frozen=True)
class Tick:
    value: float
    position: float
    label: str


@dataclass(frozen=True)
class ChartPoint:
    ticker: str
    name: str
    sector: str
    sector_slug: str
    volatility: float
    historical_return: float
    x: float
    y: float
    radius: float
    selected: bool
    label_x: float
    label_y: float
    label_anchor: str

    @property
    def ring_radius(self) -> float:
        return self.radius + RING_GAP


@dataclass(frozen=True)
class ScatterChart:
    width: int
    height: int
    left: float
    right: float
    top: float
    bottom: float
    x_ticks: tuple[Tick, ...]
    y_ticks: tuple[Tick, ...]
    zero_y: float
    points: tuple[ChartPoint, ...]
    sectors: tuple[tuple[str, str], ...]

    @property
    def has_selection(self) -> bool:
        return any(point.selected for point in self.points)


def nice_step(span: float, target_ticks: int = 5) -> float:
    """A 1/2/2.5/5 x 10^n step that splits `span` into roughly `target_ticks` intervals."""
    if span <= 0 or not math.isfinite(span):
        return 0.1
    raw = span / target_ticks
    magnitude = 10 ** math.floor(math.log10(raw))
    for factor in (1, 2, 2.5, 5, 10):
        if raw <= factor * magnitude * (1 + 1e-9):
            return factor * magnitude
    return 10 * magnitude


def nice_domain(low: float, high: float, target_ticks: int = 5) -> tuple[float, float, float]:
    """Round [low, high] outwards to whole steps; returns (low, high, step)."""
    if high - low < 1e-9:
        low, high = low - 0.05, high + 0.05
    step = nice_step(high - low, target_ticks)
    return (math.floor(low / step + 1e-9) * step, math.ceil(high / step - 1e-9) * step, step)


def tick_values(low: float, high: float, step: float) -> list[float]:
    count = int(round((high - low) / step))
    return [round(low + index * step, 10) for index in range(count + 1)]


def _decimals(step: float) -> int:
    return 0 if abs(step * 100 - round(step * 100)) < 1e-9 else 1


def scale(value: float, domain_low: float, domain_high: float,
          range_low: float, range_high: float) -> float:
    """Linear map of `value` from the domain to the pixel range."""
    if domain_high == domain_low:
        return (range_low + range_high) / 2
    share = (value - domain_low) / (domain_high - domain_low)
    return range_low + share * (range_high - range_low)


def label_width(text: str) -> float:
    return len(text) * CHAR_WIDTH + 2


def label_box(x: float, y: float, anchor: str, text: str) -> tuple[float, float, float, float]:
    """Approximate bounding box (x0, y0, x1, y1) of a label whose baseline is at y."""
    width = label_width(text)
    if anchor == "start":
        x0 = x
    elif anchor == "end":
        x0 = x - width
    else:
        x0 = x - width / 2
    return (x0, y - FONT_SIZE * 0.82, x0 + width, y + FONT_SIZE * 0.22)


def overlap_area(a: Sequence[float], b: Sequence[float]) -> float:
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    return width * height if width > 0 and height > 0 else 0.0


def _footprint(point: dict) -> float:
    return point["radius"] + (RING_GAP if point["selected"] else 0.0)


def _candidates(radius: float) -> list[tuple[str, float, float]]:
    gap = radius + 5
    return [
        ("start", gap, 4),
        ("end", -gap, 4),
        ("middle", 0, -(radius + 5)),
        ("middle", 0, radius + FONT_SIZE + 1),
        ("start", gap - 2, -radius),
        ("end", -(gap - 2), -radius),
        ("start", gap - 2, radius + FONT_SIZE - 3),
        ("end", -(gap - 2), radius + FONT_SIZE - 3),
    ]


def place_labels(points: list[dict], bounds: tuple[float, float, float, float]) -> None:
    """Greedy label placement: each label takes the free spot with the least overlap.

    Selected points are placed first so they get the clearest positions. Mutates `points`
    by adding label_x, label_y and label_anchor.
    """
    circles = []
    for p in points:
        r = _footprint(p)
        circles.append((p["x"] - r, p["y"] - r, p["x"] + r, p["y"] + r))
    placed: list[tuple[float, float, float, float]] = []
    order = sorted(range(len(points)), key=lambda i: (not points[i]["selected"], points[i]["x"]))
    for index in order:
        point = points[index]
        best = None
        for anchor, dx, dy in _candidates(_footprint(point)):
            x, y = point["x"] + dx, point["y"] + dy
            box = label_box(x, y, anchor, point["ticker"])
            cost = sum(overlap_area(box, other) for other in placed)
            cost += sum(overlap_area(box, circle) for i, circle in enumerate(circles) if i != index)
            if box[0] < bounds[0] or box[2] > bounds[2] or box[1] < bounds[1] or box[3] > bounds[3]:
                cost += OUT_OF_BOUNDS_COST
            if best is None or cost < best[0]:
                best = (cost, x, y, anchor, box)
            if cost == 0:
                break
        _, point["label_x"], point["label_y"], point["label_anchor"], box = best
        placed.append(box)


def risk_return_chart(stocks: Iterable, selected: Iterable[str] = (),
                      width: int = WIDTH, height: int = HEIGHT) -> ScatterChart:
    """Scatter of annualized volatility (x) against historical return (y), one point per stock."""
    stocks = list(stocks)
    chosen = set(selected)
    left, right = MARGIN_LEFT, width - MARGIN_RIGHT
    top, bottom = MARGIN_TOP, height - MARGIN_BOTTOM

    vols = [s.volatility for s in stocks] or [0.0, 1.0]
    rets = [s.historical_return for s in stocks] or [0.0]
    x_low, x_high = min(vols), max(vols)
    y_low, y_high = min(min(rets), 0.0), max(max(rets), 0.0)
    x_pad = (x_high - x_low) * DOMAIN_PADDING
    y_pad = (y_high - y_low) * DOMAIN_PADDING
    x_low, x_high, x_step = nice_domain(max(0.0, x_low - x_pad), x_high + x_pad)
    y_low, y_high, y_step = nice_domain(y_low - y_pad if y_low < 0 else 0.0,
                                        y_high + y_pad if y_high > 0 else 0.0)

    x_digits, y_digits = _decimals(x_step), _decimals(y_step)
    x_ticks = tuple(
        Tick(v, round(scale(v, x_low, x_high, left, right), 2), pct_plain(v, x_digits))
        for v in tick_values(x_low, x_high, x_step)
    )
    y_ticks = tuple(
        Tick(v, round(scale(v, y_low, y_high, bottom, top), 2), pct(v, y_digits))
        for v in tick_values(y_low, y_high, y_step)
    )

    raw_points = [
        {
            "ticker": s.ticker,
            "name": s.name,
            "sector": s.sector,
            "sector_slug": sector_slug(s.sector),
            "volatility": s.volatility,
            "historical_return": s.historical_return,
            "x": round(scale(s.volatility, x_low, x_high, left, right), 2),
            "y": round(scale(s.historical_return, y_low, y_high, bottom, top), 2),
            "radius": SELECTED_RADIUS if s.ticker in chosen else POINT_RADIUS,
            "selected": s.ticker in chosen,
        }
        for s in stocks
    ]
    place_labels(raw_points, (left, top, right, bottom))
    points = tuple(
        ChartPoint(**{**p, "label_x": round(p["label_x"], 2), "label_y": round(p["label_y"], 2)})
        for p in sorted(raw_points, key=lambda p: p["selected"])
    )

    sectors: dict[str, str] = {}
    for s in stocks:
        sectors.setdefault(s.sector, sector_slug(s.sector))

    return ScatterChart(
        width=width,
        height=height,
        left=left,
        right=right,
        top=top,
        bottom=bottom,
        x_ticks=x_ticks,
        y_ticks=y_ticks,
        zero_y=round(scale(0.0, y_low, y_high, bottom, top), 2),
        points=points,
        sectors=tuple(sectors.items()),
    )
