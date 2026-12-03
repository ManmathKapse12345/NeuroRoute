"""Replays the accept-or-escalate policy over logged calibration walks (blueprint 6.10, 6.11).

A walk climbed the whole ladder and logged every round, with a check on every answer. The live
pipeline stops at the first round whose p̂ reaches τ for its tier and preference, so a walk tells
us, without a single model call, where a request would have stopped, what it would have paid for
and whether its answer would have been right:

- cost: the analyzer, every answer call up to the stop, and a check only where the preference's
  own plan runs one (compiler.verifies), all at the list prices the walk logged;
- caps: before each round after the first, the request's caps on cost, model calls and
  escalations, applied to the calls the walk logged for that round (the live guard projects them
  instead, so this is an approximation);
- the answer: the accepted round's or, when nothing is accepted, the one with the highest p̂ (the
  later round on a tie), as the pipeline returns it. A sample round re-judges the round before it.

bench/run.py uses it, with the frozen model, to estimate what the NeuroRoute test runs will cost;
bench/analyze.py uses it, with out-of-fold p̂, for the τ curve on the calibration split.
"""

from dataclasses import dataclass
from typing import Any

from app.confidence.signals import answer_round
from app.planner.compiler import verifies
from app.schemas import ESCALATING_MOVES, Budget, Trace
from bench.graders import grade

# (item id, preference, round index) -> p̂ of that round's answer
PHat = dict[tuple[str, str, int], float]
Taus = dict[str, dict[str, float]]  # tier -> preference -> τ


@dataclass(frozen=True)
class Outcome:
    item_id: str
    category: str
    preference: str
    rounds_paid: int  # rounds the request would have run
    answer_round: int  # the round whose answer it would have returned
    tier: str  # that round's tier
    cost_usd: float  # list price of the calls it would have made
    model_calls: int
    escalations: int
    correct: bool


def replay(
    walks: dict[tuple[str, str], dict[str, Any]],
    items: dict[str, dict[str, Any]],
    p_hat: PHat,
    taus: Taus,
    budget: Budget,
) -> list[Outcome]:
    """Where each walk's request would have stopped under these τ and caps."""
    outcomes = []
    for (item_id, preference), record in sorted(walks.items()):
        trace = Trace.model_validate(record["trace"])
        risk = trace.analysis.risk
        cost, calls, escalations, paid = 0.0, 0, 0, 0
        best: tuple[float, int] | None = None  # (p̂, answer round)
        for index, r in enumerate(trace.rounds):
            source = trace.rounds[answer_round(trace.rounds, index)].plan
            checked = verifies(risk, source.tier, preference, source.move)  # type: ignore[arg-type]
            nodes = [n for n in r.nodes if n.type != "verify" or checked]
            round_cost = sum(n.cost_usd for n in nodes)
            round_calls = sum(n.model_calls for n in nodes)
            escalates = r.plan.move in ESCALATING_MOVES
            if index > 0 and (
                cost + round_cost > budget.max_cost_usd
                or calls + round_calls > budget.max_model_calls
                or (escalates and escalations >= budget.max_escalations)
            ):
                break  # the guard stops before a round the request can't afford
            cost += round_cost
            calls += round_calls
            escalations += escalates
            paid = index + 1
            if r.answer is None:
                continue  # live, such a round has p̂ = 0 and is never returned
            p = p_hat.get((item_id, preference, index), 0.0)
            judged = answer_round(trace.rounds, index)
            if best is None or p >= best[0]:
                best = (p, judged)
            if p >= taus[r.plan.tier][preference]:
                best = (p, judged)
                break
        answer = best[1] if best is not None else 0
        final = trace.rounds[answer].final
        outcomes.append(
            Outcome(
                item_id=item_id,
                category=items[item_id]["category"],
                preference=preference,
                rounds_paid=paid,
                answer_round=answer,
                tier=trace.rounds[answer].plan.tier,
                cost_usd=cost,
                model_calls=calls,
                escalations=escalations,
                correct=grade(items[item_id], final).correct,
            )
        )
    return outcomes
