"""The core loop (blueprint 5): rules, analyzer, one embedding, the estimate, then rounds.

For every request:
1. Rules pass (about a millisecond). If the rules are certain, the analyzer model is skipped.
2. Otherwise the analyzer model labels the request (analyzer/llm.py); it never fails a request.
3. One embedding of the question serves the handbook check, the kNN estimate and retrieval.
4. The kNN estimate picks the start tier (estimator/knn.py), and the compiler turns it and the
   analysis into round 0's plan (planner/compiler.py).
5. Each round's graph runs under the budget guard (planner/budget.py). The confidence model then
   reads the round's signals (confidence/): p̂ ≥ τ accepts the answer, unless the number
   check (confidence/number_check.py, added 7 Dec) found a figure from no source. Otherwise the
   ladder picks
   the next round's plan (planner/ladder.py), or the request stops: no step left, or the budget
   refuses the next one.
6. On a stop, the most confident answer of all rounds is returned, flagged low-confidence (6.11).
7. The trace gets a receipt with plain-language reasons (6.12), and is saved and returned.

Fixed modes (the benchmark's fixed runs) skip the analyzer, the estimate, the guard and the
confidence model: one round with a fixed plan, exactly as in M2.

Calibration walks (bench/calibrate.py) pass `walk`: the request climbs the ladder to its end, every
answer double-checked and none accepted, so the fit sees every round a preference can reach.
"""

import asyncio
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime

from app import events
from app.analyzer import llm as analyzer
from app.analyzer import rules
from app.analyzer.llm import AnalyzerOutcome
from app.confidence import number_check, signals
from app.conversation import Rewritten
from app.estimator.embed import embed_query
from app.executor import runner
from app.executor.graph import Clock, Context, NodeResult, make_record
from app.executor.nodes.generate import strip_final
from app.planner import compiler, ladder
from app.planner.budget import BudgetGuard, Projector
from app.planner.reasons import build_reasons
from app.planner.receipt import build_receipt, fixed_pipeline_cost
from app.schemas import (
    ESCALATING_MOVES,
    Analysis,
    Estimate,
    NodeRecord,
    Plan,
    RoundRecord,
    RouteRequest,
    Totals,
    Trace,
)
from app.services import Services

NO_ANSWER = "Sorry, I couldn't answer that just now. Please try again in a minute."
# Nodes whose time is answering the question; everything else is the router's own overhead.
ANSWERING_NODES = {"transcribe", "retrieve", "web_search", "generate", "verify", "sample"}


@dataclass(frozen=True)
class Walk:
    """Calibration only (bench/calibrate.py): walk the whole ladder for one calibration question.

    The kNN estimate leaves the question itself out, so its own label never feeds its prior.
    """

    item_id: str


@dataclass
class _Rounds:
    estimate: Estimate | None
    rounds: list[RoundRecord]
    projector: Projector | None  # None in fixed modes, which project nothing


