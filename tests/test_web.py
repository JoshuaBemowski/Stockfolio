"""Presentation-layer tests: pages, JSON API, error handling, security headers, filters."""

from __future__ import annotations

import re

import pytest
from flask import Flask
from markupsafe import escape

from stockfolio import config
from stockfolio.web import charts, create_app, formatting
from stockfolio.web.routes import (
    SERVICE_KEY,
    difference_sentence,
    profile_rows,
    risk_order_note,
    risk_return_takeaway,
)

PROFILE_KEYS = list(config.RISK_PROFILES)
POINT_PATTERN = re.compile(
    r'<g class="pt sector-color--([\w-]+)( is-selected)?" data-ticker="(\w+)">'
)
EXPECTED_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


@pytest.fixture
def app(fake_service):
    app = create_app(service=fake_service)
    app.config.update(TESTING=True)
    return app


@pytest.fixture
def client(app):
    return app.test_client()


def page(response) -> str:
    return response.get_data(as_text=True)


def esc(text: str) -> str:
    return str(escape(text))


def checked_profiles(text: str) -> list[str]:
    return re.findall(r'name="profile" value="(\w+)" checked', text)


def chart_points(text: str) -> dict[str, tuple[str, bool]]:
    return {ticker: (slug, bool(chosen)) for slug, chosen, ticker in POINT_PATTERN.findall(text)}


def profile_compare_rows(text: str) -> list[str]:
    return re.findall(r'<tr class="profile-compare-row[^"]*">.*?</tr>', text, flags=re.S)


# ---------------------------------------------------------------- home page

def test_home_renders_form_with_all_profiles(client, fake_service):
    response = client.get("/")
    text = page(response)

    assert response.status_code == 200
    assert response.mimetype == "text/html"
    assert re.search(r'<form[^>]*method="get"[^>]*action="/portfolio"[^>]*novalidate', text)
    assert '<label class="field__label" for="amount">Investment amount</label>' in text
    assert 'inputmode="decimal"' in text
    assert 'placeholder="10,000"' in text
    assert "<fieldset" in text and "<legend" in text
    assert "Suggest my portfolio" in text
    for profile in fake_service.profiles():
        assert f'value="{profile.key}"' in text
        assert esc(profile.label) in text
        assert esc(profile.summary) in text
        assert esc(profile.weighting_label) in text
        assert f"Targets {formatting.risk_target(profile.target_risk)}" in text
        assert f"left: {round(profile.target_risk * 100, 1)}%;" in text
    assert checked_profiles(text) == ["balanced"]


def test_home_lists_every_stock_in_the_analysis_table(client, fake_repo):
    text = page(client.get("/"))

    assert 'id="analysis"' in text
    assert "<caption" in text and 'scope="col"' in text
    for stock in fake_repo.load_stocks():
        assert f'<span class="ticker">{stock.ticker}</span>' in text
        assert esc(stock.name) in text
        assert f'data-sector="{stock.sector}"' in text
    assert text.count("<polyline") == len(fake_repo.load_stocks())
    assert "+50.00%" in text
    assert "-25.00%" in text


def test_home_has_risk_return_scatter_with_one_point_per_stock(client, fake_repo):
    text = page(client.get("/"))
    stocks = fake_repo.load_stocks()
    points = chart_points(text)

    assert '<svg class="chart" viewBox="0 0 760 430" role="img"' in text
    assert 'aria-labelledby="risk-return-title risk-return-desc"' in text
    assert '<title id="risk-return-title">Risk vs. return for 8 stocks</title>' in text
    assert '<desc id="risk-return-desc">' in text
    assert text.count('class="pt ') == len(stocks)
    assert set(points) == {stock.ticker for stock in stocks}
    for stock in stocks:
        assert points[stock.ticker] == (formatting.sector_slug(stock.sector), False)
        assert re.search(rf'<text class="pt__label"[^>]*>{stock.ticker}</text>', text)
    assert "is-selected" not in "".join(re.findall(r'<g class="pt [^"]*"', text))
    assert 'class="chart__zero"' in text
    assert 'class="is-zero">0%</text>' in text
    assert "Annualized volatility" in text and "Historical return" in text
    assert "Data shown in the risk vs. return chart:" in text
    assert "<li>AAA (Alpha Tech Inc., Technology): volatility " in text
    assert "historical return +50.00%." in text
    assert '<span class="chart-legend__dot sector-color--technology"' in text
    assert "In your portfolio</li>" not in text


