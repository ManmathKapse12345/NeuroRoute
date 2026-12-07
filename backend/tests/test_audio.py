"""Spoken questions (added 2026-12-08, app/audio.py), against a mocked Groq only.

What must hold: only known audio formats under the size cap are sent; the transcript replaces the
question and goes through masking and the hand-off check like a typed one; the transcription is
the first node and is priced; a failed or empty transcription stops the request with a clear
error and no answer; the recording is never stored; and the benchmark never transcribes.
"""

import base64
import json
from dataclasses import replace

import httpx
import pytest

from app import audio
from app.recorded import Recordings, answer
from app.schemas import RouteRequest
from tests.conftest import GROQ, OPENROUTER, ok
from tests.test_pipeline import labels

WAV = b"RIFF\x24\x00\x00\x00WAVEfmt " + bytes(64)
QUESTION = "What does SSL stand for?"
GENERAL = labels(intent="factual", domain="security", needs_retrieval=False, reasoning_depth=1)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def heard(text: str = QUESTION, duration: float | None = 2.4) -> httpx.Response:
    body = {"text": f" {text} ", "language": "en", "segments": []}
    if duration is not None:
        body["duration"] = duration
    return httpx.Response(200, json=body)


@pytest.fixture
def spoken_services(services, fake):
    settings = services.settings
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    listener = audio.Transcriber(
        "test-groq",
        settings.tiers.providers["groq"].base_url,
        settings.policy.audio,
        settings.prices.audio[f"groq/{settings.policy.audio.model}"],
        http_client=http,
    )
    return replace(services, listener=listener)


@pytest.mark.parametrize(
    ("data", "kind"),
    [
        (WAV, "audio/wav"),
        (b"\x1a\x45\xdf\xa3" + bytes(32), "audio/webm"),
        (b"OggS" + bytes(32), "audio/ogg"),
        (bytes(4) + b"ftypM4A " + bytes(32), "audio/mp4"),
        (b"ID3" + bytes(32), "audio/mpeg"),
        (b"fLaC" + bytes(32), "audio/flac"),
    ],
)
def test_known_formats_are_recognised_by_their_first_bytes(data, kind):
    assert audio.decode(b64(data), 1_000_000).media_type == kind
    assert audio.decode(f"data:audio/x;base64,{b64(data)}", 1_000_000).data == data


def test_anything_else_is_refused_before_a_call():
    with pytest.raises(audio.AudioError, match="Only WebM"):
        audio.decode(b64(b"just some text, not audio"), 1_000_000)
    with pytest.raises(audio.AudioError, match="larger than"):
        audio.decode(b64(WAV + bytes(2_000)), 1_000)
    with pytest.raises(audio.AudioError, match="valid base64"):
        audio.decode("not base64!", 1_000_000)


def test_groq_bills_at_least_ten_seconds(settings):
    price = settings.prices.audio["groq/whisper-large-v3-turbo"]
    assert audio.cost(2.4, price) == pytest.approx(10 / 3600 * 0.04, abs=1e-8)
    assert audio.cost(None, price) == pytest.approx(10 / 3600 * 0.04, abs=1e-8)
    assert audio.cost(36, price) == pytest.approx(0.0004)


async def test_the_transcript_is_the_question_and_the_transcription_comes_first(
    spoken_services, fake
):
    fake.add(GROQ, heard())
    fake.add(OPENROUTER, ok(text=GENERAL), ok(text="Secure Sockets Layer.\nFINAL: SSL"))
    request = RouteRequest(audio_b64=b64(WAV))
    trace = await answer(request, spoken_services, Recordings([], {}))

    assert trace is not None and trace.transcript == QUESTION and trace.query == QUESTION
    first = trace.rounds[0].nodes[0]
    assert first.type == "transcribe" and first.status == "ok"
    assert first.model == "groq/whisper-large-v3-turbo" and first.model_calls == 1
    assert first.cost_usd == pytest.approx(10 / 3600 * 0.04, abs=1e-8)
    assert first.summary == "heard 2.4 s of speech"
    assert trace.rounds[0].nodes[1].deps == [first.id]  # the analyzer waits for the transcript
    assert trace.totals.cost_usd >= first.cost_usd
    assert trace.receipt is not None and "It was spoken" in trace.receipt.reasons[0]

    (sent,) = [r for r in fake.requests if r.url.host == GROQ]
    assert sent.url.path == "/openai/v1/audio/transcriptions"
    assert sent.headers["Authorization"] == "Bearer test-groq"
    form = sent.content
    for field in (b"whisper-large-v3-turbo", b'name="language"', b"verbose_json"):
        assert field in form
    assert b'filename="question.wav"' in form
    assert all(QUESTION in json.dumps(body["messages"]) for body in fake.bodies(OPENROUTER))


