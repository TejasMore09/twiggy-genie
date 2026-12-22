import pytest
from pydantic import ValidationError

from app.config import BaseTwiggySettings, MigrationSettings, Settings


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


@pytest.mark.parametrize(
    ("settings_class", "name"),
    [(Settings, "DATABASE_URL"), (MigrationSettings, "MIGRATION_DATABASE_URL")],
)
def test_production_refuses_to_start_without_a_database(
    monkeypatch: pytest.MonkeyPatch, settings_class: type[BaseTwiggySettings], name: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv(name, " \n")
    monkeypatch.setenv("SKELETON_MCP_TOKEN", "do-not-log-me")
    with pytest.raises(ValidationError, match=f"{name} is not set") as error:
        settings_class(_env_file=None)
    assert "do-not-log-me" not in str(error.value)
    monkeypatch.setenv(name, "postgresql://user@host/db")
    settings_class(_env_file=None)
