"""Plan compiler (blueprint 6.4): deterministic rules turn the analysis into each round's graph.

No model is called here, so the same question always gets the same plan, and each decision has a
plain reason that the trace shows.

Round-0 rules:
- Tier: the kNN estimate's start tier (estimator/knn.py), raised to M for high-risk questions
  (risk_floor in policy.yaml).
- Effort: S low; M medium, or high from reasoning depth m_high_from_depth; L its own default.
- Retrieve: the analysis says the question is about the handbook, or the handbook's closest chunk
  is at least gate_sim similar to the question.
- Calculator: the analysis says the answer needs arithmetic.
- Verify: high risk, tier L or preference "quality" (`verifies` below; the ladder's high-effort
  and tier-L moves add it too).
- Sample: never in round 0.

Later rounds come from the escalation ladder (planner/ladder.py). Their graphs reuse what earlier
rounds found: the handbook is searched at most once per request.

    round graph:  [retrieve] -> generate -> [verify] -> finalize
    sample round: sample -> finalize         (the previous answer, plus a second sample)

Fixed modes ignore the analysis. They are the benchmark's fixed runs (blueprint 9): one tier, with
the handbook and the calculator always on, except fixed_L_plain, which has neither. They run one
round, without a guard, exactly as in M2.
"""

from app.executor.graph import Clock, Context, Graph, Node, Projection
from app.executor.nodes.finalize import finalize_node
from app.executor.nodes.generate import generate_node, request_messages
from app.executor.nodes.retrieve import retrieve_node
from app.executor.nodes.verify import verify_messages, verify_node
from app.executor.nodes.web_search import web_search_node
from app.planner.budget import BudgetGuard, Projector, projection_key
from app.schemas import Analysis, Effort, Estimate, Mode, Move, Plan, Preference, RouteRequest, Tier
from app.services import Services
from app.settings import PolicyConfig
from app.tools.calculator import CALCULATE_TOOL

TIER_ORDER: tuple[Tier, ...] = ("S", "M", "L")
DEFAULT_EFFORT: dict[Tier, Effort | None] = {"S": "low", "M": "medium", "L": None}
TIER_NAMES: dict[Tier, str] = {"S": "small", "M": "medium", "L": "large"}
# Fixed mode -> (tier, handbook and calculator on)
FIXED_MODES: dict[Mode, tuple[Tier, bool]] = {
    "fixed_S_rag": ("S", True),
    "fixed_M_rag": ("M", True),
    "fixed_L_rag": ("L", True),
    "fixed_L_plain": ("L", False),
}


def verifies(risk: str, tier: Tier, preference: Preference, move: Move | None) -> bool:
    """Whether a round's answer is double-checked (blueprint 6.4 and 6.11)."""
    return (
        risk == "high"
        or tier == "L"
        or preference == "quality"
        or move in ("effort_high", "tier_L")
    )


def initial_plan(
    analysis: Analysis,
    probe: float,
    request: RouteRequest,
    policy: PolicyConfig,
    estimate: Estimate | None = None,
    *,
    verify_all: bool = False,
    web_available: bool = False,
) -> Plan:
    """The round-0 plan. `probe` is the handbook's top-1 similarity to the question.

    `verify_all` double-checks every round: calibration walks record a verdict everywhere, and
    the fit then ignores the verdicts a preference's plan wouldn't have asked for.
    """
    if request.mode != "adaptive":
        tier, tools = FIXED_MODES[request.mode]
        return Plan(
            round=0,
            tier=tier,
            effort=DEFAULT_EFFORT[tier],
            retrieve=tools,
            web_search=False,
            calculator=tools,
            verify=False,
            sample=False,
            reason=f"Fixed run {request.mode}: the same plan for every question.",
        )

    reasons: list[str] = []
    tier: Tier = estimate.start_tier if estimate is not None else "S"
    if estimate is not None and estimate.knn_used:
        p, bar, name = estimate.p_ok[tier], policy.start_tier[request.preference], TIER_NAMES[tier]
        if p >= bar:
            reasons.append(
                f"Similar past questions give the {name} model {p:.2f} (needs {bar:.2f})."
            )
        else:  # no size reaches the bar: the estimator starts on the large model, the safest
            reasons.append(
                f"Similar past questions give no model the {bar:.2f} needed ({name} model "
                f"{p:.2f}), so it starts on the {name} model."
            )
    elif estimate is not None:
        reasons.append(f"No similar past question; starts on the {TIER_NAMES[tier]} model.")
    else:
        reasons.append("Starts on the small model.")
    floor = policy.risk_floor["high"]
    if analysis.risk == "high" and TIER_ORDER.index(floor) > TIER_ORDER.index(tier):
        tier = floor
        reasons.append(f"High-risk topic, so it starts on the {TIER_NAMES[tier]} model.")

    if request.chaos == "break-small" and tier != "S":
        tier = "S"
        reasons.append("Break-it demo: it starts on the small model, whose answers are corrupted.")

    # Only the large model reads pictures (app/images.py), so an image question starts there,
    # whatever the estimate or the break-it switch said; the ladder never moves it down.
    if analysis.modality == "image":
        tier = "L"
        reasons.append("It has a picture, and only the large model can read pictures.")

    effort = DEFAULT_EFFORT[tier]
    if tier == "M" and analysis.reasoning_depth >= policy.effort.m_high_from_depth:
        effort = "high"
        reasons.append(f"Reasoning depth {analysis.reasoning_depth}, so high effort.")

    retrieve = analysis.needs_retrieval or probe >= policy.retrieval.gate_sim
    if analysis.needs_retrieval:
        reasons.append("About Acme Cloud's own plans or policies, so the handbook is searched.")
    elif retrieve:
        reasons.append(f"The handbook looks relevant (similarity {probe:.2f}), so it is searched.")
    # Web search (added 8 Dec): fresh information that the handbook can't hold. Acme Cloud's own
    # prices count as "fresh" to the analyzer, but the web knows nothing about a made-up company.
    web_search = web_available and analysis.needs_fresh_info and not analysis.needs_retrieval
    if web_search:
        reasons.append("About something that changes over time, so the web is searched.")
    if analysis.needs_calculation:
        reasons.append("Needs arithmetic, so the calculator is available.")
    verify = verify_all or verifies(analysis.risk, tier, request.preference, None)
    if verify:
        reasons.append("The answer is double-checked by a model from another family.")

    return Plan(
        round=0,
        tier=tier,
        effort=effort,
        retrieve=retrieve,
        web_search=web_search,
        calculator=analysis.needs_calculation,
        verify=verify,
        sample=False,
        reason=" ".join(reasons),
    )