def test_home_shows_how_it_works_and_sector_summary(client, fake_repo):
    text = page(client.get("/"))

    assert "How it works" in text
    assert "Score by your risk profile" in text
    assert "Pick 4 stocks across sectors" in text
    assert "Analyze 8 stocks" in text
    assert "Technology</span><span class=\"sector-chip__count num\">2 stocks" in text
    assert "Utilities</span><span class=\"sector-chip__count num\">1 stock<" in text


def test_layout_has_banner_nav_and_footer(client, fake_service):
    text = page(client.get("/"))
    dataset = fake_service.dataset_info()

    assert "Stockfolio" in text
    assert "Learn how return, risk, and diversification shape a portfolio" in text
    assert "Educational tool only — not financial advice." in text
    assert "No trades are placed. Past performance does not predict future results." in text
    assert 'href="/#analysis"' in text and 'href="/methodology"' in text
    assert dataset.source in text
    assert formatting.long_date(dataset.start_date) in text
    assert formatting.long_date(dataset.end_date) in text
    assert ("No AI is used at runtime: every number comes from deterministic calculations "
            "on historical data.") in text


def test_pages_use_no_inline_scripts(client):
    for url in ("/", "/portfolio?amount=10000&profile=growth", "/methodology", "/missing"):
        text = page(client.get(url))
        assert re.findall(r"<script(?![^>]*\bsrc=)", text) == []
        assert not re.search(r'<(?:link|script)[^>]+(?:href|src)="(?:https?:)?//', text)


def test_static_assets_are_served(client):
    css = client.get("/static/css/stockfolio.css")
    js = client.get("/static/js/stockfolio.js")
    assert css.status_code == 200 and "tabular-nums" in page(css)
    assert js.status_code == 200 and "data-sortable" in page(js)
    css.close()
    js.close()


# ---------------------------------------------------------------- results page

@pytest.mark.parametrize("profile", PROFILE_KEYS)
def test_portfolio_page_shows_suggestion(client, fake_service, profile):
    response = client.get(f"/portfolio?amount=10000&profile={profile}")
    text = page(response)
    suggestion = fake_service.suggest("10000", profile)

    assert response.status_code == 200
    assert text.count('class="holding-row"') == 4
    assert text.count('class="is-selected"') == 4
    assert "100.00%" in text
    assert "$10,000.00" in text
    assert formatting.money(suggestion.final_value) in text
    assert formatting.pct(suggestion.portfolio_return) in text
    assert formatting.signed_money(suggestion.gain) in text
    assert formatting.pct_plain(suggestion.portfolio_volatility) in text
    assert f"{len(suggestion.sectors)} sectors" in text
    for holding in suggestion.holdings:
        assert f"{holding.ticker}</span>" in text
        assert formatting.pct_plain(holding.weight) in text
        assert formatting.money(holding.amount) in text
        assert esc(holding.reason) in text
    assert esc(suggestion.profile.description) in text
    for paragraph in suggestion.profile_explanation + suggestion.selection_explanation:
        assert esc(paragraph) in text
    assert esc(suggestion.disclaimer) in text


@pytest.mark.parametrize("profile", PROFILE_KEYS)
def test_portfolio_page_has_comparison_section(client, fake_service, profile):
    text = page(client.get(f"/portfolio?amount=10000&profile={profile}"))
    suggestion = fake_service.suggest("10000", profile)

    assert 'id="compare-title"' in text
    assert esc(suggestion.equal_weight.label) in text
    assert esc(suggestion.universe_equal_weight.label) in text
    assert formatting.money(suggestion.equal_weight.final_value) in text
    assert formatting.money(suggestion.universe_equal_weight.final_value) in text
    assert "Your suggested weighting returned" in text
    assert "splitting the same four stocks equally" in text


@pytest.mark.parametrize("profile", PROFILE_KEYS)
def test_portfolio_page_compares_the_three_profiles(client, fake_service, profile):
    text = page(client.get(f"/portfolio?amount=10000&profile={profile}"))
    rows = profile_compare_rows(text)
    current = [row for row in rows if 'class="profile-compare-row is-current"' in row]
    labels = {p.key: p.label for p in fake_service.profiles()}

    assert "Compare the three profiles" in text
    assert 'id="profile-compare"' in text
    assert len(rows) == len(PROFILE_KEYS)
    assert len(current) == 1
    assert esc(labels[profile]) in current[0]
    assert "Your choice" in current[0]
    assert text.count("Your choice") == 1
    for key, row in zip(PROFILE_KEYS, rows, strict=True):
        other = fake_service.suggest("10000", key)
        assert esc(labels[key]) in row
        for holding in other.holdings:
            assert f'<span class="ticker-chip">{holding.ticker}</span>' in row
        assert formatting.pct(other.portfolio_return) in row
        assert formatting.money(other.final_value) in row
        assert formatting.pct_plain(other.portfolio_volatility) in row
        assert formatting.pct_plain(other.weighted_avg_volatility) in row
        link = f'href="/portfolio?amount=10000.00&amp;profile={key}"'
        assert (link in row) is (key != profile)
    comparison = profile_rows(fake_service, "10000")
    assert esc(risk_return_takeaway(comparison)) in text
    assert esc(risk_order_note(comparison)) in text