async def route(
    request: RouteRequest,
    services: Services,
    *,
    benchmark: bool = False,
    walk: Walk | None = None,
    heard: NodeRecord | None = None,
    rewritten: Rewritten | None = None,
    clock: Clock | None = None,
    emit: events.Emit | None = None,
) -> Trace:
    """Answer one request and return its trace. `benchmark` calls never use live-only fallbacks.

    For a spoken question (app/audio.py), `request.query` is already its masked transcript,
    `heard` is the transcription's record, which becomes the first node, and `clock` is the one
    the transcription was timed on. `emit` (the streaming endpoints) reports each step and round
    as it happens (app/events.py). For a follow-up (added 2026-12-08), `request.query` is already
    the standalone question it was read as, and `rewritten` holds the rewrite's record, which
    comes first (after any transcription), and the earlier messages, which only the fixed
    pipeline's estimate reads: Priya's app sends them all to the large model today.
    """
    clock = clock or Clock()
    policy = services.settings.policy
    features = rules.extract(
        request.query, has_image=request.image_b64 is not None, limits=policy.rules
    )
    records: list[NodeRecord] = [heard] if heard is not None else []
    if rewritten is not None:
        records.append(rewritten.record)
    if request.mode == "adaptive" and not features.certain:
        deps = [records[-1].id] if records else []
        analysis, analyze_record = await _analyze(
            request, features, services, clock, benchmark, deps, emit
        )
        records.append(analyze_record)
    else:
        analysis = features.analysis

    query_vector = await embed_query(services.embedder, request.query)
    probe = services.retriever.probe(query_vector)
    ctx = Context(
        query=request.query,
        operator_notes=request.system,
        query_vector=query_vector,
        benchmark=benchmark,
        chaos=request.chaos == "break-small" and request.mode == "adaptive",
        image=request.image_b64,  # a data URL, checked by the API (app/images.py)
    )
    if request.mode == "adaptive":
        done = await _adaptive(request, services, analysis, probe, ctx, clock, records, walk, emit)
    else:
        done = await _fixed(request, services, analysis, probe, ctx, clock, records, emit)

    rounds = done.rounds
    chosen = _choose(rounds)
    best = rounds[chosen]
    accepted = rounds[-1].decision == "accept"
    trace = Trace(
        id=secrets.token_hex(8),
        created_at=datetime.now(UTC),
        query=request.query,
        preference=request.preference,
        mode=request.mode,
        analysis=analysis,
        estimate=done.estimate,
        rounds=rounds,
        answer=strip_final(best.answer) if best.answer else NO_ANSWER,
        confidence=best.p_correct,
        low_confidence=best.answer is None or (request.mode == "adaptive" and not accepted),
        totals=_totals([n for r in rounds for n in r.nodes], clock.ms()),
        receipt=None,
        answer_round=chosen,
        handbook_match=round(probe, 4),
        sabotaged=any(n.sabotaged for r in rounds for n in r.nodes),
        transcript=_transcript(request.query, heard, rewritten),
        asked_as=rewritten.asked_as if rewritten is not None else None,
    )
    if done.projector is not None and walk is None:
        start_bar = policy.start_tier[request.preference]
        reasons = build_reasons(trace, policy.signals.weak_support, start_bar)
        fixed_usd = fixed_pipeline_cost(
            request.query,
            request.system,
            query_vector,
            services,
            done.projector,
            request.image_b64,
            history=rewritten.history if rewritten is not None else None,
            asked_as=rewritten.asked_as if rewritten is not None else None,
        )
        if rewritten is not None:
            reasons.insert(0, _rewrite_reason(rewritten))
        if heard is not None:
            # Priya's pipeline would need the same transcription before it could answer.
            fixed_usd += heard.cost_usd
            reasons.insert(0, f"It was spoken, so it was turned into text first ({heard.summary}).")
        rate = services.settings.prices.usd_inr.rate
        trace.receipt = build_receipt(trace.totals.cost_usd, fixed_usd, rate, reasons)
    if services.store is not None:
        await services.store.save(trace)
    return trace