async def test_the_transcript_is_masked_before_any_model_sees_it(spoken_services, fake):
    fake.add(GROQ, heard(f"{QUESTION} Email me at priya@example.com"))
    fake.add(OPENROUTER, ok(text=GENERAL), ok(text="Secure Sockets Layer.\nFINAL: SSL"))
    trace = await answer(RouteRequest(audio_b64=b64(WAV)), spoken_services, Recordings([], {}))

    assert trace is not None and trace.pii_masked == 1
    assert trace.transcript is not None and "[email]" in trace.transcript
    assert "priya@example.com" not in json.dumps(fake.bodies(OPENROUTER))
    assert "priya@example.com" not in trace.model_dump_json()


async def test_a_spoken_request_for_a_person_is_handed_off_after_the_transcription(
    spoken_services, fake
):
    fake.add(GROQ, heard("My account was hacked, please help"))
    trace = await answer(RouteRequest(audio_b64=b64(WAV)), spoken_services, Recordings([], {}))

    assert trace is not None and trace.handoff
    assert "Only the recording was turned into text" in trace.answer
    assert trace.totals.model_calls == 1 and trace.totals.cost_usd > 0
    assert not any(r.url.host == OPENROUTER for r in fake.requests)


async def test_the_recording_is_never_stored(spoken_services, fake):
    fake.add(GROQ, heard())
    fake.add(OPENROUTER, ok(text=GENERAL), ok(text="Secure Sockets Layer.\nFINAL: SSL"))
    recording = b64(WAV)
    trace = await answer(RouteRequest(audio_b64=recording), spoken_services, Recordings([], {}))
    assert trace is not None and recording not in trace.model_dump_json()
    if spoken_services.store is not None:
        saved = await spoken_services.store.get(trace.id)
        assert saved is not None and recording not in saved.model_dump_json()


def test_the_api_returns_the_transcript(make_api, fake):
    fake.add(GROQ, heard("My account was hacked, please help"))
    with make_api() as api:
        body = api.post("/v1/route", json={"audio_b64": b64(WAV)}).json()
    assert body["handoff"] and body["transcript"] == "My account was hacked, please help"


def test_a_failed_transcription_is_a_clear_error_and_nothing_is_answered(make_api, fake):
    fake.add(GROQ, httpx.Response(500, json={"error": "down"}))
    with make_api() as api:
        response = api.post("/v1/route", json={"audio_b64": b64(WAV)})
    assert response.status_code == 502
    assert "couldn't be turned into text" in response.json()["detail"]
    assert "test-groq" not in response.json()["detail"]  # the key never reaches the client
    assert not any(r.url.host == OPENROUTER for r in fake.requests)


def test_silence_and_bad_requests_are_refused(make_api, fake):
    fake.add(GROQ, heard(""))
    with make_api() as api:
        silent = api.post("/v1/route", json={"audio_b64": b64(WAV)})
        both = api.post("/v1/route", json={"query": "Hi", "audio_b64": b64(WAV)})
        neither = api.post("/v1/route", json={"query": "  "})
        not_audio = api.post("/v1/route", json={"audio_b64": b64(b"hello")})
    assert silent.status_code == 400 and "Nothing was heard" in silent.json()["detail"]
    assert both.status_code == 422 and neither.status_code == 422
    assert not_audio.status_code == 400
    assert len([r for r in fake.requests if r.url.host == GROQ]) == 1  # only the silent one


def test_without_a_groq_key_spoken_questions_are_off(make_api, fake):
    with make_api(groq_api_key=None) as api:
        response = api.post("/v1/route", json={"audio_b64": b64(WAV)})
    assert response.status_code == 400 and "off on this server" in response.json()["detail"]
    assert not fake.requests


def test_the_openai_endpoint_points_spoken_questions_to_route(make_api):
    part = {"type": "input_audio", "input_audio": {"data": b64(WAV), "format": "wav"}}
    with make_api() as api:
        response = api.post(
            "/v1/chat/completions", json={"messages": [{"role": "user", "content": [part]}]}
        )
    assert response.status_code == 400 and "/v1/route" in response.json()["error"]["message"]


def test_the_benchmark_never_transcribes(settings):
    from bench.run import build_services

    services, cache = build_services(settings, "off", http=None)
    try:
        assert services.listener is None  # every benchmark question is typed
    finally:
        cache.close()
