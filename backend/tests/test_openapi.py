from scripts.write_openapi import PATH, openapi_text


def test_the_web_app_knows_the_current_api() -> None:
    hint = "Run: uv run python -m scripts.write_openapi, then npm run types in web/"
    assert PATH.read_text(encoding="utf-8") == openapi_text(), hint
