"""Escalation ladder (blueprint 6.11): the next plan when an answer isn't confident enough.

The steps, cheapest first. The ladder takes the first one that applies and that the budget guard
can afford:
1. retrieval: search the handbook, if its top-1 similarity is at least weak_gate_sim and it hasn't
   been searched yet;
2. calculator: allow the calculator, if the question or the answer contains a number;
3. tier_M: from S to M, at medium effort;
4. effort_high: M again at high effort, and double-checked;
5. tier_L: from M to L, double-checked;
6. sample (preference "quality" only, once): L answers the same request again, so the agreement
   signal can compare two L answers.
Otherwise the request stops: `ladder_exhausted` when no step applies, or the guard's reason for
refusing the cheapest step that did (budget_cost, budget_time, max_calls, max_escalations).

Flags accumulate: once a round has the handbook or the calculator, every later round keeps them.
A move never changes how earlier answers are judged; the pipeline returns the most confident one.
"""

from collections.abc import Callable

from app import answers
from app.executor.graph import Projection
from app.planner.budget import BudgetGuard
from app.planner.compiler import verifies
from app.schemas import ESCALATING_MOVES, Analysis, Move, Plan, Preference, StopReason
from app.settings import PolicyConfig

STEP_TEXT: dict[Move, str] = {
    "retrieval": "so the handbook is searched this time",
    "calculator": "so the calculator is allowed this time",
    "tier_M": "so the medium model answers",
    "effort_high": "so the medium model answers again with more thought, and is double-checked",
    "tier_L": "so the large model answers, and is double-checked",
    "sample": "so the large model answers once more, to see whether the two answers agree",
}


def moves(
    plan: Plan,
    *,
    query: str,
    answer: str | None,
    probe: float,
    analysis: Analysis,
    preference: Preference,
    policy: PolicyConfig,
    verify_all: bool = False,
) -> list[Plan]:
    """Every step that applies after `plan`, cheapest first, as the next round's plan."""
    found: list[Plan] = []

    def step(move: Move, **changes: object) -> None:
        tier = changes.get("tier", plan.tier)
        sample = move == "sample"
        found.append(
            plan.model_copy(
                update={
                    "round": plan.round + 1,
                    "move": move,
                    "sample": sample,
                    # A sample round reuses the answer already checked; it writes none to check.
                    "verify": not sample
                    and (verify_all or verifies(analysis.risk, tier, preference, move)),
                    "reason": f"Not confident enough, {STEP_TEXT[move]}.",
                    **changes,
                }
            )
        )

    if not plan.retrieve and probe >= policy.retrieval.weak_gate_sim:
        step("retrieval", retrieve=True)
    if not plan.calculator and (answers.numbers(query) or answers.numbers(answer or "")):
        step("calculator", calculator=True)
    if plan.tier == "S":
        step("tier_M", tier="M", effort="medium")
    elif plan.tier == "M":
        if plan.effort != "high":
            step("effort_high", effort="high")
        step("tier_L", tier="L", effort=None)
    elif preference == "quality" and plan.move != "sample":
        step("sample")
    return found


def choose(
    candidates: list[Plan], guard: BudgetGuard, project: Callable[[Plan], Projection]
) -> Plan | StopReason:
    """The first candidate the guard can afford, or why the request stops here."""
    if not candidates:
        return "ladder_exhausted"
    first_refusal: StopReason | None = None
    for plan in candidates:
        refusal = guard.refusal(project(plan), escalation=plan.move in ESCALATING_MOVES)
        if refusal is None:
            return plan
        first_refusal = first_refusal or refusal
    assert first_refusal is not None
    return first_refusal
