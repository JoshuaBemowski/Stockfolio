"""HTML pages and JSON endpoints. Routes only translate HTTP <-> PortfolioService calls."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict

from flask import Blueprint, current_app, jsonify, render_template, request

from stockfolio import config
from stockfolio.models import ValidationError
from stockfolio.web.formatting import points, tone

SERVICE_KEY = "stockfolio.service"
DEFAULT_PROFILE = "balanced"
SPARKLINE_POINTS = 52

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


def analysis_context(service) -> dict:
    stocks = service.stock_analysis()
    return {
        "dataset": service.dataset_info(),
        "stocks": stocks,
        "sparklines": service.price_history(SPARKLINE_POINTS),
        "sectors": sector_summary(stocks),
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
    return render_template(
        "portfolio.html",
        suggestion=suggestion,
        form=form,
        profiles=service.profiles(),
        retry_amount=f"{suggestion.amount:.2f}",
        selected=[holding.ticker for holding in suggestion.holdings],
        comparisons=comparison_rows(suggestion),
        comparison_notes=comparison_sentences(suggestion),
        **analysis_context(service),
    )


@bp.get("/methodology")
def methodology():
    service = get_service()
    return render_template("methodology.html", dataset=service.dataset_info(),
                           profiles=service.profiles())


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
