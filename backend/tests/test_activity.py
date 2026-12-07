"""Activity totals and feed (GET /v1/metrics, GET /v1/traces; added 2026-12-07)."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from app.metrics import kind_of, row, summarise
from app.schemas import Receipt, Totals, Trace
from app.store import TraceStore
from tests.rounds import plan, round_
from tests.test_reasons import analysis

USD_INR = 92.5
T0 = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)


def run(
    n: int,
    *,
    tier: str = "S",
    cost: float = 0.001,
    fixed: float = 0.004,
    latency: float = 1000.0,
    escalated: bool = False,
    unsure: bool = False,
    **flags,
) -> Trace:
    """A saved run n minutes after T0; `flags` sets recorded, sabotaged, handoff or pii_masked."""
    handoff = flags.get("handoff", False)
    rounds = [] if handoff else [round_("x", current=plan(tier))]
    if escalated:
        rounds = [round_("x", current=plan("S")), round_("y", current=plan(tier, move="tier_M"))]
    return Trace(
        id=f"t{n}",
        created_at=T0 + timedelta(minutes=n),
        query="secret question",
        preference="balanced",
        analysis=analysis(),
        estimate=None,
        rounds=rounds,
        answer="a",
        confidence=None if handoff else 0.9,
        low_confidence=unsure,
        totals=Totals(
            cost_usd=0 if handoff else cost,
            tokens_in=0,
            tokens_out=0,
            latency_ms=latency,
            model_calls=0,
            router_overhead_ms=0,
            router_overhead_usd=0,
        ),
        receipt=None
        if handoff
        else Receipt(
            cost_usd=cost,
            fixed_cost_usd=fixed,
            saved_pct=0,
            inr_per_1k=0,
            fixed_inr_per_1k=0,
            basis="estimated",
            reasons=[],
        ),
        answer_round=len(rounds) - 1 if rounds else 0,
        **flags,
    )


def test_empty_store_has_no_rates():
    m = summarise([], USD_INR)
    assert m.questions == 0 and m.first_at is None
    assert m.saved_pct is None and m.inr_per_1k is None and m.latency_p95_ms is None
    assert m.tier_mix == {"S": 0, "M": 0, "L": 0}


def test_totals_count_live_answers_and_handoffs():
    traces = [
        run(1, tier="S", cost=0.001, fixed=0.004, latency=500),
        run(2, tier="L", cost=0.003, fixed=0.004, latency=3000, escalated=True, unsure=True),
        run(3, handoff=True, pii_masked=2),
    ]
    m = summarise(traces, USD_INR)
    assert (m.questions, m.answered, m.handoffs) == (3, 2, 1)
    assert m.stepped_up == 1 and m.unsure == 1 and m.pii_masked == 2
    assert m.tier_mix == {"S": 1, "M": 0, "L": 1}
    assert m.cost_usd == pytest.approx(0.004)
    assert m.fixed_cost_usd == pytest.approx(0.008)
    assert m.saved_pct == pytest.approx(0.5)
    # per 1,000 answered questions with a receipt: mean cost x 1,000 x rate
    assert m.inr_per_1k == pytest.approx(0.002 * 1000 * USD_INR)
    assert m.fixed_inr_per_1k == pytest.approx(0.004 * 1000 * USD_INR)
    assert m.latency_p50_ms == pytest.approx(1750)
    assert m.first_at == T0 + timedelta(minutes=1)
    assert m.labels["cost"] == "estimated" and m.labels["counts"] == "measured"


def test_recorded_and_break_it_runs_are_counted_apart():
    traces = [
        run(1, cost=0.001, fixed=0.004),
        run(2, cost=0.5, fixed=0.004, recorded=True),
        run(3, cost=0.5, fixed=0.004, sabotaged=True),
    ]
    m = summarise(traces, USD_INR)
    assert m.questions == 1 and m.recorded_replays == 1 and m.break_it_runs == 1
    assert m.cost_usd == pytest.approx(0.001)  # neither excluded run inflates the saving
    assert [kind_of(t) for t in traces] == ["answer", "recorded", "break_it"]


def test_feed_rows_carry_no_question_text():
    fields = row(run(1)).model_dump()
    assert "query" not in fields and "answer" not in fields
    assert "secret question" not in str(fields)


def test_store_returns_newest_first(tmp_path):
    store = TraceStore(tmp_path / "t.sqlite")
    try:
        for n in (1, 3, 2):
            asyncio.run(store.save(run(n)))
        assert [t.id for t in asyncio.run(store.recent(2))] == ["t3", "t2"]
    finally:
        store.close()


def test_metrics_and_feed_endpoints(make_api, settings):
    with make_api() as api:
        store = api.app.state.services.store
        for n in (1, 2):
            asyncio.run(store.save(run(n)))
        metrics = api.get("/v1/metrics")
        feed = api.get("/v1/traces")
        capped = api.get("/v1/traces", params={"limit": 10_000})
    assert metrics.status_code == 200 and metrics.json()["questions"] == 2
    assert feed.status_code == 200
    assert [r["id"] for r in feed.json()] == ["t2", "t1"]
    assert "query" not in feed.json()[0]
    assert len(capped.json()) <= settings.policy.activity.feed


def test_compare_fixed_runs_are_counted_apart():
    """The Playground's side-by-side compare also asks the large model + handbook; that run is
    Priya's pipeline today, so it must not count as a second question (added 2026-12-07)."""
    traces = [run(1, cost=0.001, fixed=0.004), run(2, tier="L", cost=0.5, mode="fixed_L_rag")]
    traces[1].receipt = None  # fixed runs carry no receipt
    m = summarise(traces, USD_INR)
    assert m.questions == 1 and m.fixed_runs == 1
    assert m.tier_mix == {"S": 1, "M": 0, "L": 0}
    assert m.cost_usd == pytest.approx(0.001)
    assert [kind_of(t) for t in traces] == ["answer", "fixed"]
    assert row(traces[1]).kind == "fixed"


def test_trace_saved_before_mode_existed_loads_as_adaptive():
    data = run(1).model_dump(mode="json")
    del data["mode"]
    assert Trace.model_validate(data).mode == "adaptive"