def test_profile_rows_reuse_the_current_suggestion(fake_service):
    calls = []

    class CountingService:
        def profiles(self):
            return fake_service.profiles()

        def suggest(self, amount, key):
            calls.append(key)
            return fake_service.suggest(amount, key)

    current = fake_service.suggest("5000", "growth")
    rows = profile_rows(CountingService(), "5000", current=current)

    assert [row["key"] for row in rows] == PROFILE_KEYS
    assert calls == ["conservative", "balanced"]
    assert rows[2]["tickers"] == [h.ticker for h in current.holdings]
    assert rows[2]["final_value"] == current.final_value
    assert all(row["scale"] == max(r["portfolio_volatility"] for r in rows) for row in rows)


@pytest.mark.parametrize("profile", PROFILE_KEYS)
def test_portfolio_page_scatter_emphasizes_selected_stocks(client, fake_service, fake_repo,
                                                           profile):
    text = page(client.get(f"/portfolio?amount=10000&profile={profile}"))
    selected = {h.ticker for h in fake_service.suggest("10000", profile).holdings}
    points = chart_points(text)

    assert '<svg class="chart chart--has-selection"' in text
    assert set(points) == {stock.ticker for stock in fake_repo.load_stocks()}
    assert {ticker for ticker, (_, is_selected) in points.items() if is_selected} == selected
    assert text.count('<circle class="pt__ring"') == len(selected)
    assert "drawn larger with an outline and the others are faded" in text
    assert "In your portfolio</li>" in text
    assert text.count(", in your portfolio.</li>") == len(selected)
    ordered = list(points)
    assert all(points[t][1] for t in ordered[-len(selected):])


@pytest.mark.parametrize("profile", PROFILE_KEYS)
def test_portfolio_page_shows_ten_percent_scenario(client, profile):
    text = page(client.get(f"/portfolio?amount=10000&profile={profile}"))

    assert "What if every selected stock fell 10%?" in text
    assert "-$1,000.00" in text
    assert "$9,000.00" in text
    assert "diversification cannot soften this loss" in text
    assert ("Diversification reduces company-specific risk, not market-wide (systematic) risk."
            in text)


def test_scenario_lines_match_the_service(client, fake_service):
    text = page(client.get("/portfolio?amount=1234.56&profile=balanced"))
    scenario = fake_service.suggest("1234.56", "balanced").scenario

    assert formatting.money(scenario.starting_value) == "$1,234.56"
    assert formatting.money(-scenario.estimated_loss) in text
    assert formatting.money(scenario.remaining_value) in text
    for line in scenario.lines:
        assert formatting.money(-line.loss) in text
        assert formatting.money(line.remaining) in text


def test_portfolio_page_keeps_typed_amount_and_offers_other_profiles(client):
    text = page(client.get("/portfolio?amount=%2412%2C500&profile=Growth"))

    assert 'value="$12,500"' in text
    assert checked_profiles(text) == ["growth"]
    assert "$12,500.00" in text
    for key in PROFILE_KEYS:
        assert f"/portfolio?amount=12500.00&amp;profile={key}" in text
    assert "Try Conservative" in text and "Try Balanced" in text and "Try Growth" in text


# ---------------------------------------------------------------- validation errors

