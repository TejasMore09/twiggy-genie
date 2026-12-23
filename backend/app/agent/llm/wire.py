"""The OpenAI chat completions format, and where Gemini and Groq differ from it."""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import uuid4

import httpx2

from app.agent.llm.models import Model, Provider

type Message = dict[str, Any]
type ToolChoice = Literal["auto", "required", "none"]

# Gemini signs its tool calls and refuses a call without a signature. Google documents this
# value for calls that another model made.
PLACEHOLDER_SIGNATURE = {"google": {"thought_signature": "skip_thought_signature_validator"}}


class InvalidReplyError(Exception):
    """The model answered, but not with something we can use."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    # Gemini's signature. It has to be sent back unchanged.
    extra: dict[str, Any] | None = None


@dataclass(frozen=True)
class Reply:
    model: str
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)

    def message(self) -> Message:
        """For the message list of the next call. `build_request` adapts it to the model."""
        return {"role": "assistant", "reply": self}


def tool_result(call: ToolCall, content: str) -> Message:
    return {"role": "tool", "tool_call_id": call.id, "name": call.name, "content": content}


def _assistant_message(reply: Reply, model: Model) -> Message:
    if not reply.tool_calls:
        return {"role": "assistant", "content": reply.text}
    calls: list[dict[str, Any]] = []
    for call in reply.tool_calls:
        function = {"name": call.name, "arguments": json.dumps(call.arguments, ensure_ascii=False)}
        calls.append({"id": call.id, "type": "function", "function": function})
        if model.provider is Provider.GEMINI:
            if reply.model != model.name:
                calls[-1]["extra_content"] = PLACEHOLDER_SIGNATURE
            elif call.extra:
                calls[-1]["extra_content"] = call.extra
    # Text next to a tool call makes Gemini refuse the message, so it is left out.
    return {"role": "assistant", "tool_calls": calls}


def build_request(
    model: Model,
    messages: Sequence[Message],
    tools: Sequence[Tool],
    tool_choice: ToolChoice,
    max_output: int,
) -> dict[str, Any]:
    # Gemini silently ignores a parameter it does not know, so the name matters.
    limit = "max_tokens" if model.provider is Provider.GEMINI else "max_completion_tokens"
    body: dict[str, Any] = {
        "model": model.name,
        "messages": [
            _assistant_message(message["reply"], model) if "reply" in message else message
            for message in messages
        ],
        # The lowest level that all three models have.
        "reasoning_effort": "low",
        limit: max_output,
    }
    if tools:
        body["tool_choice"] = tool_choice
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                },
            }
            for tool in tools
        ]
    return body


def estimate_tokens(body: dict[str, Any]) -> int:
    """Too high rather than too low: English needs about 4 bytes for a token, JSON about 3."""
    return len(json.dumps(body, ensure_ascii=False).encode()) // 3


def read_usage(data: Any) -> tuple[int, int]:
    """Input and output tokens. Gemini leaves its thinking out of `completion_tokens`, but it
    is in the total and it is paid for as output."""
    usage = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(usage, dict):
        return 0, 0
    read = int(usage.get("prompt_tokens") or 0)
    written = int(usage.get("completion_tokens") or 0)
    return read, max(written, int(usage.get("total_tokens") or 0) - read)


def read_finish_reason(data: Any) -> str:
    """Why the model stopped, for the server log."""
    try:
        return str(data["choices"][0].get("finish_reason"))[:80]
    except (KeyError, IndexError, TypeError, AttributeError):
        return "missing"


def read_reply(model: Model, data: Any, tools: Sequence[Tool]) -> Reply:
    try:
        choice = data["choices"][0]
        message = choice["message"]
        text = message.get("content") or ""
        raw_calls = message.get("tool_calls") or []
        reason = choice.get("finish_reason")
        if reason == "length":
            raise InvalidReplyError("The answer was cut off. Answer more briefly.")
        if reason not in ("stop", "tool_calls", None):
            # For example a content filter. What is there may be only half an answer.
            raise InvalidReplyError("The answer was stopped before its end.")
        calls = [_read_call(raw, tools) for raw in raw_calls]
    except (KeyError, IndexError, TypeError, AttributeError) as error:
        raise InvalidReplyError("The answer had no usable content.") from error
    if not text.strip() and not calls:
        raise InvalidReplyError("The answer was empty.")
    return Reply(model.name, text, calls)


def _read_call(raw: dict[str, Any], tools: Sequence[Tool]) -> ToolCall:
    name = raw["function"]["name"]
    if not tools:
        raise InvalidReplyError("Answer in words, without calling a tool.")
    if name not in {tool.name for tool in tools}:
        names = ", ".join(tool.name for tool in tools)
        raise InvalidReplyError(f"There is no such tool. The tools are: {names}.")
    try:
        arguments = json.loads(raw["function"].get("arguments") or "{}")
    except ValueError as error:
        raise InvalidReplyError(f"The arguments of {name} were not valid JSON.") from error
    if not isinstance(arguments, dict):
        raise InvalidReplyError(f"The arguments of {name} must be a JSON object.")
    return ToolCall(
        raw.get("id") or f"call_{uuid4().hex}", name, arguments, raw.get("extra_content")
    )


def retry_seconds(response: httpx2.Response) -> float | None:
    """When the provider says to come back. A used-up day gives the hours until the reset."""
    # Groq uses the header. Gemini writes {"retryDelay": "27s"} somewhere in the body.
    found = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*", response.headers.get("retry-after", ""))
    found = found or re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', response.text)
    return float(found[1]) if found else None
