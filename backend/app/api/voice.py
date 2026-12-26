"""Speech to text for the message box, and text to speech for Genie's last answer."""

from collections.abc import Sequence
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict

from app.agent.llm.voice import ENDINGS, Voice, spoken
from app.api.dependencies import PRIVATE, AnyUser, DatabaseDep
from app.domain.roman import romanize
from app.services import chats
from app.services.errors import InvalidArgumentError

router = APIRouter(prefix="/api/voice", tags=["voice"], dependencies=[PRIVATE])

# A minute of the best quality that a phone records by itself is about 1.5 MB.
MAX_BYTES = 2_000_000


def _voice(request: Request) -> Voice:
    voice: Voice = request.app.state.voice
    return voice


VoiceDep = Annotated[Voice, Depends(_voice)]


class Transcript(BaseModel):
    text: str


class SpeakInput(BaseModel):
    """Names a conversation and not a text, so nobody can use this as a free speech service."""

    model_config = ConfigDict(extra="forbid")

    session_id: UUID


RECORDING: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {kind: {"schema": {"type": "string", "format": "binary"}} for kind in ENDINGS},
    }
}


@router.post("/transcribe", openapi_extra=RECORDING)
async def transcribe(request: Request, user_id: AnyUser, voice: VoiceDep) -> Transcript:
    """The body is the recording itself. It is passed on and not kept."""
    kind = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if kind not in ENDINGS:
        raise InvalidArgumentError(f"The recording must be one of: {', '.join(ENDINGS)}.")
    recording = bytearray()
    async for part in request.stream():
        recording += part
        if len(recording) > MAX_BYTES:
            raise InvalidArgumentError("The recording is too long.", "Speak for up to a minute.")
    if not recording:
        raise InvalidArgumentError("The recording is empty.")
    return Transcript(text=await voice.hear(user_id, bytes(recording), kind))


@router.post(
    "/speak",
    response_class=Response,
    responses={200: {"content": {"audio/wav": {"schema": {"type": "string", "format": "binary"}}}}},
)
async def speak(
    body: SpeakInput, user_id: AnyUser, database: DatabaseDep, voice: VoiceDep
) -> Response:
    """Genie's last answer in this conversation, or the most important part of a long one.

    The voice speaks English only. So what Genie's own code said in Hinglish is read out in
    English, and what a model wrote in Hinglish as it is."""
    answer = await chats.last_answer(database, user_id, body.session_id)
    events: Sequence[dict[str, Any]] = (answer.trace or {}).get("events", [])
    totals = [e["data"]["preview"]["total"] for e in events if e["event"] == "preview"]
    english = (answer.trace or {}).get("english", answer.content)
    text = spoken(romanize(english), totals[-1] if totals else None)
    sound = await voice.speak(user_id, text)
    # PRIVATE only reaches replies that FastAPI makes itself.
    return Response(sound, media_type="audio/wav", headers={"Cache-Control": "no-store"})
