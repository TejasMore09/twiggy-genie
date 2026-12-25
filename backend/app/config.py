"""Application settings, read once from the environment.

Every text value is stripped. A newline pasted into a hosting dashboard would otherwise
become part of an API key or URL and fail in confusing ways.
"""

import os
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]

# LangGraph installs LangSmith, which can send every message and tool result to its own server
# if one of these is "true". We never want that, so they are switched off here, whatever the
# environment says. `Genie` also switches it off for each turn. See tests/test_no_tracing.py.
TRACING_SWITCHES = (
    "LANGSMITH_TRACING",
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING",
    "LANGCHAIN_TRACING_V2",
)
os.environ.update(dict.fromkeys(TRACING_SWITCHES, "false"))

# The database started by compose.yaml. It accepts local connections without a password.
LOCAL_DATABASE = "127.0.0.1:25432/twiggy"


class BaseTwiggySettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        extra="ignore",
        # A validation error normally prints the input, which here would be every secret.
        hide_input_in_errors=True,
    )

    environment: Literal["development", "production"] = "development"

    @model_validator(mode="before")
    @classmethod
    def strip_text(cls, values: Any) -> Any:
        """Strip every text value and treat blank ones as not set."""
        if not isinstance(values, dict):
            return values
        stripped = {k: v.strip() if isinstance(v, str) else v for k, v in values.items()}
        return {k: v for k, v in stripped.items() if v != ""}

    def require_in_production(self, field: str) -> None:
        """Refuse to start on a local default. Names the variable, never its value."""
        if self.environment == "production" and field not in self.model_fields_set:
            raise ValueError(f"{field.upper()} is not set")


class Settings(BaseTwiggySettings):
    """What the running app needs."""

    # Connects as twiggy_app, which is bound by row-level security.
    database_url: SecretStr = SecretStr(f"postgresql://twiggy_app@{LOCAL_DATABASE}")

    # Hostname clients use to reach this API, without scheme or path.
    # The MCP transport rejects requests for any other host with a 421.
    public_api_host: str = "localhost"

    # Origin of the web app. Browsers calling /mcp from any other origin are rejected.
    web_origin: str = "http://localhost:3000"

    # How many delivery minutes pass in one real minute. Each order keeps the speed it was
    # placed with.
    sim_speed: Annotated[int, Field(ge=1, le=60)] = 6

    # Open-Meteo needs no key. The tests set None, and then nobody is asked for the weather.
    weather_url: str | None = "https://api.open-meteo.com/v1/forecast"

    # Render sets this to the commit it deployed. The eval report names it.
    render_git_commit: str = "local"

    # Without a key the models of that provider are skipped. Everything except Genie's chat
    # works without any.
    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    # In the order they are tried. Each needs an entry in app/agent/llm/models.py.
    llm_models: str = "gemini-3.5-flash-lite,gemini-3.1-flash-lite,openai/gpt-oss-120b"

    @model_validator(mode="after")
    def check_required(self) -> Self:
        self.require_in_production("database_url")
        return self


class MigrationSettings(BaseTwiggySettings):
    """What migrations and the seed need. The app never loads the owner's connection string."""

    migration_database_url: SecretStr = SecretStr(f"postgresql://postgres@{LOCAL_DATABASE}")

    @model_validator(mode="after")
    def check_required(self) -> Self:
        self.require_in_production("migration_database_url")
        return self
