"""The core loop (blueprint 5), M2 slice: rules, analyzer, one embedding, plan, graph, trace.

For every request:
1. Rules pass (about a millisecond). If the rules are certain, the analyzer model is skipped.
2. Otherwise the analyzer model labels the request (analyzer/llm.py); it never fails a request.
3. One embedding of the question, used for the handbook check here and for retrieval later.
4. The compiler turns the analysis into a round-0 plan and graph; the runner executes it.
5. The trace (every node with its timing, tokens and cost) is saved and returned.

Fixed modes (the benchmark's fixed runs) skip the analyzer model: their plan never depends on it.

M2 runs one round. Confidence, the escalation ladder and the budget guard arrive in M3 and turn
this into the loop of blueprint section 5.
"""

import asyncio
import secrets
from datetime import UTC, datetime

from app.analyzer import llm as analyzer
from app.analyzer import rules
from app.analyzer.llm import AnalyzerOutcome
from app.estimator.embed import embed_query
from app.executor import runner
from app.executor.graph import Clock, Context, NodeResult, make_record
from app.executor.nodes.generate import strip_final
from app.planner import compiler
from app.schemas import Analysis, NodeRecord, RoundRecord, RouteRequest, Totals, Trace
from app.services import Services

NO_ANSWER = "Sorry, I couldn't answer that just now. Please try again in a minute."


async def route(request: RouteRequest, services: Services, *, benchmark: bool = False) -> Trace:
    """Answer one request and return its trace. `benchmark` calls never use live-only fallbacks."""
    clock = Clock()
    policy = services.settings.policy
    features = rules.extract(
        request.query, has_image=request.image_b64 is not None, limits=policy.rules
    )
    records: list[NodeRecord] = []
    if request.mode == "adaptive" and not features.certain:
        analysis, analyze_record = await _analyze(request, features, services, clock, benchmark)
        records.append(analyze_record)
    else:
        analysis = features.analysis

    query_vector = await embed_query(services.embedder, request.query)
    probe = services.retriever.probe(query_vector)
    plan = compiler.initial_plan(analysis, probe, request, policy)
    ctx = Context(
        query=request.query,
        operator_notes=request.system,
        query_vector=query_vector,
        benchmark=benchmark,
    )
    graph_started_ms = clock.ms()
    graph = compiler.build_graph(plan, ctx, services, clock, after=[r.id for r in records])
    records += await runner.run(graph, clock)

    round_0 = RoundRecord(
        plan=plan,
        nodes=records,
        answer=ctx.answer,
        final=ctx.final,
        signals={},
        p_correct=None,
        decision=None,
        stop_reason=None,
    )
    trace = Trace(
        id=secrets.token_hex(8),
        created_at=datetime.now(UTC),
        query=request.query,
        preference=request.preference,
        analysis=analysis,
        estimate=None,
        rounds=[round_0],
        answer=strip_final(ctx.answer) if ctx.answer else NO_ANSWER,
        confidence=None,
        low_confidence=ctx.answer is None,  # until M3, only a missing answer is flagged
        totals=_totals(records, clock.ms(), graph_started_ms),
        receipt=None,
    )
    if services.store is not None:
        await services.store.save(trace)
    return trace


async def _analyze(
    request: RouteRequest,
    features: rules.RuleFeatures,
    services: Services,
    clock: Clock,
    benchmark: bool,
) -> tuple[Analysis, NodeRecord]:
    """Run the analyzer model under its node timeout and record it as the round's first node."""
    timeout_s = services.settings.policy.node_timeout_s.analyze
    started = clock.ms()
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
        deps=[],
        tier=None,
        started_ms=started,
        ended_ms=clock.ms(),
        status=status,
        result=NodeResult(summary=summary, calls=outcome.calls, error=outcome.error),
    )
    return a, record


def _totals(records: list[NodeRecord], latency_ms: float, graph_started_ms: float) -> Totals:
    """Sums over every node. Router overhead: the time and spend before any answering node ran."""
    return Totals(
        cost_usd=round(sum(r.cost_usd for r in records), 8),
        tokens_in=sum(r.tokens_in for r in records),
        tokens_out=sum(r.tokens_out for r in records),
        latency_ms=latency_ms,
        model_calls=sum(r.model_calls for r in records),
        router_overhead_ms=graph_started_ms,
        router_overhead_usd=round(sum(r.cost_usd for r in records if r.type == "analyze"), 8),
    )