async def _adaptive(
    request: RouteRequest,
    services: Services,
    analysis: Analysis,
    probe: float,
    ctx: Context,
    clock: Clock,
    records: list[NodeRecord],
    walk: Walk | None,
    emit: events.Emit | None,
) -> _Rounds:
    """Rounds until an answer is accepted, the ladder runs out, or the budget stops it."""
    policy = services.settings.policy
    model = services.confidence
    if services.knn is None or (model is None and walk is None):
        raise RuntimeError("adaptive mode needs data/knn.npz and data/confidence.json")
    knn = services.knn.without(walk.item_id) if walk is not None else services.knn
    estimate = knn.estimate(ctx.query_vector, request.preference, policy.knn, policy.start_tier)
    projector = Projector(services.settings, model.medians if model is not None else None)
    guard = BudgetGuard(request.budget or policy.budget, clock)
    for record in records:
        # The analyzer's call counts against the caps too. A transcription doesn't: it happened
        # before there was a question to budget for, so a spoken question gets the same caps as a
        # typed one (its time still counts, because the clock started before it). A follow-up's
        # rewrite doesn't either, for the same reason (added 2026-12-08).
        if record.type not in ("transcribe", "rewrite"):
            guard.charge(record)
    verify_all = walk is not None
    plan = compiler.initial_plan(
        analysis,
        probe,
        request,
        policy,
        estimate,
        verify_all=verify_all,
        web_available=services.web is not None and walk is None,
    )

    rounds: list[RoundRecord] = []
    after = [r.id for r in records]
    while True:
        if plan.sample:
            ctx.new_sample()  # the answer stays: a sample round re-judges it
        else:
            ctx.new_answer()
        events.round_start(emit, plan)
        graph = compiler.build_graph(
            plan, ctx, services, clock, after=after, projector=projector, guard=guard
        )
        nodes = await runner.run(graph, clock, guard, emit)
        current = RoundRecord(
            plan=plan,
            nodes=[*records, *nodes] if not rounds else nodes,
            answer=ctx.answer,
            final=ctx.final,
            signals={},
            p_correct=None,
            decision=None,
            stop_reason=None,
        )
        rounds.append(current)
        current.signals = signals.extract(
            rounds,
            len(rounds) - 1,
            query=request.query,
            depth=analysis.reasoning_depth,
            needs_retrieval=analysis.needs_retrieval,
            prior=estimate.p_ok[plan.tier],
            use_verdict=True,
            chunk_text=services.retriever.chunk_text,
            policy=policy.signals,
        )
        if policy.number_check.enabled and walk is None:
            current.number_check = number_check.check(
                rounds,
                len(rounds) - 1,
                query=request.query,
                chunk_text=services.retriever.chunk_text,
                tolerance=policy.signals.agree_tolerance,
            )
        if model is not None and walk is None:
            # A round without an answer has p̂ = 0, so the ladder moves on (blueprint 6.5).
            current.p_correct = model.predict(current.signals) if ctx.answer else 0.0
            current.threshold = model.threshold(plan.tier, request.preference)
            # A number from no source blocks acceptance whatever p̂ says (added 2026-12-07).
            if current.p_correct >= current.threshold and not _untraced(current):
                current.decision = "accept"
                events.round_end(emit, current)
                break
        candidates = ladder.moves(
            plan,
            query=request.query,
            answer=ctx.answer,
            probe=probe,
            analysis=analysis,
            preference=request.preference,
            policy=policy,
            verify_all=verify_all,
        )
        step = ladder.choose(
            candidates, guard, lambda p: compiler.project_round(p, ctx, services, projector)
        )
        if not isinstance(step, Plan):
            current.decision, current.stop_reason = "stop", step
            events.round_end(emit, current)
            break
        current.decision = "escalate"
        events.round_end(emit, current)
        if step.move in ESCALATING_MOVES:
            guard.escalated()
        after = [graph.nodes[-1].id]
        plan = step
    return _Rounds(estimate, rounds, projector)


async def _fixed(
    request: RouteRequest,
    services: Services,
    analysis: Analysis,
    probe: float,
    ctx: Context,
    clock: Clock,
    records: list[NodeRecord],
    emit: events.Emit | None,
) -> _Rounds:
    """A benchmark fixed run: one round with a fixed plan, nothing judged (blueprint 9).
    `records` holds a spoken question's transcription, if any; benchmark runs have none."""
    plan = compiler.initial_plan(analysis, probe, request, services.settings.policy)
    events.round_start(emit, plan)
    graph = compiler.build_graph(plan, ctx, services, clock, after=[r.id for r in records])
    nodes = await runner.run(graph, clock, emit=emit)
    only = RoundRecord(
        plan=plan,
        nodes=[*records, *nodes],
        answer=ctx.answer,
        final=ctx.final,
        signals={},
        p_correct=None,
        decision=None,
        stop_reason=None,
    )
    events.round_end(emit, only)
    return _Rounds(None, [only], None)


def _transcript(query: str, heard: NodeRecord | None, rewritten: Rewritten | None) -> str | None:
    """A spoken question's transcript: what was heard, before any rewrite. None when typed."""
    if heard is None:
        return None
    return rewritten.asked_as if rewritten is not None else query