@pytest.mark.parametrize(
    ("query", "field", "message"),
    [
        ("amount=&profile=balanced", "amount", "Enter an investment amount."),
        ("amount=%20%20&profile=balanced", "amount", "Enter an investment amount."),
        ("profile=balanced", "amount", "Enter an investment amount."),
        ("amount=-50&profile=balanced", "amount", "The amount must be greater than $0."),
        ("amount=0&profile=balanced", "amount", "The amount must be greater than $0."),
        ("amount=abc&profile=balanced", "amount",
         "Enter the amount as a number, for example 10000."),
        ("amount=1000&profile=", "profile", "Choose a risk profile."),
        ("amount=1000", "profile", "Choose a risk profile."),
        ("amount=1000&profile=aggressive", "profile", "Choose Conservative, Balanced, or Growth."),
    ],
)
def test_invalid_input_rerenders_form_with_field_error(client, query, field, message):
    response = client.get(f"/portfolio?{query}")
    text = page(response)

    assert response.status_code == 400
    assert 'role="alert"' in text
    assert esc(message) in text
    assert f'id="{field}-error"' in text
    assert 'aria-invalid="true"' in text
    assert "<title>Error: " in text
    assert 'class="holding-row"' not in text
    assert 'id="analysis"' in text


def test_invalid_amount_preserves_typed_value_and_profile(client):
    text = page(client.get("/portfolio?amount=12abc&profile=growth"))

    assert 'value="12abc"' in text
    assert checked_profiles(text) == ["growth"]
    assert re.search(r'id="amount"[^>]*aria-describedby="amount-hint amount-error"', text)
    assert '<a href="#amount">' in text


def test_invalid_profile_preserves_amount_and_selects_nothing(client):
    text = page(client.get("/portfolio?amount=2500&profile=yolo"))

    assert 'value="2500"' in text
    assert checked_profiles(text) == []
    assert 'aria-describedby="profile-error"' in text
    assert '<a href="#profile-conservative">' in text


def test_both_errors_are_reported_together(client):
    text = page(client.get("/portfolio?amount=&profile="))

    assert "Enter an investment amount." in text
    assert "Choose a risk profile." in text
    assert "Please check your answers" in text


def test_user_input_is_html_escaped(client):
    payload = "<script>alert(1)</script>"
    response = client.get("/portfolio", query_string={"amount": payload, "profile": '"><b>x</b>'})
    text = page(response)

    assert response.status_code == 400
    assert payload not in text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in text
    assert "<b>x</b>" not in text


# ---------------------------------------------------------------- methodology

def test_methodology_page_explains_data_formulas_and_profiles(client, fake_service):
    response = client.get("/methodology")
    text = page(response)
    dataset = fake_service.dataset_info()

    assert response.status_code == 200
    assert formatting.long_date(dataset.start_date) in text
    assert formatting.long_date(dataset.end_date) in text
    assert f"{dataset.ticker_count} stocks in {dataset.sector_count} sectors" in text
    assert "Adjusted close" in text
    assert "docs/DATA.md" in text
    assert "stdev(daily returns)" in text
    assert "rank_pct = (rank − 1) ÷ (<var>n</var> − 1)" in text
    assert ("score = <var>α</var> × return_rank − (1 − <var>α</var>) × "
            "|volatility_rank − <var>τ</var>|") in text
    assert "portfolio return = Σ" in text
    assert "final value = amount × (1 + portfolio return)" in text
    assert "max drawdown" in text
    assert "between 10% and 40%" in text
    for heading in ("Profile", "Target risk (τ)", "Return appetite (α)", "Weighting rule"):
        assert re.search(rf'<th scope="col"[^>]*>{re.escape(heading)}</th>', text)
    for profile in fake_service.profiles():
        assert f'<span class="profile-label">{esc(profile.label)}</span>' in text
        assert (f'<span class="num">{profile.target_risk:.2f}</span> — targets '
                f"{formatting.risk_target(profile.target_risk)}") in text
        assert f"{profile.return_appetite:.2f}" in text
        assert esc(profile.weighting_label) in text
    assert "Past performance does not predict future results." in text
    assert "does not call any AI service" in text


def test_methodology_page_shows_live_calibration_check(client, fake_service):
    text = page(client.get("/methodology"))
    rows = profile_rows(fake_service, "10000")

    assert "Calibration" in text
    assert 'id="calibration"' in text
    assert len(profile_compare_rows(text)) == len(PROFILE_KEYS)
    assert "is-current" not in text
    assert esc(risk_order_note(rows)) in text
    assert esc(risk_return_takeaway(rows)) in text
    for row in rows:
        assert formatting.pct_plain(row["portfolio_volatility"]) in text


# ---------------------------------------------------------------- JSON API

def test_api_stocks_returns_dataset_and_metrics(client, fake_repo):
    response = client.get("/api/stocks")
    data = response.get_json()

    assert response.status_code == 200
    assert response.mimetype == "application/json"
    assert set(data) == {"dataset", "stocks"}
    assert data["dataset"]["ticker_count"] == 8
    assert [s["ticker"] for s in data["stocks"]] == [s.ticker for s in fake_repo.load_stocks()]
    first = data["stocks"][0]
    metric_keys = {"historical_return", "volatility", "max_drawdown", "start_price", "end_price"}
    assert metric_keys <= set(first)
    assert first["historical_return"] == pytest.approx(0.5)


