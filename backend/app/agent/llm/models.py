"""The models Genie can use: where they are, what the free tier allows and what they cost."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")


class Provider(StrEnum):
    GEMINI = "gemini"
    GROQ = "groq"


# Both offer the OpenAI chat completions format.
URLS = {
    Provider.GEMINI: "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    Provider.GROQ: "https://api.groq.com/openai/v1/chat/completions",
}


@dataclass(frozen=True)
class Model:
    name: str
    provider: Provider
    requests_per_minute: int
    requests_per_day: int
    tokens_per_minute: int
    tokens_per_day: int | None
    # Paid list price in dollars for a million tokens. We use the free tier, but report what
    # the calls would cost.
    input_price: Decimal
    output_price: Decimal

    def cost(self, input_tokens: int, output_tokens: int) -> Decimal:
        return (input_tokens * self.input_price + output_tokens * self.output_price) / 1_000_000

    def day_start(self, now: datetime) -> datetime:
        """Google counts from midnight Pacific time, which is 13:30 in India in winter. Groq
        does not say, so its day is the last 24 hours."""
        if self.provider is Provider.GEMINI:
            return now.astimezone(PACIFIC).replace(hour=0, minute=0, second=0, microsecond=0)
        return now - timedelta(days=1)


# The limits are those of our own accounts, read from both consoles on 23 Dec 2026.
MODELS = {
    model.name: model
    for model in [
        Model(
            name="gemini-3.5-flash-lite",
            provider=Provider.GEMINI,
            requests_per_minute=15,
            requests_per_day=500,
            tokens_per_minute=250_000,
            tokens_per_day=None,
            input_price=Decimal("0.30"),
            output_price=Decimal("2.50"),
        ),
        Model(
            name="gemini-3.1-flash-lite",
            provider=Provider.GEMINI,
            requests_per_minute=15,
            requests_per_day=500,
            tokens_per_minute=250_000,
            tokens_per_day=None,
            input_price=Decimal("0.25"),
            output_price=Decimal("1.50"),
        ),
        Model(
            name="openai/gpt-oss-120b",
            provider=Provider.GROQ,
            requests_per_minute=10,
            requests_per_day=100,
            tokens_per_minute=8_000,
            tokens_per_day=200_000,
            input_price=Decimal("0.33"),
            output_price=Decimal("0.71"),
        ),
    ]
}


def parse_models(names: str) -> list[Model]:
    """The models in the order they are tried, from a list separated by commas."""
    wanted = [name.strip() for name in names.split(",")]
    if unknown := [name for name in wanted if name not in MODELS]:
        # Without its limits a model cannot be used safely.
        raise ValueError(f"LLM_MODELS: no limits are known for {', '.join(unknown)}")
    return [MODELS[name] for name in wanted]
