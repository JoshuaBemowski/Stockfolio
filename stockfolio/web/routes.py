"""HTML pages and JSON endpoints. Routes only translate HTTP <-> PortfolioService calls."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from itertools import pairwise

from flask import Blueprint, current_app, jsonify, render_template, request

from stockfolio import config
from stockfolio.models import ValidationError
from stockfolio.web.charts import risk_return_chart
from stockfolio.web.formatting import pct, pct_plain, points, tone

SERVICE_KEY = "stockfolio.service"
DEFAULT_PROFILE = "balanced"
SPARKLINE_POINTS = 52
EXAMPLE_AMOUNT = "10000"

bp = Blueprint("web", __name__)


def get_service():
    return current_app.extensions[SERVICE_KEY]


def known_profile(raw: object) -> str | None:
    """The profile key the user picked, if it is one we offer; used to re-check the radio."""
    key = str(raw or "").strip().lower()
    return key if key in config.RISK_PROFILES else None


def sector_summary(stocks) -> list[tuple[str, int]]:
    counts = Counter(stock.sector for stock in stocks)
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def difference_sentence(ours: float, theirs: float, baseline: str) -> str:
    """Plain-English gap between two returns, e.g. "returned 3.21 percentage points more than"."""
    gap = ours - theirs
    if tone(gap) == "neutral":
        return f"Your suggested weighting returned the same as {baseline}."
    direction = "more" if gap > 0 else "less"
    return (f"Your suggested weighting returned {points(gap)} percentage points "
            f"{direction} than {baseline}.")


def comparison_rows(suggestion) -> list[dict]:
    rows = [
        {
            "key": "suggested",
            "label": f"Your {suggestion.profile.label} portfolio",
            "description": f"The {len(suggestion.holdings)} selected stocks, weighted by the "
                           f"{suggestion.profile.label} rule.",
            "portfolio_return": suggestion.portfolio_return,
            "final_value": suggestion.final_value,
            "gain": suggestion.gain,
        }
    ]
    for key, comparison in (("equal", suggestion.equal_weight),
                            ("universe", suggestion.universe_equal_weight)):
        rows.append({
            "key": key,
            "label": comparison.label,
            "description": comparison.description,
            "portfolio_return": comparison.portfolio_return,
            "final_value": comparison.final_value,
            "gain": comparison.gain,
        })
    scale = max((abs(row["portfolio_return"]) for row in rows), default=0.0)
    for row in rows:
        row["scale"] = scale
    return rows


def number_word(count: int) -> str:
    words = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven",
             8: "eight", 9: "nine", 10: "ten"}
    return words.get(count, str(count))


def comparison_sentences(suggestion) -> list[str]:
    size = len(suggestion.equal_weight.tickers) or len(suggestion.holdings)
    universe = len(suggestion.universe_equal_weight.tickers) or suggestion.dataset.ticker_count
    return [
        difference_sentence(suggestion.portfolio_return, suggestion.equal_weight.portfolio_return,
                            f"splitting the same {number_word(size)} stocks equally"),
        difference_sentence(suggestion.portfolio_return,
                            suggestion.universe_equal_weight.portfolio_return,
                            f"spreading the money equally across all {universe} stocks"),
    ]


def profile_rows(service, amount_raw: object, current=None) -> list[dict]:
    """One row per risk profile for the same amount; reuses `current` for its own profile."""
    rows = []
    for profile in service.profiles():
        if current is not None and profile.key == current.profile.key:
            suggestion = current
        else:
            suggestion = service.suggest(amount_raw, profile.key)
        rows.append({
            "key": profile.key,
            "label": profile.label,
            "target_risk": profile.target_risk,
            "tickers": [holding.ticker for holding in suggestion.holdings],
            "portfolio_return": suggestion.portfolio_return,
            "final_value": suggestion.final_value,
            "portfolio_volatility": suggestion.portfolio_volatility,
            "weighted_avg_volatility": suggestion.weighted_avg_volatility,
        })
    scale = max((row["portfolio_volatility"] for row in rows), default=0.0)
    for row in rows:
        row["scale"] = scale
    return rows


def risk_return_takeaway(rows: list[dict]) -> str:
    """One sentence on whether the riskiest profile also earned the most, phrased from the data."""
    if len(rows) < 2:
        return ""
    calm = min(rows, key=lambda row: row["portfolio_volatility"])
    risky = max(rows, key=lambda row: row["portfolio_volatility"])
    if tone(risky["portfolio_volatility"] - calm["portfolio_volatility"]) == "neutral":
        return (f"On this data, every profile ended up with about the same volatility "
                f"({pct_plain(calm['portfolio_volatility'])}), so this comparison says little "
                f"about risk and return.")
    risky_text = (f"{risky['label']}'s volatility was {pct_plain(risky['portfolio_volatility'])} "
                  f"with a {pct(risky['portfolio_return'])} return")
    calm_text = (f"{calm['label']}'s was {pct_plain(calm['portfolio_volatility'])} "
                 f"with {pct(calm['portfolio_return'])}")
    gap = tone(risky["portfolio_return"] - calm["portfolio_return"])
    if gap == "positive":
        lead = "On this data, taking more risk went with higher past return"
    elif gap == "negative":
        lead = "On this data, taking more risk went with lower past return"
    else:
        lead = "On this data, taking more risk added no past return"
    return f"{lead}: {risky_text}, while {calm_text}."


def risk_order_note(rows: list[dict]) -> str:
    """Whether estimated volatility rises with each profile's target risk on this data."""
    ordered = sorted(rows, key=lambda row: row["target_risk"])
    labels = " to ".join(row["label"] for row in ordered)
    vols = [row["portfolio_volatility"] for row in ordered]
    if all(tone(later - earlier) == "positive" for earlier, later in pairwise(vols)):
        return (f"Estimated volatility rises from {labels}, which is what the risk targets were "
                f"calibrated to do on this dataset.")
    return (f"On this data the estimated volatilities do not rise steadily from {labels}, "
            f"so the calibration's intended risk order does not hold here.")


