"""Application settings, read once from the environment.

Every text value is stripped. A newline pasted into a hosting dashboard would otherwise
become part of an API key or URL and fail in confusing ways.
"""

from pathlib import Path
from typing import Any, Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    environment: Literal["development", "production"] = "development"

    # Hostname clients use to reach this API, without scheme or path.
    # The MCP transport rejects requests for any other host with a 421.
    public_api_host: str = "localhost"

    # Origin of the web app. Browsers calling /mcp from any other origin are rejected.
    web_origin: str = "http://localhost:3000"

    # Skeleton only: one fixed token until per-user tokens exist in the database.
    # Leave it unset and every /mcp request is refused.
    skeleton_mcp_token: SecretStr | None = None

    @model_validator(mode="before")
    @classmethod
    def strip_text(cls, values: Any) -> Any:
        """Strip every text value and treat blank ones as not set."""
        if not isinstance(values, dict):
            return values
        stripped = {k: v.strip() if isinstance(v, str) else v for k, v in values.items()}
        return {k: v for k, v in stripped.items() if v != ""}
