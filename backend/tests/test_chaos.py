"""The break-it switch (blueprint 18, U1): deterministic corruption of tier-S answers only."""

import pytest

from app.chaos import BREAK_SMALL, chaos_from_header, finals_pool, sabotage
from app.pipeline import route
from app.planner.compiler import initial_plan
from app.schemas import RouteRequest
from tests.conftest import GEMINI, OPENROUTER, confidence_model, ok
from tests.test_compiler import analysis, estimate
from tests.test_escalation import (  # noqa: F401
    CORRECT,
    ROOMY,
    TWO_FA,
    answer,
    judged_by,
    ladder_services,
)

POOL = ("14 days", "Email support", "Secure Sockets Layer")
REFUND = "Can I get a refund 20 days after upgrading to Pro?"


def test_a_number_is_scaled_everywhere_at_the_same_precision():
    text = "Pay ₹1,770 now [c12]. That is ₹1,770 in all.\nFINAL: ₹1,770"
    broken, final = sabotage(text, "₹1,770", "q", POOL)
    assert final == "₹2,212"  # 1770 x 1.25 = 2212.5, no decimals, comma kept
    assert broken.count("₹2,212") == 3 and "1,770" not in broken
    assert "[c12]" in broken  # chunk ids are not numbers
    assert sabotage("Uptime 99.5%.\nFINAL: 99.5%", "99.5%", "q", POOL)[1] == "124.4%"


def test_a_final_without_a_number_is_swapped_by_the_questions_hash():
    text = "It stands for Secure Sockets Layer.\nFINAL: Secure Sockets Layer"
    first = sabotage(text, "Secure Sockets Layer", "What does SSL stand for?", POOL)
    again = sabotage(text, "Secure Sockets Layer", "What does SSL stand for?", POOL)
    assert first == again  # deterministic
    assert first[1] in POOL and first[1] != "Secure Sockets Layer"  # never its own answer
    assert first[0].endswith(f"FINAL: {first[1]}")
    assert "Secure Sockets Layer" not in first[0]  # the customer sees it too


def test_an_answer_without_a_final_line_gets_one():
    broken, final = sabotage("Just some text.", None, "q", POOL)
    assert final in POOL and broken.endswith(f"FINAL: {final}")


def test_the_pool_holds_calibration_answers_only():
    pool = finals_pool()
    assert pool and not any(g.startswith("(") for g in pool)
    assert len(pool) == len(set(pool))


@pytest.mark.parametrize(
    ("value", "expected"),
    [("break-small", BREAK_SMALL), (" Break-Small ", BREAK_SMALL), ("on", None), (None, None)],
)
def test_the_header(value, expected):
    assert chaos_from_header(value) == expected


def test_the_switch_starts_on_the_small_model(settings):
    request = RouteRequest(query="question", chaos=BREAK_SMALL)
    plan = initial_plan(analysis(), 0.3, request, settings.policy, estimate("L"))
    assert plan.tier == "S"
    assert "Break-it demo" in plan.reason


async def test_a_corrupted_answer_that_is_accepted_is_reported_as_a_miss(services, fake):
    """The test confidence model accepts every answer, so nothing catches the corruption."""
    fake.add(OPENROUTER, ok(text="It costs ₹1,770.\nFINAL: ₹1,770"))
    trace = await route(RouteRequest(query=TWO_FA, chaos=BREAK_SMALL), services)
    generate = next(n for n in trace.rounds[0].nodes if n.type == "generate")
    assert generate.sabotaged and trace.sabotaged
    assert trace.rounds[0].final == "₹2,212"
    assert "broken on purpose" in generate.summary
    assert any("Nothing caught the corrupted answer" in r for r in trace.receipt.reasons)


async def test_medium_and_large_answers_are_never_corrupted(ladder_services, fake):  # noqa: F811
    """The model doubts every answer, so the ladder climbs to L; only S answers are touched."""
    services = judged_by(ladder_services, confidence_model(p=0.5, tau=0.8))
    fake.add(OPENROUTER, *(answer("a second login step") for _ in range(8)))
    fake.add(GEMINI, *(CORRECT for _ in range(8)))
    request = RouteRequest(query=TWO_FA, budget=ROOMY, chaos=BREAK_SMALL)
    trace = await route(request, services)
    generated = [n for r in trace.rounds for n in r.nodes if n.type in ("generate", "sample")]
    assert {n.tier for n in generated} >= {"S", "M", "L"}
    assert all(n.sabotaged == (n.tier == "S") for n in generated)
    assert all(n.final == "a second login step" for n in generated if n.tier != "S")
    assert all(n.final != "a second login step" for n in generated if n.tier == "S")
    assert trace.answer_tier != "S"
    assert any("The corrupted answer was caught" in r for r in trace.receipt.reasons)


async def test_fixed_runs_ignore_the_switch(services, fake):
    fake.add(OPENROUTER, ok(text="Answer [c1].\nFINAL: 7 days"))
    request = RouteRequest(query=REFUND, mode="fixed_S_rag", chaos=BREAK_SMALL)
    trace = await route(request, services, benchmark=True)
    assert not trace.sabotaged
    assert trace.rounds[0].final == "7 days"


def test_the_header_reaches_the_pipeline(make_api, fake):
    fake.add(OPENROUTER, ok(text="It costs ₹1,770.\nFINAL: ₹1,770"))
    with make_api() as api:
        response = api.post(
            "/v1/route", json={"query": TWO_FA}, headers={"X-NeuroRoute-Chaos": "break-small"}
        )
    assert response.status_code == 200
    assert response.json()["sabotaged"] is True
    assert response.json()["final"] == "₹2,212"


def test_the_chat_endpoint_reads_the_header_too(make_api, fake):
    fake.add(OPENROUTER, ok(text="It costs ₹1,770.\nFINAL: ₹1,770"))
    with make_api() as api:
        response = api.post(
            "/v1/chat/completions",
            json={
                "model": "neuroroute-balanced",
                "messages": [{"role": "user", "content": TWO_FA}],
            },
            headers={"X-NeuroRoute-Chaos": "break-small"},
        )
    assert response.status_code == 200
    assert response.headers["X-NeuroRoute-Sabotaged"] == "true"


def test_the_break_it_results_are_served_when_present(make_api):
    from app.api import benchmark

    with make_api() as api:
        response = api.get("/v1/break_it")
    if benchmark.BREAK_IT_PATH.exists():
        assert response.status_code == 200 and response.json()["label"] == "MEASURED"
    else:
        assert response.status_code == 404


def test_the_proof_file_is_served_and_matches_its_source(make_api):
    from app.api import benchmark

    with make_api() as api:
        response = api.get("/v1/proof")
    assert response.status_code == 200
    source = benchmark.BACKEND_DIR.parent / "bench" / "results" / "proof.json"
    assert source.read_bytes() == benchmark.PROOF_PATH.read_bytes()
    claims = response.json()["claims"]
    assert all(c["status"] in {"PASS", "MISS", "MEASURED"} and c["label"] for c in claims)