def analysis_context(service, selected=()) -> dict:
    stocks = service.stock_analysis()
    return {
        "dataset": service.dataset_info(),
        "stocks": stocks,
        "sparklines": service.price_history(SPARKLINE_POINTS),
        "sectors": sector_summary(stocks),
        "chart": risk_return_chart(stocks, selected),
    }


def render_form_page(amount: str, profile: str | None, errors: dict[str, str], status: int = 200):
    service = get_service()
    form = {"amount": amount, "profile": profile, "errors": errors}
    page = render_template("index.html", form=form, profiles=service.profiles(),
                           **analysis_context(service))
    return page, status


@bp.get("/")
def index():
    return render_form_page(amount="", profile=DEFAULT_PROFILE, errors={})


@bp.get("/portfolio")
def portfolio():
    amount_raw = request.args.get("amount", "")
    profile_raw = request.args.get("profile", "")
    service = get_service()
    try:
        suggestion = service.suggest(amount_raw, profile_raw)
    except ValidationError as error:
        return render_form_page(amount=amount_raw, profile=known_profile(profile_raw),
                                errors=error.errors, status=400)

    form = {"amount": amount_raw.strip(), "profile": suggestion.profile.key, "errors": {}}
    selected = [holding.ticker for holding in suggestion.holdings]
    profile_comparison = profile_rows(service, amount_raw, current=suggestion)
    return render_template(
        "portfolio.html",
        suggestion=suggestion,
        form=form,
        profiles=service.profiles(),
        retry_amount=f"{suggestion.amount:.2f}",
        selected=selected,
        comparisons=comparison_rows(suggestion),
        comparison_notes=comparison_sentences(suggestion),
        profile_comparison=profile_comparison,
        profile_notes=[risk_return_takeaway(profile_comparison),
                       risk_order_note(profile_comparison)],
        **analysis_context(service, selected),
    )


@bp.get("/methodology")
def methodology():
    service = get_service()
    calibration = profile_rows(service, EXAMPLE_AMOUNT)
    return render_template("methodology.html", dataset=service.dataset_info(),
                           profiles=service.profiles(), calibration=calibration,
                           calibration_notes=[risk_order_note(calibration),
                                              risk_return_takeaway(calibration)],
                           example_amount=float(EXAMPLE_AMOUNT))


@bp.get("/api/stocks")
def api_stocks():
    service = get_service()
    return jsonify({
        "dataset": asdict(service.dataset_info()),
        "stocks": [asdict(metrics) for metrics in service.stock_analysis()],
    })


@bp.get("/api/profiles")
def api_profiles():
    return jsonify({"profiles": [asdict(profile) for profile in get_service().profiles()]})


@bp.get("/api/portfolio")
def api_portfolio():
    try:
        suggestion = get_service().suggest(request.args.get("amount", ""),
                                           request.args.get("profile", ""))
    except ValidationError as error:
        return jsonify({"errors": error.errors}), 400
    return jsonify(suggestion.to_dict())


@bp.get("/healthz")
def healthz():
    return jsonify({"status": "ok"})
