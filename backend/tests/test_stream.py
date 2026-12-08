"""Live streaming (added 2026-12-08): /v1/route/stream and stream=true on the OpenAI endpoint.

What must hold: the steps arrive as they start and end, in order, and match the trace that is
saved; the stream ends with done (the same fields /v1/route returns) or error; a hand-off sends
only done; the OpenAI stream is OpenAI's chunk format ending in [DONE]; a reader that goes away
cancels the request; and without a listener nothing is emitted (the benchmark path).
"""

import asyncio
import base64
import json
from typing import Any

import httpx

from app.api.stream import relay
from app.recorded import Recordings, answer
from app.schemas import RouteRequest
from tests.conftest import GROQ, OPENROUTER, ok

WAV = b"RIFF\x24\x00\x00\x00WAVEfmt " + bytes(64)


def parse(body: str) -> list[tuple[str, dict[str, Any]]]:
    """The named events of a server-sent event stream, comments skipped."""
    out = []
    for block in body.split("\n\n"):
        lines = [line for line in block.splitlines() if not line.startswith(":")]
        if not lines:
            continue
        name = next(line[7:] for line in lines if line.startswith("event: "))
        data = next(line[6:] for line in lines if line.startswith("data: "))
        out.append((name, json.loads(data)))
    return out


def test_steps_arrive_in_order_and_match_the_saved_trace(make_api, fake):
    fake.add(OPENROUTER, ok(text="Pro costs more.\nFINAL: Pro"))
    with make_api() as api:
        response = api.post(
            "/v1/route/stream", json={"query": "How much is Pro?", "mode": "fixed_L_rag"}
        )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-cache"
        stream = parse(response.text)
        names = [name for name, _ in stream]
        done = stream[-1][1]
        trace = api.get(f"/v1/traces/{done['trace_id']}").json()

    assert names[0] == "round_start" and names[-2] == "round_end" and names[-1] == "done"
    started = [d["id"] for n, d in stream if n == "node_start"]
    finished = [d["id"] for n, d in stream if n == "node_done"]
    position = {(n, d.get("id")): i for i, (n, d) in enumerate(stream)}
    for node_id in started:  # every step is reported starting before it is reported done
        assert position[("node_start", node_id)] < position[("node_done", node_id)]
    saved = [n["id"] for r in trace["rounds"] for n in r["nodes"]]
    assert sorted(finished) == sorted(saved)
    assert done["answer"] == "Pro costs more." and done["tier"] == "L"
    assert stream[0][1]["plan"]["tier"] == "L"


def test_done_carries_what_route_returns(make_api, fake):
    fake.add(OPENROUTER, ok(text="Hello!\nFINAL: greeting"), ok(text="Hello!\nFINAL: greeting"))
    with make_api() as api:
        streamed = parse(api.post("/v1/route/stream", json={"query": "Hi there"}).text)[-1][1]
        plain = api.post("/v1/route", json={"query": "Hi there"}).json()
    assert set(streamed) == set(plain)
    assert streamed["answer"] == plain["answer"]


def test_a_handoff_sends_only_done(make_api, fake):
    with make_api() as api:
        stream = parse(api.post("/v1/route/stream", json={"query": "My account was hacked"}).text)
    assert [name for name, _ in stream] == ["done"]
    assert stream[0][1]["handoff"] is True
    assert not fake.requests


def test_a_failed_transcription_is_an_error_event(make_api, fake):
    fake.add(GROQ, httpx.Response(500, json={"error": "down"}))
    recording = base64.b64encode(WAV).decode("ascii")
    with make_api() as api:
        stream = parse(api.post("/v1/route/stream", json={"audio_b64": recording}).text)
    assert [name for name, _ in stream] == ["node_start", "error"]
    assert stream[-1][1]["status"] == 502


def test_the_spend_cap_is_an_error_event(make_api, fake, monkeypatch):
    import app.recorded

    async def reached(services):
        return True

    monkeypatch.setattr(app.recorded, "spend_cap_reached", reached)
    with make_api() as api:
        stream = parse(api.post("/v1/route/stream", json={"query": "How much is Pro?"}).text)
    assert stream == [("error", {"status": 429, "detail": stream[0][1]["detail"]})]


def test_a_bad_request_is_refused_before_any_stream(make_api):
    with make_api() as api:
        response = api.post("/v1/route/stream", json={"query": " "})
    assert response.status_code == 422


def test_openai_stream_is_chunks_then_done(make_api, fake):
    fake.add(OPENROUTER, ok(text="Hello!\nFINAL: greeting"))
    with make_api() as api:
        response = api.post(
            "/v1/chat/completions",
            json={"stream": True, "messages": [{"role": "user", "content": "Hi there"}]},
        )
    assert response.status_code == 200
    data = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
    assert data[-1] == "[DONE]"
    chunks = [json.loads(d) for d in data[:-1]]
    assert all(c["object"] == "chat.completion.chunk" for c in chunks)
    assert len({c["id"] for c in chunks}) == 1 and chunks[0]["id"].startswith("chatcmpl-")
    assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"
    text = "".join(c["choices"][0]["delta"].get("content") or "" for c in chunks)
    assert text == "Hello!"
    assert chunks[-1]["choices"][0]["finish_reason"] == "stop" and "usage" in chunks[-1]


async def test_a_reader_that_leaves_cancels_the_request():
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def run(emit):
        emit("node_start", {"id": "r0.generate"})
        started.set()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    stream = relay(run, keepalive_s=5)
    first = await anext(stream)
    assert first == ("node_start", {"id": "r0.generate"})
    await stream.aclose()  # the browser went away
    await asyncio.wait_for(cancelled.wait(), 1)


async def test_a_quiet_step_sends_keepalives():
    async def run(emit):
        await asyncio.sleep(0.05)
        emit("done", {})

    items = [item async for item in relay(run, keepalive_s=0.01)]
    assert None in items and items[-1] == ("done", {})


async def test_nothing_is_emitted_without_a_listener(services, fake):
    # The benchmark and /v1/route pass no emit: the request runs exactly as before.
    fake.add(OPENROUTER, ok(text="Hello!\nFINAL: greeting"))
    seen: list[str] = []
    trace = await answer(RouteRequest(query="Hi there"), services, Recordings([], {}))
    assert trace is not None and not seen

    fake.add(OPENROUTER, ok(text="Hello!\nFINAL: greeting"))
    listened = await answer(
        RouteRequest(query="Hi there"),
        services,
        Recordings([], {}),
        lambda name, data: seen.append(name),
    )
    assert listened is not None
    # The same steps, whether or not anyone listens.
    assert [n.type for n in listened.rounds[0].nodes] == [n.type for n in trace.rounds[0].nodes]
    assert seen.count("node_done") == len(listened.rounds[0].nodes)
