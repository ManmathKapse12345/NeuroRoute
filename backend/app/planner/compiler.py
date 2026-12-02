"""Plan compiler (blueprint 6.4): deterministic rules turn the analysis into a round-0 graph.

No model is called here, so the same question always gets the same plan, and each decision has a
plain reason that the trace shows.

Round-0 rules in M2:
- Tier: S, raised to M for high-risk questions (risk_floor in policy.yaml). From M3 the kNN
  estimate chooses the start tier (approved 3 Dec).
- Effort: S low; M medium, or high from reasoning depth m_high_from_depth; L its own default.
- Retrieve: the analysis says the question is about the handbook, or the handbook's closest chunk
  is at least gate_sim similar to the question.
- Calculator: the analysis says the answer needs arithmetic.
- Verify and sample: off until the verifier and the ladder exist (M3).

Fixed modes ignore the analysis. They are the benchmark's fixed runs (blueprint 9): one tier, with
the handbook and the calculator always on, except fixed_L_plain, which has neither.
"""

from app.executor.graph import Clock, Context, Graph, Node
from app.executor.nodes.finalize import finalize_node
from app.executor.nodes.generate import generate_node
from app.executor.nodes.retrieve import retrieve_node
from app.schemas import Analysis, Effort, Mode, Plan, RouteRequest, Tier
from app.services import Services
from app.settings import PolicyConfig

TIER_ORDER: tuple[Tier, ...] = ("S", "M", "L")
DEFAULT_EFFORT: dict[Tier, Effort | None] = {"S": "low", "M": "medium", "L": None}
# Fixed mode -> (tier, handbook and calculator on)
FIXED_MODES: dict[Mode, tuple[Tier, bool]] = {
    "fixed_S_rag": ("S", True),
    "fixed_M_rag": ("M", True),
    "fixed_L_rag": ("L", True),
    "fixed_L_plain": ("L", False),
}


def initial_plan(
    analysis: Analysis, probe: float, request: RouteRequest, policy: PolicyConfig
) -> Plan:
    """The round-0 plan. `probe` is the handbook's top-1 similarity to the question."""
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
    tier: Tier = "S"
    floor = policy.risk_floor["high"]
    if analysis.risk == "high" and TIER_ORDER.index(floor) > TIER_ORDER.index(tier):
        tier = floor
        reasons.append(f"High-risk topic, so it starts on tier {tier}.")
    else:
        reasons.append("Starts on the small model (tier S).")

    effort = DEFAULT_EFFORT[tier]
    if tier == "M" and analysis.reasoning_depth >= policy.effort.m_high_from_depth:
        effort = "high"
        reasons.append(f"Reasoning depth {analysis.reasoning_depth}, so high effort.")

    retrieve = analysis.needs_retrieval or probe >= policy.retrieval.gate_sim
    if analysis.needs_retrieval:
        reasons.append("About Acme Cloud's own plans or policies, so the handbook is searched.")
    elif retrieve:
        reasons.append(f"The handbook looks relevant (similarity {probe:.2f}), so it is searched.")
    if analysis.needs_calculation:
        reasons.append("Needs arithmetic, so the calculator is available.")

    return Plan(
        round=0,
        tier=tier,
        effort=effort,
        retrieve=retrieve,
        web_search=False,
        calculator=analysis.needs_calculation,
        verify=False,
        sample=False,
        reason=" ".join(reasons),
    )


def build_graph(
    plan: Plan, ctx: Context, services: Services, clock: Clock, *, after: list[str]
) -> Graph:
    """The round's nodes: [retrieve] -> generate -> finalize. `after`: ids already run."""
    policy = services.settings.policy
    prefix = f"r{plan.round}"
    nodes: list[Node] = []
    generate_deps = list(after)
    if plan.retrieve:
        nodes.append(
            Node(
                id=f"{prefix}.retrieve",
                type="retrieve",
                deps=list(after),
                run=retrieve_node(ctx, services.retriever),
                timeout_s=policy.node_timeout_s.retrieve,
            )
        )
        generate_deps = [f"{prefix}.retrieve"]
    generate_id = f"{prefix}.generate"
    nodes.append(
        Node(
            id=generate_id,
            type="generate",
            deps=generate_deps,
            run=generate_node(
                ctx,
                services.client,
                node_id=generate_id,
                round_=plan.round,
                tier=plan.tier,
                effort=plan.effort,
                calculator=plan.calculator,
                limits=policy.calculator,
                clock=clock,
            ),
            timeout_s=policy.node_timeout_s.generate,
            tier=plan.tier,
        )
    )
    nodes.append(
        Node(
            id=f"{prefix}.finalize",
            type="finalize",
            deps=[generate_id],
            run=finalize_node(ctx),
            timeout_s=policy.node_timeout_s.finalize,
        )
    )
    return Graph(round=plan.round, nodes=nodes)
