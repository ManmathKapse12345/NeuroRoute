"""POST /v1/route, GET /v1/traces/{id} and the guards on the answer endpoints (blueprint 7)."""

import pytest

from tests.conftest import OPENROUTER, ok

HELLO = {"query": "Hi there!"}


def test_route_answers_and_saves_the_trace(make_api, fake):
    fake.add(OPENROUTER, ok(text="Hello! How can I help?\nFINAL: greeting"))
    with make_api() as api:
        response = api.post("/v1/route", json=HELLO)
        assert response.status_code == 200
        body = response.json()
        trace = api.get(f"/v1/traces/{body['trace_id']}")
    assert body["answer"] == "Hello! How can I help?"
    assert body["final"] == "greeting"
    assert body["tier"] == "S"
    assert body["escalations"] == 0
    assert body["confidence"] == pytest.approx(0.9)  # the fake model's p̂
    assert not body["low_confidence"]
    receipt = body["receipt"]
    assert receipt["cost_usd"] == pytest.approx(body["cost_usd"])
    assert receipt["fixed_cost_usd"] > 0 and receipt["basis"] == "estimated"
    assert receipt["reasons"][-1].startswith("Confident enough (0.90, needs 0.50)")
    assert body["cost_usd"] > 0
    assert trace.status_code == 200
    assert trace.json()["rounds"][0]["nodes"][0]["type"] == "generate"


def test_unknown_trace_is_404(make_api):
    with make_api() as api:
        assert api.get("/v1/traces/0123456789abcdef").status_code == 404


def test_input_limits(make_api):
    with make_api() as api:
        empty = api.post("/v1/route", json={"query": ""})
        too_long = api.post("/v1/route", json={"query": "x" * 4001})
        image = api.post("/v1/route", json={"query": "What is this?", "image_b64": "aGk="})
        bad_mode = api.post("/v1/route", json={"query": "hi", "mode": "fixed_XL"})
    assert empty.status_code == 422
    assert too_long.status_code == 422
    assert image.status_code == 400
    assert bad_mode.status_code == 422


def test_daily_spend_cap(make_api):
    with make_api(daily_spend_cap_usd=0.0) as api:
        response = api.post("/v1/route", json=HELLO)
    assert response.status_code == 429
    assert "spending limit" in response.json()["detail"]


def test_rate_limit_per_visitor(make_api, fake, settings):
    allowed = int(settings.policy.api.rate_limit.split("/")[0])
    fake.add(OPENROUTER, *[ok(text="Hello!\nFINAL: greeting") for _ in range(allowed)])
    with make_api() as api:
        statuses = [api.post("/v1/route", json=HELLO).status_code for _ in range(allowed + 1)]
    assert statuses == [200] * allowed + [429]