def test_api_profiles_lists_three_profiles(client):
    data = client.get("/api/profiles").get_json()

    assert [p["key"] for p in data["profiles"]] == PROFILE_KEYS
    for profile in data["profiles"]:
        assert profile["return_appetite"] == config.RISK_PROFILES[profile["key"]]["return_appetite"]
        assert profile["summary"] and profile["weighting_label"]


def test_api_portfolio_returns_suggestion(client, fake_service):
    response = client.get("/api/portfolio?amount=10000&profile=conservative")
    data = response.get_json()
    expected = fake_service.suggest("10000", "conservative")

    assert response.status_code == 200
    assert data["amount"] == 10000
    assert data["profile"]["key"] == "conservative"
    assert len(data["holdings"]) == 4
    assert sum(h["amount"] for h in data["holdings"]) == pytest.approx(10000)
    assert sum(h["weight"] for h in data["holdings"]) == pytest.approx(1)
    assert [h["ticker"] for h in data["holdings"]] == [h.ticker for h in expected.holdings]
    assert data["scenario"]["estimated_loss"] == pytest.approx(1000)
    assert data["final_value"] == pytest.approx(expected.final_value)
    assert {"equal_weight", "universe_equal_weight", "disclaimer", "dataset"} <= set(data)


@pytest.mark.parametrize(
    ("query", "errors"),
    [
        ("amount=abc&profile=growth", {"amount"}),
        ("amount=100&profile=risky", {"profile"}),
        ("", {"amount", "profile"}),
    ],
)
def test_api_portfolio_reports_validation_errors(client, query, errors):
    response = client.get(f"/api/portfolio?{query}")

    assert response.status_code == 400
    assert response.mimetype == "application/json"
    assert set(response.get_json()["errors"]) == errors


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


# ---------------------------------------------------------------- errors and headers

def test_unknown_page_returns_friendly_404(client):
    response = client.get("/no-such-page")
    text = page(response)

    assert response.status_code == 404
    assert response.mimetype == "text/html"
    assert "Page not found" in text
    assert 'href="/"' in text


def test_unknown_api_path_returns_json_404(client):
    response = client.get("/api/nope")

    assert response.status_code == 404
    assert response.get_json()["status"] == 404


def test_post_is_not_allowed(client):
    response = client.post("/portfolio", data={"amount": "100", "profile": "growth"})

    assert response.status_code == 405
    assert "GET" in response.headers["Allow"]


class BrokenService:
    def __getattr__(self, name):
        def fail(*args, **kwargs):
            raise RuntimeError("boom")
        return fail


def test_unexpected_errors_render_friendly_500():
    app = create_app(service=BrokenService())
    client = app.test_client()

    html_response = client.get("/methodology")
    json_response = client.get("/api/stocks")

    assert html_response.status_code == 500
    assert "Something went wrong" in page(html_response)
    assert "boom" not in page(html_response)
    assert json_response.status_code == 500
    assert json_response.get_json()["status"] == 500


@pytest.mark.parametrize(
    "url", ["/", "/portfolio?amount=100&profile=growth", "/portfolio?amount=x", "/methodology",
            "/api/stocks", "/healthz", "/missing"],
)
def test_security_headers_on_every_response(client, url):
    response = client.get(url)

    for header, value in EXPECTED_HEADERS.items():
        assert response.headers[header] == value
    csp = response.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp
    assert "script-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "form-action 'self'" in csp


def test_create_app_builds_default_service(monkeypatch, fake_service):
    import stockfolio.service as service_module

    monkeypatch.setattr(service_module, "PortfolioService", lambda: fake_service)
    app = create_app()

    assert isinstance(app, Flask)
    assert app.extensions[SERVICE_KEY] is fake_service
    assert not app.debug


def test_real_dataset_pages_render(real_service):
    client = create_app(service=real_service).test_client()

    home = client.get("/")
    result = client.get("/portfolio?amount=10000&profile=growth")

    assert home.status_code == 200
    assert page(home).count("<polyline") == len(config.UNIVERSE)
    assert result.status_code == 200
    assert page(result).count('class="holding-row"') == config.PORTFOLIO_SIZE


# ---------------------------------------------------------------- formatting filters

