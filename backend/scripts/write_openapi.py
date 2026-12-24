"""Write the description of our REST API to web/openapi.json.

    uv run python -m scripts.write_openapi

`npm run types` in web/ turns it into TypeScript types. If a route changes and this file does
not, tests/test_openapi.py fails, so the web app cannot fall behind unnoticed.
"""

import json
from pathlib import Path

from app.main import create_app

PATH = Path(__file__).resolve().parents[2] / "web" / "openapi.json"


def openapi_text() -> str:
    return json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    PATH.write_text(openapi_text(), encoding="utf-8", newline="\n")
    print(f"wrote {PATH}")
