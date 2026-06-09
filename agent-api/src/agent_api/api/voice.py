"""Voice I/O endpoints — Whisper (STT) + OpenAI TTS (playback).

The chat widget records audio via ``MediaRecorder``, POSTs the blob to
``/voice/transcribe``, and gets back ``{text, language}``. For
playback, the widget POSTs assistant text to ``/voice/speak`` and
receives an MP3 body it pipes into a ``new Audio(...)`` element.

Both endpoints use the OpenAI SDK already pulled in for the LLM
client, with the same ``OPENAI_API_KEY``. Kept thin on purpose: no
audio post-processing, no streaming TTS (could be a follow-up), no
caching.
"""

from __future__ import annotations

import logging
import os
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

router = APIRouter(prefix="/voice", tags=["voice"])
_log = logging.getLogger(__name__)


def _openai_client():
    """Lazy-import the SDK so unit tests don't need it installed."""

    from openai import AsyncOpenAI

    api_key = os.environ.get("OPENAI_API_KEY") or os.environ.get("AGENT_API_LLM_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="voice transport unavailable: OPENAI_API_KEY not set",
        )
    return AsyncOpenAI(api_key=api_key)


# --- STT (Whisper) --------------------------------------------------


class TranscribeResponse(BaseModel):
    text: str
    language: str | None = Field(
        default=None,
        description="BCP-47-ish tag Whisper auto-detected (e.g. 'en').",
    )


@router.post("/transcribe", response_model=TranscribeResponse)
async def transcribe(
    audio: UploadFile = File(..., description="MediaRecorder Blob — webm/opus, m4a, wav, etc."),
    language: str | None = Form(default=None, description="Optional BCP-47 hint."),
    prompt: str | None = Form(default=None, description="Optional context to bias decoding."),
) -> TranscribeResponse:
    """Transcribe a short audio clip via OpenAI Whisper.

    Audio limits are Whisper's own (25 MB / clip in 2026-06). The widget
    sends ~1 minute or less per push-to-talk turn so this is plenty.
    """

    client = _openai_client()
    raw = await audio.read()
    if not raw:
        raise HTTPException(status_code=400, detail="empty audio body")

    # OpenAI SDK wants a (name, bytes, content-type) tuple for the file.
    filename = audio.filename or "clip.webm"
    content_type = audio.content_type or "audio/webm"

    try:
        result = await client.audio.transcriptions.create(
            model=os.environ.get("AGENT_API_STT_MODEL", "whisper-1"),
            file=(filename, raw, content_type),
            language=language or None,
            prompt=prompt or None,
            response_format="verbose_json",
        )
    except Exception as exc:  # noqa: BLE001  -- surface anything via 502
        _log.exception("whisper transcription failed")
        raise HTTPException(status_code=502, detail=f"transcription failed: {exc}") from exc

    text = (getattr(result, "text", "") or "").strip()
    # verbose_json puts language at top level
    lang = getattr(result, "language", None)
    return TranscribeResponse(text=text, language=lang)


# --- TTS (OpenAI TTS) -----------------------------------------------


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    # OpenAI's named voices. "alloy" is the neutral default.
    voice: Literal[
        "alloy",
        "ash",
        "ballad",
        "coral",
        "echo",
        "fable",
        "nova",
        "onyx",
        "sage",
        "shimmer",
    ] = "alloy"
    fmt: Literal["mp3", "opus", "aac", "flac", "wav"] = "mp3"


_FMT_TO_MIME = {
    "mp3": "audio/mpeg",
    "opus": "audio/ogg",
    "aac": "audio/aac",
    "flac": "audio/flac",
    "wav": "audio/wav",
}


@router.post(
    "/speak",
    responses={200: {"content": {"audio/mpeg": {}}, "description": "Audio bytes"}},
)
async def speak(payload: SpeakRequest) -> Response:
    """Render text → audio via OpenAI TTS and return the bytes."""

    client = _openai_client()
    try:
        response = await client.audio.speech.create(
            model=os.environ.get("AGENT_API_TTS_MODEL", "gpt-4o-mini-tts"),
            voice=payload.voice,
            input=payload.text,
            response_format=payload.fmt,
        )
        # The SDK returns a streamable response wrapper; read all bytes.
        audio_bytes = await response.aread()
    except Exception as exc:  # noqa: BLE001
        _log.exception("openai tts failed")
        raise HTTPException(status_code=502, detail=f"tts failed: {exc}") from exc

    return Response(
        content=audio_bytes,
        media_type=_FMT_TO_MIME[payload.fmt],
        headers={"Cache-Control": "no-store"},
    )