def test_filters_are_registered(app):
    for name in ("money", "pct", "pct_plain", "price", "signed_money"):
        assert name in app.jinja_env.filters


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (10000, "$10,000.00"),
        (-1000, "-$1,000.00"),
        (0, "$0.00"),
        (-0.001, "$0.00"),
        (1234.565, "$1,234.57"),
        (0.1, "$0.10"),
        (100_000_000, "$100,000,000.00"),
        (None, "—"),
        (float("nan"), "—"),
    ],
)
def test_money(value, expected):
    assert formatting.money(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(1234.5, "+$1,234.50"), (-1000, "-$1,000.00"), (0, "$0.00"), (0.004, "$0.00")],
)
def test_signed_money(value, expected):
    assert formatting.signed_money(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0.1234, "+12.34%"), (-0.031, "-3.10%"), (0, "0.00%"), (0.00004, "0.00%"), (1.5, "+150.00%"),
     (None, "—")],
)
def test_pct(value, expected):
    assert formatting.pct(value) == expected


def test_pct_digits():
    assert formatting.pct(0.5, 0) == "+50%"
    assert formatting.pct_plain(0.1, 0) == "10%"


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0.1234, "12.34%"), (1, "100.00%"), (0.99995, "100.00%"), (-0.031, "-3.10%")],
)
def test_pct_plain(value, expected):
    assert formatting.pct_plain(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"), [(123.454, "$123.45"), (1234.5, "$1,234.50"), (0.5, "$0.50")],
)
def test_price(value, expected):
    assert formatting.price(value) == expected


def test_tone_follows_rounded_sign():
    assert formatting.tone(0.12) == "positive"
    assert formatting.tone(-0.0001) == "negative"
    assert formatting.tone(0.00004) == "neutral"
    assert formatting.tone(0.004, 2) == "neutral"
    assert formatting.tone(None) == "neutral"


def test_points_and_long_date():
    assert formatting.points(0.0321) == "3.21"
    assert formatting.points(-0.0321) == "3.21"
    assert formatting.long_date("2026-11-27") == "Nov 27, 2026"
    assert formatting.long_date("2025-01-02") == "Jan 2, 2025"
    assert formatting.long_date("") == "—"


def test_sector_slug_and_web_url():
    assert formatting.sector_slug("Communication Services") == "communication-services"
    assert formatting.sector_slug("Healthcare") == "healthcare"
    assert formatting.sector_slug("Space Mining") == "other"
    assert formatting.web_url("https://github.com/ranaroussi/yfinance") == "https://github.com/ranaroussi/yfinance"
    assert formatting.web_url("javascript:alert(1)") == ""
    assert formatting.web_url(None) == ""


def test_plural():
    assert formatting.plural(1, "sector") == "1 sector"
    assert formatting.plural(4, "sector") == "4 sectors"


def test_sparkline_points_scale_to_the_box():
    coords = formatting.sparkline_points([10, 20, 15], width=100, height=30, pad=3)
    points = [tuple(map(float, pair.split(","))) for pair in coords.split()]

    assert points == [(3.0, 27.0), (50.0, 3.0), (97.0, 15.0)]
    assert formatting.sparkline_points([5]) == ""
    assert formatting.sparkline_points(None) == ""
    assert all(y == 15.0 for _, y in (map(float, p.split(",")) for p in
                                      formatting.sparkline_points([7, 7, 7]).split()))


def test_bar_width_and_conic_stops():
    assert formatting.bar_width(0.05, 0.10) == 50.0
    assert formatting.bar_width(-0.10, 0.10) == 100.0
    assert formatting.bar_width(0.0001, 0.10) == 2.0
    assert formatting.bar_width(0, 0.10) == 0.0
    assert formatting.bar_width(0.05, 0) == 0.0
    stops = formatting.conic_stops([0.25, 0.75], ["red", "blue"])
    assert stops == "red 0.00% 25.00%, blue 25.00% 100.00%"


@pytest.mark.parametrize(
    ("ours", "theirs", "expected"),
    [
        (0.20, 0.15, "returned 5.00 percentage points more than"),
        (0.10, 0.1321, "returned 3.21 percentage points less than"),
        (0.10, 0.10, "returned the same as"),
    ],
)
def test_difference_sentence(ours, theirs, expected):
    assert expected in difference_sentence(ours, theirs, "splitting the same four stocks equally")


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0.0, "the calmest stocks"), (0.3, "calmer-than-average stocks"),
     (0.5, "middle-of-the-pack volatility"), (0.7, "livelier-than-average stocks"),
     (1.0, "the most dynamic stocks"), (None, "—")],
)
def test_risk_target_words(value, expected):
    assert formatting.risk_target(value) == expected


