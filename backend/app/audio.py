"""Spoken questions (strategy row 24, a Could; added 2026-12-08): a recording becomes text first.

Why it is shaped this way:
- Speech is turned into text by Whisper (whisper-large-v3-turbo on Groq's own API, with the
  GROQ_API_KEY we already have), and the text then goes through exactly the steps a typed question
  does: masking, the hand-off check, the analyzer, the plan, the answer and the double-check. So
  nothing after this step knows or cares that the question was spoken.
- The recording itself goes to Groq before anything can be masked: a recording can't be masked,
  only its transcript. A spoken phone number therefore reaches Groq. The README, DISCLOSURES and the
  Safety page say so. From the transcript on, masking works as usual.
- The transcript is shown to the user, because a mis-heard word changes the question.
- It is checked before the call: a known audio format by its first bytes (not by what the client
  says it is), and no bigger than policy.yaml audio.max_bytes.
- The recording is never cached and never stored; only the masked transcript is in the trace.
- Groq bills at least 10 seconds a request, so the cost is max(seconds, 10) / 3600 x the hourly
  price (prices.yaml audio).

Groq's speech-to-text, checked 8 Dec 2026 (https://console.groq.com/docs/speech-to-text):
POST {base_url}/audio/transcriptions as multipart form data (file, model, language,
response_format, temperature); verbose_json returns the audio's duration in seconds.
"""

import base64
import binascii
from dataclasses import dataclass

import httpx

from app.executor.graph import Clock, NodeResult, make_record
from app.schemas import NodeRecord
from app.settings import AudioPolicy, AudioPrice

NODE_ID = "r0.transcribe"


class AudioError(ValueError):
    """A recording the API refuses (the client's to fix); shown to the client as it is."""


class TranscriptionError(RuntimeError):
    """Whisper didn't return a transcript; the message never contains the key."""


@dataclass(frozen=True)
class Clip:
    data: bytes
    media_type: str
    extension: str  # Groq reads the format from the file name


@dataclass(frozen=True)
class Heard:
    text: str
    seconds: float | None  # None when Groq didn't report a duration
    cost_usd: float


def media_type(data: bytes) -> tuple[str, str] | None:
    """The audio format by its first bytes, as (media type, file extension)."""
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return "audio/webm", "webm"  # what Chrome and Firefox record
    if data.startswith(b"OggS"):
        return "audio/ogg", "ogg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav", "wav"
    if data[4:8] == b"ftyp":
        return "audio/mp4", "m4a"  # what Safari records
    if data.startswith(b"fLaC"):
        return "audio/flac", "flac"
    if data.startswith(b"ID3") or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "audio/mpeg", "mp3"
    return None


def decode(audio_b64: str, max_bytes: int) -> Clip:
    """Check a recording sent as base64 (a data: URL is accepted too)."""
    text = audio_b64.strip()
    if text.startswith("data:"):
        header, _, text = text.partition(",")
        if ";base64" not in header:
            raise AudioError("Send the recording as base64.")
    too_big = f"The recording is larger than {max_bytes / 1_000_000:g} MB."
    # base64 is 4 characters for every 3 bytes: refuse an oversized recording before decoding it.
    if len(text) > (max_bytes * 4) // 3 + 4:
        raise AudioError(too_big)
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as e:
        raise AudioError("The recording isn't valid base64.") from e
    if len(data) > max_bytes:
        raise AudioError(too_big)
    kind = media_type(data)
    if kind is None:
        raise AudioError("Only WebM, Ogg, WAV, MP3, M4A and FLAC recordings are supported.")
    return Clip(data, *kind)


def cost(seconds: float | None, price: AudioPrice) -> float:
    """What Groq bills: at least min_billed_s, at the hourly price (an unknown length counts as
    the minimum)."""
    billed = max(seconds or 0.0, price.min_billed_s)
    return round(billed / 3600 * price.usd_per_hour, 8)


class Transcriber:
    """Whisper on Groq. Built at API start-up only when GROQ_API_KEY is set."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        policy: AudioPolicy,
        price: AudioPrice,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._key = api_key
        self.url = base_url.rstrip("/") + "/audio/transcriptions"
        self.policy = policy
        self.price = price
        self._http = http_client or httpx.AsyncClient()
        self._owns_http = http_client is None

    @property
    def model(self) -> str:
        return f"groq/{self.policy.model}"

    async def transcribe(self, clip: Clip) -> Heard:
        form = {
            "model": self.policy.model,
            "language": self.policy.language,
            "response_format": "verbose_json",
            "temperature": "0",
        }
        files = {"file": (f"question.{clip.extension}", clip.data, clip.media_type)}
        try:
            response = await self._http.post(
                self.url,
                data=form,
                files=files,
                headers={"Authorization": f"Bearer {self._key}"},
                timeout=self.policy.timeout_s,
            )
        except httpx.HTTPError as e:
            raise TranscriptionError(f"Groq unreachable ({type(e).__name__})") from e
        if response.status_code != 200:
            raise TranscriptionError(f"Groq returned HTTP {response.status_code}")
        body = response.json()
        duration = body.get("duration")
        seconds = float(duration) if isinstance(duration, int | float) else None
        text = " ".join(str(body.get("text") or "").split())
        return Heard(text=text, seconds=seconds, cost_usd=cost(seconds, self.price))

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()


async def listen(
    transcriber: Transcriber, audio_b64: str, clock: Clock
) -> tuple[Heard, NodeRecord]:
    """Transcribe one recording and record it as the request's first node.

    Raises AudioError for a recording to refuse, TranscriptionError when Whisper fails: either
    way there is no question to answer, so the request stops here.
    """
    clip = decode(audio_b64, transcriber.policy.max_bytes)
    started = clock.ms()
    heard = await transcriber.transcribe(clip)
    if not heard.text:
        raise AudioError("Nothing was heard in the recording. Try again a little closer.")
    length = f"{heard.seconds:.1f} s" if heard.seconds is not None else "an unknown length"
    record = make_record(
        node_id=NODE_ID,
        node_type="transcribe",
        round_=0,
        deps=[],
        tier=None,
        started_ms=started,
        ended_ms=clock.ms(),
        status="ok",
        result=NodeResult(
            summary=f"heard {length} of speech", calls=[], tool_cost_usd=heard.cost_usd
        ),
    )
    # A transcription is a model call, though not a chat one: count it and name the model.
    return heard, record.model_copy(update={"model": transcriber.model, "model_calls": 1})
