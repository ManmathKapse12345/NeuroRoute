"""Escalation ladder (blueprint 6.11): which steps apply after a round, and which one is taken."""

import pytest

from app.executor.graph import Clock, Projection
from app.planner import ladder
from app.planner.budget import BudgetGuard
from app.schemas import Analysis, Budget, Plan

PLAIN = "What is two-factor authentication?"
NUMBERS = "What do I pay for 3 seats at ₹499 each?"


def analysis(**overrides) -> Analysis:
    values = {
        "intent": "factual",
        "domain": "general",
        "risk": "low",
        "modality": "text",
        "needs_retrieval": False,
        "needs_calculation": False,
        "needs_fresh_info": False,
        "reasoning_depth": 2,
        "source": "rules",
    }
    return Analysis(**{**values, **overrides})


def plan(tier="S", effort="low", **overrides) -> Plan:
    values = {
        "round": 0,
        "tier": tier,
        "effort": effort,
        "retrieve": False,
        "web_search": False,
        "calculator": False,
        "verify": False,
        "sample": False,
        "reason": "start",
    }
    return Plan(**{**values, **overrides})


def moves(settings, current, *, query=PLAIN, answer=None, probe=0.0, preference="balanced", **kw):
    return ladder.moves(
        current,
        query=query,
        answer=answer,
        probe=probe,
        analysis=kw.pop("labels", analysis()),
        preference=preference,
        policy=settings.policy,
        **kw,
    )


def names(plans):
    return [p.move for p in plans]


def test_from_s_the_order_is_cheapest_first(settings):
    weak = settings.policy.retrieval.weak_gate_sim
    found = moves(settings, plan(), query=NUMBERS, probe=weak)
    assert names(found) == ["retrieval", "calculator", "tier_M"]
    assert all(p.round == 1 for p in found)
    assert found[2].tier == "M" and found[2].effort == "medium"


def test_retrieval_needs_the_weak_gate_and_a_fresh_search(settings):
    weak = settings.policy.retrieval.weak_gate_sim
    assert "retrieval" not in names(moves(settings, plan(), probe=weak - 0.01))
    assert "retrieval" not in names(moves(settings, plan(retrieve=True), probe=0.99))


def test_the_calculator_needs_a_number_in_the_question_or_the_answer(settings):
    assert "calculator" not in names(moves(settings, plan()))
    assert "calculator" in names(moves(settings, plan(), answer="It costs 1,497.\nFINAL: 1497"))
    assert "calculator" not in names(moves(settings, plan(calculator=True), query=NUMBERS))


def test_flags_carry_into_every_later_round(settings):
    [tier_m] = moves(settings, plan(retrieve=True, calculator=True))
    assert (tier_m.move, tier_m.retrieve, tier_m.calculator) == ("tier_M", True, True)


def test_from_m_it_thinks_harder_then_goes_to_l(settings):
    found = moves(settings, plan("M", "medium"))
    assert names(found) == ["effort_high", "tier_L"]
    assert found[0].effort == "high" and found[0].verify
    assert found[1].tier == "L" and found[1].effort is None and found[1].verify
    assert names(moves(settings, plan("M", "high"))) == ["tier_L"]


@pytest.mark.parametrize("preference", ["cost", "balanced"])
def test_l_is_the_end_of_the_ladder(settings, preference):
    assert moves(settings, plan("L", None), preference=preference) == []


def test_quality_samples_l_once_more_without_rechecking(settings):
    [sample] = moves(settings, plan("L", None), preference="quality")
    assert (sample.move, sample.sample, sample.verify, sample.tier) == ("sample", True, False, "L")
    assert moves(settings, sample, preference="quality") == []


def test_checks_follow_risk_preference_and_move(settings):
    assert not moves(settings, plan())[0].verify  # tier_M at low risk, balanced
    assert moves(settings, plan(), preference="quality")[0].verify
    assert moves(settings, plan(), labels=analysis(risk="high"))[0].verify
    assert moves(settings, plan(), verify_all=True)[0].verify  # a calibration walk


def guard(**caps) -> BudgetGuard:
    values = {"max_cost_usd": 1.0, "max_latency_ms": 60_000, "max_model_calls": 6}
    return BudgetGuard(Budget(**{**values, "max_escalations": 3, **caps}), Clock())


def test_choose_takes_the_first_step_the_budget_allows(settings):
    found = moves(settings, plan(), query=NUMBERS, probe=0.99)  # retrieval, calculator, tier_M
    costs = {"retrieval": 0.5, "calculator": 0.01, "tier_M": 0.01}
    step = ladder.choose(found, guard(max_cost_usd=0.1), lambda p: Projection(costs[p.move], 1))
    assert step.move == "calculator"


def test_choose_reports_the_first_refusal_when_nothing_fits(settings):
    found = moves(settings, plan(), probe=0.99)  # retrieval, tier_M
    capped = guard(max_cost_usd=0.1, max_escalations=0)
    reason = ladder.choose(found, capped, lambda p: Projection(1.0, 1))
    assert reason == "budget_cost"  # retrieval's refusal; tier_M's would be max_escalations


def test_choose_with_no_step_left_is_ladder_exhausted():
    assert ladder.choose([], guard(), lambda p: Projection()) == "ladder_exhausted"


def test_adding_a_tool_is_not_an_escalation(settings):
    found = moves(settings, plan(), probe=0.99)  # retrieval, tier_M
    step = ladder.choose(found, guard(max_escalations=0), lambda p: Projection(0.001, 1))
    assert step.move == "retrieval"
    [_, tier_m] = found
    assert ladder.choose([tier_m], guard(max_escalations=0), lambda p: Projection()) == (
        "max_escalations"
    )