# ---------------------------------------------------------------- profile comparison sentences

def make_row(label, target_risk, volatility, portfolio_return):
    return {"label": label, "target_risk": target_risk, "portfolio_volatility": volatility,
            "portfolio_return": portfolio_return}


def test_takeaway_when_more_risk_earned_more():
    rows = [make_row("Conservative", 0.0, 0.10, 0.05), make_row("Balanced", 0.5, 0.12, 0.08),
            make_row("Growth", 1.0, 0.15, 0.12)]

    assert risk_return_takeaway(rows) == (
        "On this data, taking more risk went with higher past return: Growth's volatility was "
        "15.00% with a +12.00% return, while Conservative's was 10.00% with +5.00%.")


def test_takeaway_when_more_risk_earned_less():
    rows = [make_row("Conservative", 0.0, 0.18, -0.02), make_row("Growth", 1.0, 0.11, 0.07)]

    sentence = risk_return_takeaway(rows)
    assert sentence.startswith("On this data, taking more risk went with lower past return: ")
    assert "Conservative's volatility was 18.00% with a -2.00% return" in sentence
    assert "while Growth's was 11.00% with +7.00%." in sentence


def test_takeaway_when_returns_or_volatility_match():
    same_return = [make_row("Conservative", 0.0, 0.10, 0.05), make_row("Growth", 1.0, 0.2, 0.05)]
    same_risk = [make_row("Conservative", 0.0, 0.10, 0.05), make_row("Growth", 1.0, 0.10, 0.09)]

    assert risk_return_takeaway(same_return).startswith(
        "On this data, taking more risk added no past return: ")
    assert risk_return_takeaway(same_risk).startswith(
        "On this data, every profile ended up with about the same volatility (10.00%)")
    assert risk_return_takeaway(same_risk[:1]) == ""


def test_risk_order_note_follows_target_risk_not_row_order():
    rising = [make_row("Growth", 1.0, 0.15, 0.1), make_row("Conservative", 0.0, 0.10, 0.1),
              make_row("Balanced", 0.5, 0.12, 0.1)]
    broken = [make_row("Conservative", 0.0, 0.13, 0.1), make_row("Balanced", 0.5, 0.12, 0.1),
              make_row("Growth", 1.0, 0.15, 0.1)]

    assert risk_order_note(rising).startswith(
        "Estimated volatility rises from Conservative to Balanced to Growth")
    assert risk_order_note(broken).startswith(
        "On this data the estimated volatilities do not rise steadily from Conservative to "
        "Balanced to Growth")


# ---------------------------------------------------------------- scatter chart geometry

class Metric:
    def __init__(self, ticker, volatility, historical_return, sector="Technology"):
        self.ticker = ticker
        self.name = f"{ticker} Corp."
        self.sector = sector
        self.volatility = volatility
        self.historical_return = historical_return


SPREAD = [
    Metric("AAA", 0.15, 0.30, "Utilities"), Metric("BBB", 0.20, -0.10, "Energy"),
    Metric("CCC", 0.30, 0.10), Metric("DDD", 0.42, 0.45, "Healthcare"),
    Metric("EEE", 0.50, -0.20, "Energy"),
]


@pytest.mark.parametrize(
    ("span", "expected"),
    [(1.0, 0.2), (0.5, 0.1), (0.37, 0.1), (0.24, 0.05), (0.11, 0.025), (12, 2.5), (0, 0.1)],
)
def test_nice_step(span, expected):
    assert charts.nice_step(span) == pytest.approx(expected)


def test_nice_domain_and_ticks_round_outwards():
    low, high, step = charts.nice_domain(0.137, 0.531)

    assert (low, high, step) == pytest.approx((0.1, 0.6, 0.1))
    assert charts.tick_values(low, high, step) == [0.1, 0.2, 0.3, 0.4, 0.5, 0.6]
    flat_low, flat_high, _ = charts.nice_domain(0.2, 0.2)
    assert flat_low < 0.2 < flat_high


def test_scale_maps_linearly_and_handles_flat_domain():
    assert charts.scale(0.5, 0, 1, 100, 300) == 200
    assert charts.scale(0.0, -0.2, 0.6, 400, 0) == pytest.approx(300)
    assert charts.scale(5, 1, 1, 0, 10) == 5


def test_overlap_area():
    assert charts.overlap_area((0, 0, 10, 10), (5, 5, 15, 15)) == 25
    assert charts.overlap_area((0, 0, 10, 10), (10, 0, 20, 10)) == 0