def _rewrite_reason(rewritten: Rewritten) -> str:
    """The receipt's line for a follow-up (added 2026-12-08)."""
    if rewritten.record.status != "ok":
        return (
            "It followed earlier messages, but they couldn't be read this time, so the last "
            "message was answered as it was sent."
        )
    if rewritten.question == " ".join(rewritten.asked_as.split()):
        return "It followed earlier messages, but already made sense on its own."
    return f'It followed earlier messages, so it was read as: "{rewritten.question}"'


def _choose(rounds: list[RoundRecord]) -> int:
    """The round whose answer is returned: the accepted one, else the most confident answer,
    preferring one that passed the number check.

    Ties go to the later round (the bigger model). Without any p̂ (fixed runs, walks), the last
    round that has an answer.
    """
    if rounds[-1].decision == "accept":
        return len(rounds) - 1
    answered = [i for i, r in enumerate(rounds) if r.answer is not None]
    if not answered:
        return len(rounds) - 1

    def rank(i: int) -> tuple[bool, float, int]:
        # An answer whose numbers all trace beats one that has a number from no source
        # (added 2026-12-07); without the number check every round ties on the first key.
        p = rounds[i].p_correct
        return (not _untraced(rounds[i]), p if p is not None else -1.0, i)

    return max(answered, key=rank)


def _untraced(record: RoundRecord) -> bool:
    """Whether the number check found a number in this round's answer that no source has."""
    return record.number_check is not None and bool(record.number_check.untraced)


async def _analyze(
    request: RouteRequest,
    features: rules.RuleFeatures,
    services: Services,
    clock: Clock,
    benchmark: bool,
    deps: list[str],
    emit: events.Emit | None,
) -> tuple[Analysis, NodeRecord]:
    """Run the analyzer model under its node timeout and record it as the round's first node."""
    timeout_s = services.settings.policy.node_timeout_s.analyze
    started = clock.ms()
    events.node_start(
        emit,
        node_id="r0.analyze",
        node_type="analyze",
        round_=0,
        tier=None,
        deps=deps,
        t_start_ms=started,
    )
    status = "ok"
    try:
        outcome = await asyncio.wait_for(
            analyzer.analyze(services.client, request.query, features, benchmark=benchmark),
            timeout_s,
        )
    except TimeoutError:
        status = "timeout"
        outcome = AnalyzerOutcome(rules.fallback(features), [], f"no result within {timeout_s:g} s")
    if status == "ok" and outcome.error is not None:
        status = "error"  # the rules' guess was used instead
    a = outcome.analysis
    summary = f"{a.intent}, risk {a.risk}, depth {a.reasoning_depth} ({a.source})"
    record = make_record(
        node_id="r0.analyze",
        node_type="analyze",
        round_=0,
        deps=deps,
        tier=None,
        started_ms=started,
        ended_ms=clock.ms(),
        status=status,
        result=NodeResult(summary=summary, calls=outcome.calls, error=outcome.error),
    )
    events.node_done(emit, record)
    return a, record


def _totals(records: list[NodeRecord], latency_ms: float) -> Totals:
    """Sums over every node of every round.

    Router overhead is the time and spend that didn't go into answering: the rules, the analyzer,
    the embedding, planning and judging each round. Answering is the time inside retrieve,
    generate, verify and sample nodes; a round's nodes run one after another, so their durations
    add up.
    """
    answering_ms = sum(r.t_end_ms - r.t_start_ms for r in records if r.type in ANSWERING_NODES)
    return Totals(
        cost_usd=round(sum(r.cost_usd for r in records), 8),
        tokens_in=sum(r.tokens_in for r in records),
        tokens_out=sum(r.tokens_out for r in records),
        latency_ms=latency_ms,
        model_calls=sum(r.model_calls for r in records),
        router_overhead_ms=round(max(latency_ms - answering_ms, 0.0), 1),
        router_overhead_usd=round(sum(r.cost_usd for r in records if r.type == "analyze"), 8),
    )
