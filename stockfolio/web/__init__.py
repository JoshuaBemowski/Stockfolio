"""Presentation layer: Flask app factory, HTML pages and the JSON API."""

from __future__ import annotations

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from stockfolio import __version__, config
from stockfolio.web import formatting
from stockfolio.web.routes import SERVICE_KEY, bp, get_service

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "script-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
}

ERROR_MESSAGES = {
    404: ("Page not found", "We couldn't find the page you asked for. It may have moved, "
                            "or the address may be mistyped."),
    405: ("Method not allowed", "This page only supports regular links and the portfolio form."),
    500: ("Something went wrong", "The app hit an unexpected problem while preparing this page. "
                                  "Please try again; if it keeps happening, check the server log."),
}


def create_app(service=None) -> Flask:
    """Build the Flask app. Pass a service to inject a test double or a custom data source."""
    if service is None:
        from stockfolio.service import PortfolioService

        service = PortfolioService()

    app = Flask(__name__)
    app.extensions[SERVICE_KEY] = service
    app.json.sort_keys = False
    app.jinja_env.trim_blocks = True
    app.jinja_env.lstrip_blocks = True
    formatting.register(app)
    app.jinja_env.globals["rules"] = config
    app.register_blueprint(bp)

    app.context_processor(_layout_context)
    app.after_request(_add_security_headers)
    app.register_error_handler(HTTPException, _handle_http_error)
    return app


def _layout_context() -> dict:
    try:
        dataset = get_service().dataset_info()
    except Exception:
        dataset = None
    return {"layout_dataset": dataset, "app_version": __version__}


def _add_security_headers(response):
    for header, value in SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    return response


def _handle_http_error(error: HTTPException):
    code = error.code or 500
    title, message = ERROR_MESSAGES.get(code, (error.name, error.description))
    allowed = getattr(error, "valid_methods", None)
    headers = {"Allow": ", ".join(allowed)} if allowed else {}
    if request.path.startswith("/api/") or request.path == "/healthz":
        return jsonify(error=title, message=message, status=code), code, headers
    page = render_template("error.html", code=code, title=title, message=message)
    return page, code, headers
