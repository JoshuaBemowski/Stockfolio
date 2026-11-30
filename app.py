"""Entry point: `python app.py`, `flask --app app run`, or `gunicorn app:app`."""

import os

from stockfolio.web import create_app

app = create_app()

if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8742")),
        debug=False,
    )
