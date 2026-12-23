import pytest
from pydantic import ValidationError

from app.config import BaseTwiggySettings, MigrationSettings, Settings


def test_values_are_stripped_and_blank_means_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUBLIC_API_HOST", "  api.example.com\n")
    monkeypatch.setenv("WEB_ORIGIN", " \n")
    settings = Settings(_env_file=None)
    assert settings.public_api_host == "api.example.com"
    assert settings.web_origin == "http://localhost:3000"


def test_secrets_are_not_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:do-not-log-me@host/db")
    assert "do-not-log-me" not in repr(Settings(_env_file=None))


@pytest.mark.parametrize(
    ("settings_class", "name"),
    [(Settings, "DATABASE_URL"), (MigrationSettings, "MIGRATION_DATABASE_URL")],
)
def test_production_refuses_to_start_without_a_database(
    monkeypatch: pytest.MonkeyPatch, settings_class: type[BaseTwiggySettings], name: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv(name, " \n")
    monkeypatch.setenv("WEB_ORIGIN", "do-not-log-me")
    with pytest.raises(ValidationError, match=f"{name} is not set") as error:
        settings_class(_env_file=None)
    assert "do-not-log-me" not in str(error.value)
    monkeypatch.setenv(name, "postgresql://user@host/db")
    settings_class(_env_file=None)
