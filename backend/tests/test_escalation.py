"""The escalation loop end to end (blueprint 5 and 6.11) against mocked providers.

The handbook step is switched off (weak_gate_sim above 1) so each test climbs the model ladder
only, and the confidence model is chosen per test: it doubts the small model, or every answer.
"""

import dataclasses
import json

import pytest

from app.pipeline import Walk, route
from app.schemas import Budget, RouteRequest
from tests.conftest import GEMINI, OPENROUTER, confidence_model, ok

TWO_FA = "What is two-factor authentication?"  # the rules are certain: no analyzer call
ROOMY = Budget(max_cost_usd=1.0, max_latency_ms=120_000, max_model_calls=10, max_escalations=3)
CORRECT = ok(text=json.dumps({"verdict": "correct", "supported": None, "issue": ""}))


def answer(text: str):
    return ok(text=f"{text}.\nFINAL: {text}")


@pytest.fixture
def ladder_services(services):
    policy = services.settings.policy
    retrieval = policy.retrieval.model_copy(update={"weak_gate_sim": 1.01})
    settings = services.settings.model_copy(
        update={"policy": policy.model_copy(update={"retrieval": retrieval})}
    )
    return dataclasses.replace(services, settings=settings)


def judged_by(services, model):
    return dataclasses.replace(services, confidence=model)


async def test_an_unsure_small_model_escalates_and_the_medium_answer_is_accepted(
    ladder_services, fake
):
    services = judged_by(ladder_services, confidence_model(p=0.5, tau=0.8, weights={"tier_M": 3}))
    fake.add(OPENROUTER, answer("a second login step"), answer("a second sign-in factor"))
    trace = await route(RouteRequest(query=TWO_FA, budget=ROOMY), services)
    assert [r.plan.tier for r in trace.rounds] == ["S", "M"]
    assert [r.decision for r in trace.rounds] == ["escalate", "accept"]
    assert trace.rounds[1].plan.move == "tier_M"
    assert trace.answer == "a second sign-in factor."
    assert (trace.answer_round, trace.escalations, trace.low_confidence) == (1, 1, False)
    assert trace.rounds[0].p_correct == pytest.approx(0.5)
    assert trace.rounds[0].threshold == 0.8
    assert any("so the medium model answered" in line for line in trace.receipt.reasons)


async def test_the_escalation_cap_stops_and_flags_the_answer(ladder_services, fake):
    services = judged_by(ladder_services, confidence_model(p=0.5, tau=0.8))
    capped = ROOMY.model_copy(update={"max_escalations": 0})
    fake.add(OPENROUTER, answer("a second login step"))
    trace = await route(RouteRequest(query=TWO_FA, budget=capped), services)
    assert len(trace.rounds) == 1
    assert (trace.rounds[0].decision, trace.rounds[0].stop_reason) == ("stop", "max_escalations")
    assert trace.low_confidence and trace.answer == "a second login step."
    assert trace.receipt.reasons[-1].startswith("Stopped at the limit on escalations")


async def test_the_cost_cap_stops_before_a_round_it_cannot_afford(ladder_services, fake):
    services = judged_by(ladder_services, confidence_model(p=0.5, tau=0.8))
    tight = ROOMY.model_copy(update={"max_cost_usd": 0.0002})  # the S answer, not an M one
    fake.add(OPENROUTER, answer("a second login step"))
    trace = await route(RouteRequest(query=TWO_FA, budget=tight), services)
    assert trace.rounds[-1].stop_reason == "budget_cost"
    assert len(fake.requests) == 1


async def test_a_doubted_question_climbs_the_whole_ladder(ladder_services, fake):
    """S, M, M at high effort (checked) and L (checked); then nothing is left."""
    services = judged_by(ladder_services, confidence_model(p=0.2, tau=0.8))
    fake.add(OPENROUTER, answer("s"), answer("m"), answer("m high"), answer("l"))
    fake.add(GEMINI, CORRECT, CORRECT)
    trace = await route(RouteRequest(query=TWO_FA, budget=ROOMY), services)
    assert [(r.plan.tier, r.plan.effort) for r in trace.rounds] == [
        ("S", "low"),
        ("M", "medium"),
        ("M", "high"),
        ("L", None),
    ]
    assert [r.plan.verify for r in trace.rounds] == [False, False, True, True]
    assert trace.rounds[-1].stop_reason == "ladder_exhausted"
    assert trace.low_confidence
    assert trace.answer_round == 3  # equal p̂ everywhere: the later, bigger model wins the tie
    assert trace.totals.model_calls == 6


async def test_quality_asks_l_once_more_and_compares(ladder_services, fake):
    services = judged_by(ladder_services, confidence_model(p=0.2, tau=0.8))
    start_at_l = ROOMY.model_copy(update={"max_model_calls": 10})
    fake.add(OPENROUTER, *(answer(t) for t in ("s", "m", "m high", "l", "l again")))
    fake.add(GEMINI, CORRECT, CORRECT, CORRECT, CORRECT)  # quality checks every answer
    trace = await route(
        RouteRequest(query=TWO_FA, preference="quality", budget=start_at_l), services
    )
    last = trace.rounds[-1]
    assert last.plan.move == "sample" and last.stop_reason == "ladder_exhausted"
    assert (last.signals["agree_ran"], last.signals["agree"]) == (1.0, 0.0)  # "l" vs "l again"
    assert last.answer == trace.rounds[-2].answer  # a sample round keeps the answer it judges


async def test_a_calibration_walk_checks_everything_and_judges_nothing(ladder_services, fake):
    services = judged_by(ladder_services, None)
    fake.add(OPENROUTER, answer("s"), answer("m"), answer("m high"), answer("l"))
    fake.add(GEMINI, CORRECT, CORRECT, CORRECT, CORRECT)
    trace = await route(
        RouteRequest(query=TWO_FA, budget=ROOMY), services, walk=Walk(item_id="past-0")
    )
    assert len(trace.rounds) == 4
    assert all(r.plan.verify for r in trace.rounds)
    assert all(r.p_correct is None for r in trace.rounds)
    assert all(r.signals["verify_ran"] == 1.0 for r in trace.rounds)
    assert trace.receipt is None
    assert "past-0" not in [n.item_id for n in trace.estimate.neighbours]  # left out of its prior


async def test_adaptive_mode_needs_the_confidence_model(ladder_services):
    with pytest.raises(RuntimeError, match="confidence.json"):
        await route(RouteRequest(query=TWO_FA), judged_by(ladder_services, None))