def test_chart_has_one_point_per_stock_inside_the_plot():
    chart = charts.risk_return_chart(SPREAD)

    assert len(chart.points) == len(SPREAD)
    assert not chart.has_selection
    for point in chart.points:
        assert chart.left <= point.x <= chart.right
        assert chart.top <= point.y <= chart.bottom
        assert point.radius == charts.POINT_RADIUS
    by_ticker = {p.ticker: p for p in chart.points}
    assert by_ticker["AAA"].x < by_ticker["CCC"].x < by_ticker["EEE"].x
    assert by_ticker["DDD"].y < by_ticker["AAA"].y < by_ticker["BBB"].y < by_ticker["EEE"].y
    assert chart.sectors == (("Utilities", "utilities"), ("Energy", "energy"),
                             ("Technology", "technology"), ("Healthcare", "healthcare"))


def test_chart_axes_have_percent_ticks_and_a_zero_line():
    chart = charts.risk_return_chart(SPREAD)
    zero = [tick for tick in chart.y_ticks if tick.value == 0]

    assert chart.x_ticks[0].value <= 0.15 and chart.x_ticks[-1].value >= 0.50
    assert chart.y_ticks[0].value <= -0.20 and chart.y_ticks[-1].value >= 0.45
    assert all(tick.label.endswith("%") for tick in chart.x_ticks + chart.y_ticks)
    assert zero and zero[0].label == "0%"
    assert zero[0].position == pytest.approx(chart.zero_y)
    assert chart.x_ticks[0].position == chart.left and chart.x_ticks[-1].position == chart.right
    assert chart.y_ticks[0].position == chart.bottom and chart.y_ticks[-1].position == chart.top
    assert any(tick.label.startswith("+") for tick in chart.y_ticks)


def test_zero_line_is_shown_even_when_every_return_is_positive():
    chart = charts.risk_return_chart([Metric("AAA", 0.2, 0.3), Metric("BBB", 0.3, 0.5)])

    assert chart.y_ticks[0].value == 0
    assert chart.zero_y == chart.bottom


def label_boxes(chart):
    return {p.ticker: charts.label_box(p.label_x, p.label_y, p.label_anchor, p.ticker)
            for p in chart.points}


def test_labels_stay_inside_the_plot_and_do_not_overlap():
    crowded = SPREAD + [Metric("FFF", 0.155, 0.305), Metric("GGG", 0.16, 0.295),
                        Metric("HHH", 0.305, 0.105)]
    chart = charts.risk_return_chart(crowded, selected=["AAA", "CCC"])
    boxes = label_boxes(chart)

    for box in boxes.values():
        assert chart.left <= box[0] and box[2] <= chart.right
        assert chart.top <= box[1] and box[3] <= chart.bottom
    tickers = list(boxes)
    for i, first in enumerate(tickers):
        for second in tickers[i + 1:]:
            assert charts.overlap_area(boxes[first], boxes[second]) == 0, (first, second)
    for point in chart.points:
        r = point.ring_radius if point.selected else point.radius
        dot = (point.x - r, point.y - r, point.x + r, point.y + r)
        assert charts.overlap_area(boxes[point.ticker], dot) == 0


def test_labels_flip_left_at_the_right_edge():
    edge = {"ticker": "EDGE", "x": 190.0, "y": 50.0, "radius": 6.0, "selected": False}
    charts.place_labels([edge], (0, 0, 200, 100))

    assert edge["label_anchor"] == "end"
    assert edge["label_x"] < edge["x"]
    box = charts.label_box(edge["label_x"], edge["label_y"], edge["label_anchor"], "EDGE")
    assert 0 <= box[0] and box[2] <= 200


def test_selected_points_are_larger_ringed_and_drawn_last():
    chart = charts.risk_return_chart(SPREAD, selected=["CCC", "AAA"])

    assert chart.has_selection
    assert [p.selected for p in chart.points] == [False, False, False, True, True]
    assert {p.ticker for p in chart.points if p.selected} == {"AAA", "CCC"}
    selected = next(p for p in chart.points if p.selected)
    assert selected.radius == charts.SELECTED_RADIUS > charts.POINT_RADIUS
    assert selected.ring_radius == pytest.approx(charts.SELECTED_RADIUS + charts.RING_GAP)


def test_chart_handles_no_stocks():
    chart = charts.risk_return_chart([])

    assert chart.points == ()
    assert chart.x_ticks and chart.y_ticks
