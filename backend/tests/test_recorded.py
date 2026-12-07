"""Recorded demo runs (app/recorded.py, blueprint 17 moment 7) and GET /v1/examples.

A recording stands in for a live answer only for exactly an example's request, and only when
forced, at the spend cap, or when the live run has no answer at all. Providers are mocked.
"""

import json
from pathlib import Path

import pytest

import app.recorded
from app.recorded import Recordings, recording_path
from tests.conftest import OPENROUTER, ok

QUESTION = "Hi there!"
OTHER = {"query": "What is two-factor authentication?"}
HELLO = ok(text="Hello! How can I help?\nFINAL: greeting")


def recorded_id(tmp_path: Path) -> str:
    """The id of the trace the `recordings` fixture saved."""
    path = recording_path("hello", "balanced", tmp_path / "recorded")
    return json.loads(path.read_text(encoding="utf-8"))["id"]


@pytest.fixture
def recordings(make_api, fake, tmp_path) -> Recordings:
    """One example, recorded at balanced from a real (mocked) run, as record_demo.py saves it."""
    examples = tmp_path / "examples.yaml"
    examples.write_text(
        f'examples:\n  - {{id: hello, moment: 2, label: "A greeting", question: "{QUESTION}"}}\n',
        encoding="utf-8",
    )
    folder = tmp_path / "recorded"
    folder.mkdir()
    fake.add(OPENROUTER, HELLO)
    with make_api() as api:
        trace_id = api.post("/v1/route", json={"query": QUESTION}).json()["trace_id"]
        trace = api.get(f"/v1/traces/{trace_id}").json()
    trace["recorded"] = True
    recording_path("hello", "balanced", folder).write_text(json.dumps(trace), encoding="utf-8")
    fake.requests.clear()
    return Recordings.load(examples, folder)


def test_examples_list_the_recorded_trace_ids(make_api, recordings, tmp_path):
    with make_api(recordings) as api:
        listed = api.get("/v1/examples").json()
    trace_id = recorded_id(tmp_path)
    assert listed == [
        {
            "id": "hello",
            "moment": 2,
            "label": "A greeting",
            "question": QUESTION,
            "recorded": {"balanced": trace_id},
        }
    ]


def test_forced_mode_replays_the_recording_without_calling_a_model(make_api, fake, recordings):
    with make_api(recordings, demo_force_recorded=True) as api:
        body = api.post("/v1/route", json={"query": QUESTION}).json()
        trace = api.get(f"/v1/traces/{body['trace_id']}").json()
        chat = api.post(
            "/v1/chat/completions", json={"messages": [{"role": "user", "content": QUESTION}]}
        )
    assert body["recorded"] and body["answer"] == "Hello! How can I help?"
    assert trace["recorded"] and trace["query"] == QUESTION
    assert chat.headers["X-NeuroRoute-Recorded"] == "true"
    assert chat.headers["X-NeuroRoute-Trace"] == body["trace_id"]
    assert fake.requests == []


def test_forced_mode_still_answers_other_questions_live(make_api, fake, recordings):
    fake.add(OPENROUTER, ok(text="A second sign-in step.\nFINAL: a second sign-in step"))
    with make_api(recordings, demo_force_recorded=True) as api:
        response = api.post("/v1/route", json=OTHER)
    assert response.status_code == 200 and not response.json()["recorded"]
    assert len(fake.requests) == 1


@pytest.mark.parametrize(
    "request_body",
    [
        {"query": QUESTION, "preference": "quality"},  # no recording at this preference
        {"query": QUESTION, "system": "Answer in French."},  # operator notes change the answer
        {"query": QUESTION, "mode": "fixed_S_rag"},
    ],
)
def test_only_exactly_the_recorded_request_replays(make_api, fake, recordings, request_body):
    fake.add(OPENROUTER, HELLO)
    with make_api(recordings, demo_force_recorded=True) as api:
        response = api.post("/v1/route", json=request_body)
    assert not response.json()["recorded"]


def test_at_the_spend_cap_examples_replay_and_others_get_429(make_api, recordings):
    with make_api(recordings, daily_spend_cap_usd=0.0) as api:
        example = api.post("/v1/route", json={"query": QUESTION})
        other = api.post("/v1/route", json=OTHER)
        chat = api.post(
            "/v1/chat/completions", json={"messages": [{"role": "user", "content": "Hello?"}]}
        )
    assert example.status_code == 200 and example.json()["recorded"]
    assert other.status_code == 429
    assert chat.status_code == 429 and chat.json()["error"]["code"] == "daily_budget_reached"


def test_a_live_run_without_any_answer_falls_back(make_api, recordings, monkeypatch, tmp_path):
    """Every model call failed: the example's recording is returned instead of "Sorry, ..."."""
    recorded = recordings.get(recorded_id(tmp_path))

    async def failed_route(request, services, **_):
        rounds = [r.model_copy(update={"answer": None}) for r in recorded.rounds]
        return recorded.model_copy(update={"id": "live0000live0000", "rounds": rounds})

    monkeypatch.setattr(app.recorded, "route", failed_route)
    with make_api(recordings) as api:
        example = api.post("/v1/route", json={"query": QUESTION}).json()
    assert example["recorded"] and example["trace_id"] == recorded.id


def test_a_recording_of_another_question_stops_start_up(tmp_path, recordings):
    folder = tmp_path / "recorded"
    path = recording_path("hello", "balanced", folder)
    trace = json.loads(path.read_text(encoding="utf-8"))
    trace["query"] = "Something else?"
    path.write_text(json.dumps(trace), encoding="utf-8")
    with pytest.raises(ValueError, match="another question"):
        Recordings.load(tmp_path / "examples.yaml", folder)


def test_the_committed_examples_load():
    """config/examples.yaml parses, and any committed recording matches its example."""
    loaded = Recordings.load()
    assert [e.moment for e in loaded.examples] == [2, 3, 4]
