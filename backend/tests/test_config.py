import pytest

from app.config import Settings


def test_values_are_stripped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUBLIC_API_HOST", "  api.example.com\n")
    monkeypatch.setenv("SKELETON_MCP_TOKEN", "secret\r\n")
    settings = Settings(_env_file=None)
    assert settings.public_api_host == "api.example.com"
    assert settings.skeleton_mcp_token is not None
    assert settings.skeleton_mcp_token.get_secret_value() == "secret"


def test_blank_token_counts_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SKELETON_MCP_TOKEN", "  \n")
    assert Settings(_env_file=None).skeleton_mcp_token is None


def test_secrets_are_not_printed(settings: Settings) -> None:
    assert "test-token" not in repr(settings)
