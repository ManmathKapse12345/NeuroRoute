"""Activity totals (blueprint 7, GET /v1/metrics; a Should, added 2026-12-07).

Turns the saved traces into the numbers on the Activity page. It is a pure function of the traces,
so it is easy to test and to explain: nothing here calls a model or reads a file.

Why some runs are left out of the totals:
- Recorded replays are earlier runs shown again, so counting them would count one answer twice.
- Break-it runs have a deliberately corrupted small model, so their cost and route are not what a
  real customer would get.
- Fixed runs (added 2026-12-07) are the Playground's side-by-side compare asking the large model +
  handbook too. Counting them would count one question twice, and they are Priya's pipeline today,
  not NeuroRoute.
All three are still counted on their own line and appear in the feed, marked as what they are.

Labels follow the repo rule: counts and times are measured from these runs; costs are estimated
(tokens x list price), and "what the fixed pipeline would have cost" comes from each receipt's
fixed_cost_usd, itself an estimate.
"""

from datetime import datetime
from typing import Literal

import numpy as np
from pydantic import BaseModel

from app.providers.pricing import inr_per_1k
from app.schemas import Tier, Trace

RunKind = Literal["answer", "handoff", "recorded", "break_it", "fixed"]


class ActivityRow(BaseModel):
    """One run in the Activity feed. No question text: the feed is public, so the page shows the
    text only for runs this browser made (it keeps their ids)."""

    id: str
    created_at: datetime
    kind: RunKind
    preference: str
    tier: Tier | None
    escalations: int
    confidence: float | None
    low_confidence: bool
    cost_usd: float
    fixed_cost_usd: float | None
    latency_ms: float


class ActivityMetrics(BaseModel):
    """Totals over the live answers in the window (see the module docstring)."""

    first_at: datetime | None  # the oldest run counted; the server's disk is wiped on each deploy
    questions: int  # live answers plus hand-offs
    answered: int
    handoffs: int
    recorded_replays: int
    break_it_runs: int
    fixed_runs: int = 0  # added 2026-12-07: the compare's large model + handbook runs
    stepped_up: int  # answers that escalated at least once
    unsure: int  # answers returned below the confidence bar
    pii_masked: int  # email addresses and phone-like values masked across the counted runs
    tier_mix: dict[Tier, int]  # which model size gave each counted answer
    cost_usd: float
    fixed_cost_usd: float  # the same questions on the large model + handbook, from the receipts
    saved_pct: float | None  # None until something was spent on the fixed side
    inr_per_1k: float | None
    fixed_inr_per_1k: float | None
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    usd_inr: float
    labels: dict[str, str]


LABELS = {
    "counts": "measured",
    "latency": "measured",
    "cost": "estimated",
    "fixed_cost": "estimated",
    "saved": "estimated",
}


def kind_of(trace: Trace) -> RunKind:
    """What kind of run a trace is. Recorded, fixed and break-it come first: they are left out."""
    if trace.recorded:
        return "recorded"
    if trace.mode != "adaptive":
        return "fixed"
    if trace.sabotaged:
        return "break_it"
    if trace.handoff:
        return "handoff"
    return "answer"


def row(trace: Trace) -> ActivityRow:
    return ActivityRow(
        id=trace.id,
        created_at=trace.created_at,
        kind=kind_of(trace),
        preference=trace.preference,
        tier=trace.answer_tier,
        escalations=trace.escalations,
        confidence=trace.confidence,
        low_confidence=trace.low_confidence,
        cost_usd=trace.totals.cost_usd,
        fixed_cost_usd=trace.receipt.fixed_cost_usd if trace.receipt else None,
        latency_ms=trace.totals.latency_ms,
    )


def summarise(traces: list[Trace], usd_inr: float) -> ActivityMetrics:
    """The Activity totals for these traces (any order)."""
    kinds = [kind_of(t) for t in traces]
    counted = [t for t, k in zip(traces, kinds, strict=True) if k in ("answer", "handoff")]
    answers = [t for t in counted if not t.handoff]
    # A hand-off made no model call, so it costs nothing on our side; it has no receipt, so it
    # adds nothing on the fixed side either (that pipeline would have answered, at a cost we
    # don't know). Answers without a receipt (fixed runs) are left out of both sums for that reason.
    priced = [t for t in answers if t.receipt is not None]
    cost = sum(t.totals.cost_usd for t in priced)
    fixed = sum(t.receipt.fixed_cost_usd for t in priced if t.receipt is not None)
    latencies = np.array([t.totals.latency_ms for t in answers], dtype=float)
    tier_mix: dict[Tier, int] = {"S": 0, "M": 0, "L": 0}
    for t in answers:
        if t.answer_tier is not None:
            tier_mix[t.answer_tier] += 1
    return ActivityMetrics(
        first_at=min((t.created_at for t in counted), default=None),
        questions=len(counted),
        answered=len(answers),
        handoffs=len(counted) - len(answers),
        recorded_replays=kinds.count("recorded"),
        break_it_runs=kinds.count("break_it"),
        fixed_runs=kinds.count("fixed"),
        stepped_up=sum(1 for t in answers if t.escalations > 0),
        unsure=sum(1 for t in answers if t.low_confidence),
        pii_masked=sum(t.pii_masked for t in counted),
        tier_mix=tier_mix,
        cost_usd=round(cost, 6),
        fixed_cost_usd=round(fixed, 6),
        saved_pct=round(1 - cost / fixed, 4) if fixed > 0 else None,
        inr_per_1k=round(inr_per_1k(cost / len(priced), usd_inr), 2) if priced else None,
        fixed_inr_per_1k=round(inr_per_1k(fixed / len(priced), usd_inr), 2) if priced else None,
        latency_p50_ms=round(float(np.percentile(latencies, 50)), 1) if len(latencies) else None,
        latency_p95_ms=round(float(np.percentile(latencies, 95)), 1) if len(latencies) else None,
        usd_inr=usd_inr,
        labels=LABELS,
    )
