"""Budget guard and projections (blueprint 6.11): every cap refuses before it is passed."""

import pytest

from app.confidence.model import Medians
from app.executor.graph import Projection
from app.planner.budget import BudgetGuard, Projector, projection_key
from app.schemas import Budget, NodeRecord


class FrozenClock:
    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def ms(self) -> float:
        return self.now


def guard(now: float = 0.0, **caps) -> BudgetGuard:
    values = {"max_cost_usd": 0.02, "max_latency_ms": 30_000, "max_model_calls": 6}
    budget = Budget(**{**values, "max_escalations": 3, **caps})
    return BudgetGuard(budget, FrozenClock(now))


def spent(cost: float, calls: int) -> NodeRecord:
    return NodeRecord(
        id="r0.generate",
        type="generate",
        round=0,
        deps=[],
        t_start_ms=0,
        t_end_ms=1,
        status="ok",
        cost_usd=cost,
        model_calls=calls,
    )


def test_a_projection_that_fits_is_allowed():
    assert guard().refusal(Projection(cost_usd=0.01, model_calls=1, latency_ms=5000)) is None


def test_cost_cap():
    g = guard()
    g.charge(spent(0.015, 1))
    assert g.refusal(Projection(cost_usd=0.005, model_calls=1)) is None  # exactly at the cap
    assert g.refusal(Projection(cost_usd=0.0051, model_calls=1)) == "budget_cost"


def test_time_cap_counts_time_already_spent():
    assert guard(now=25_000).refusal(Projection(latency_ms=5000)) is None
    assert guard(now=25_001).refusal(Projection(latency_ms=5000)) == "budget_time"


def test_call_cap():
    g = guard()
    g.charge(spent(0.0, 5))
    assert g.refusal(Projection(model_calls=1)) is None
    assert g.refusal(Projection(model_calls=2)) == "max_calls"


def test_the_calculator_loop_may_call_only_while_calls_are_left():
    g = guard(max_model_calls=3)
    g.charge(spent(0.0, 1))
    assert g.may_call(calls_in_flight=1)  # the third call
    assert not g.may_call(calls_in_flight=2)  # a fourth


def test_escalation_cap_applies_to_escalations_only():
    g = guard(max_escalations=1)
    g.escalated()
    assert g.refusal(Projection(), escalation=True) == "max_escalations"
    assert g.refusal(Projection()) is None  # adding a tool re-asks the same model


def test_refusals_are_checked_in_a_fixed_order():
    g = guard(now=40_000, max_escalations=0)
    g.charge(spent(1.0, 6))
    over_everything = Projection(cost_usd=1.0, model_calls=1, latency_ms=1)
    assert g.refusal(over_everything, escalation=True) == "max_escalations"
    assert g.refusal(over_everything) == "max_calls"


@pytest.mark.parametrize(
    ("tier", "effort", "key"),
    [("S", "low", "S"), ("M", "medium", "M"), ("M", "high", "M_high"), ("L", None, "L")],
)
def test_projection_keys(tier, effort, key):
    assert projection_key(tier, effort) == key


def test_measured_medians_replace_the_priors(settings):
    priors = Projector(settings)
    measured = Projector(settings, Medians(tokens_out={"L": 2000}, latency_ms={"L": 1}))
    messages = [{"role": "user", "content": "x" * 400}]
    before, after = priors.call("L", "L", messages), measured.call("L", "L", messages)
    assert after.cost_usd > before.cost_usd
    assert after.latency_ms == 1
    assert measured.call("S", "S", messages) == priors.call("S", "S", messages)  # no median: prior


def test_a_longer_prompt_projects_a_higher_cost(settings):
    p = Projector(settings)
    short = p.call("M", "M", [{"role": "user", "content": "hi"}])
    long = p.call("M", "M", [{"role": "user", "content": "x" * 8000}])
    assert long.cost_usd > short.cost_usd and long.model_calls == short.model_calls == 1


def test_a_check_before_its_answer_uses_the_median_prompt(settings):
    p = Projector(settings, Medians(verifier_tokens_in=10))
    q = Projector(settings, Medians(verifier_tokens_in=10_000))
    assert p.verify_before_answer().cost_usd < q.verify_before_answer().cost_usd
