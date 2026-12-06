"""The U5 API selects held-out items, grades live traces, and never returns gold data."""

import secrets

import pytest

from tests.conftest import OPENROUTER, ok


@pytest.mark.parametrize(
    ("answer", "correct"),
    [("I'm glad it worked!", True), ("No problem.", False)],
)
def test_judge_question_uses_live_trace_and_returns_only_verdict(
    make_api, fake, monkeypatch, answer, correct
):
    monkeypatch.setattr(secrets, "choice", lambda ids: "easy-002")
    fake.add(OPENROUTER, ok(text=f"{answer}\nFINAL: {answer}"))

    with make_api() as api:
        question = api.get("/v1/examples/random")
        response = api.post(
            f"/v1/examples/{question.json()['id']}/grade",
            json={"preference": "balanced"},
        )
        trace = api.get(f"/v1/traces/{response.json()['trace_id']}").json()

    assert question.status_code == 200
    assert question.json() == {
        "id": "easy-002",
        "question": "Thanks a lot, that fixed it!",
    }
    assert response.status_code == 200
    assert response.json()["correct"] is correct
    assert response.json()["verdict"] == ("correct" if correct else "incorrect")
    assert set(response.json()) == {"id", "correct", "verdict", "trace_id"}
    assert trace["query"] == question.json()["question"]
    assert trace["rounds"][trace["answer_round"]]["final"] == answer
    assert len(fake.requests) == 1


def test_grade_refuses_ids_outside_the_eligible_test_set(make_api, fake):
    with make_api() as api:
        response = api.post("/v1/examples/calibration-only/grade", json={})
    assert response.status_code == 404
    assert fake.requests == []


def test_grade_respects_the_existing_daily_spend_cap(make_api, fake, monkeypatch):
    monkeypatch.setattr(secrets, "choice", lambda ids: "easy-002")
    with make_api(daily_spend_cap_usd=0.0) as api:
        response = api.post("/v1/examples/easy-002/grade", json={})
    assert response.status_code == 429
    assert fake.requests == []