def build_graph(
    plan: Plan,
    ctx: Context,
    services: Services,
    clock: Clock,
    *,
    after: list[str],
    projector: Projector | None = None,
    guard: BudgetGuard | None = None,
) -> Graph:
    """The round's nodes. `after`: ids already run, which the first node waits for.

    With a projector, each model node carries its projected cost for the budget guard; with a
    guard, the calculator loop also stops at the call cap.
    """
    policy = services.settings.policy
    prefix = f"r{plan.round}"
    may_call = guard.may_call if guard is not None else None
    tools = [CALCULATE_TOOL] if plan.calculator else None
    key = projection_key(plan.tier, plan.effort)

    def answer_estimate() -> Projection:
        assert projector is not None
        return projector.call(plan.tier, key, request_messages(ctx), tools)

    def verify_estimate() -> Projection:
        assert projector is not None
        messages = verify_messages(ctx)
        if messages is None:
            return Projection()  # no answer to check: the node won't call the model
        return projector.call("verifier", "verifier", messages)

    def answer_node(node_id: str, deps: list[str], sample: int) -> Node:
        run = generate_node(
            ctx,
            services.client,
            node_id=node_id,
            round_=plan.round,
            tier=plan.tier,
            effort=plan.effort,
            calculator=plan.calculator,
            limits=policy.calculator,
            clock=clock,
            sample=sample,
            may_call=may_call,
        )
        timeout = policy.node_timeout_s.sample if sample else policy.node_timeout_s.generate
        return Node(
            id=node_id,
            type="sample" if sample else "generate",
            deps=deps,
            run=run,
            timeout_s=timeout,
            tier=plan.tier,
            estimate=answer_estimate if projector is not None else None,
        )

    nodes: list[Node] = []
    if plan.sample:
        last = f"{prefix}.sample"
        nodes.append(answer_node(last, list(after), sample=1))
    else:
        deps = list(after)
        if plan.retrieve and not ctx.retrieved:
            retrieve_id = f"{prefix}.retrieve"
            nodes.append(
                Node(
                    id=retrieve_id,
                    type="retrieve",
                    deps=deps,
                    run=retrieve_node(ctx, services.retriever),
                    timeout_s=policy.node_timeout_s.retrieve,
                )
            )
            deps = [retrieve_id]
        if plan.web_search and not ctx.searched and services.web is not None:
            web_id = f"{prefix}.web_search"
            nodes.append(
                Node(
                    id=web_id,
                    type="web_search",
                    deps=list(after),  # beside the handbook search, not after it
                    run=web_search_node(ctx, services.web),
                    timeout_s=policy.node_timeout_s.web_search,
                )
            )
            deps = [*(d for d in deps if d not in after), web_id]  # the handbook, if searched
        last = f"{prefix}.generate"
        nodes.append(answer_node(last, deps, sample=0))
        if plan.verify:
            verify_id = f"{prefix}.verify"
            nodes.append(
                Node(
                    id=verify_id,
                    type="verify",
                    deps=[last],
                    run=verify_node(ctx, services.client),
                    timeout_s=policy.node_timeout_s.verify,
                    estimate=verify_estimate if projector is not None else None,
                )
            )
            last = verify_id
    nodes.append(
        Node(
            id=f"{prefix}.finalize",
            type="finalize",
            deps=[last],
            run=finalize_node(ctx),
            timeout_s=policy.node_timeout_s.finalize,
        )
    )
    return Graph(round=plan.round, nodes=nodes)


def project_round(plan: Plan, ctx: Context, services: Services, projector: Projector) -> Projection:
    """What a round with `plan` would use: its answer (or sample) call, plus its check if any.

    The ladder asks this before it takes a move. A round that adds the handbook is projected with
    the chunks the search will return (a millisecond, no model call).
    """
    found = ctx.found
    if plan.retrieve and not ctx.retrieved:
        found = services.retriever.search(ctx.query_vector)
    messages = request_messages(ctx, found)
    tools = [CALCULATE_TOOL] if plan.calculator else None
    answer = projector.call(plan.tier, projection_key(plan.tier, plan.effort), messages, tools)
    if not plan.verify:
        return answer
    check = projector.verify_before_answer()
    return Projection(
        cost_usd=answer.cost_usd + check.cost_usd,
        model_calls=answer.model_calls + check.model_calls,
        latency_ms=answer.latency_ms + check.latency_ms,
    )
