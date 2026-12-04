"""Plan compiler (blueprint 6.4): analyses map to plans, plans map to graph shapes."""

import numpy as np
import pytest

from app.executor.graph import Clock, Context
from app.planner.budget import Projector
from app.planner.compiler import build_graph, initial_plan
from app.schemas import Analysis, Estimate, RouteRequest


def analysis(**overrides):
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


ASK = RouteRequest(query="question")


@pytest.mark.parametrize(
    ("labels", "probe", "expected"),
    [
        ({}, 0.30, ("S", "low", False, False, False)),  # short general question
        ({"needs_retrieval": True}, 0.30, ("S", "low", True, False, False)),  # handbook topic
        ({}, 0.95, ("S", "low", True, False, False)),  # handbook looks close
        ({"needs_calculation": True}, 0.30, ("S", "low", False, True, False)),
        (
            {"needs_retrieval": True, "needs_calculation": True},
            0.8,
            ("S", "low", True, True, False),
        ),
        ({"risk": "high"}, 0.30, ("M", "medium", False, False, True)),  # risk floor, checked
        ({"risk": "high", "reasoning_depth": 4}, 0.30, ("M", "high", False, False, True)),
        ({"risk": "medium", "reasoning_depth": 5}, 0.30, ("S", "low", False, False, False)),
    ],
)
def test_round_zero_rules(settings, labels, probe, expected):
    """Without an estimate the start tier is S (fixed runs and tests); flags as in blueprint 6.4."""
    plan = initial_plan(analysis(**labels), probe, ASK, settings.policy)
    assert (plan.tier, plan.effort, plan.retrieve, plan.calculator, plan.verify) == expected
    assert plan.round == 0 and plan.move is None
    assert not plan.sample and not plan.web_search
    assert plan.reason


def estimate(start_tier, p_s=0.9, knn_used=True):
    return Estimate(
        p_ok={"S": p_s, "M": 0.95, "L": 0.97},
        start_tier=start_tier,
        complexity=1 - p_s,
        knn_used=knn_used,
        neighbours=[],
    )


@pytest.mark.parametrize(
    ("start", "risk", "preference", "expected"),
    [
        ("S", "low", "balanced", ("S", False)),
        ("M", "low", "balanced", ("M", False)),
        ("L", "low", "balanced", ("L", True)),  # tier L is always checked
        ("S", "high", "balanced", ("M", True)),  # the risk floor raises the estimate's tier
        ("S", "low", "quality", ("S", True)),  # quality checks every answer
    ],
)
def test_the_estimate_picks_the_start_tier(settings, start, risk, preference, expected):
    request = RouteRequest(query="question", preference=preference)
    plan = initial_plan(analysis(risk=risk), 0.3, request, settings.policy, estimate(start))
    assert (plan.tier, plan.verify) == expected


def test_the_reason_says_when_no_model_reached_the_bar(settings):
    """The large model can go first because nothing reached the bar, not because it scored well."""
    bar = settings.policy.start_tier["balanced"]
    low = Estimate(
        p_ok={"S": 0.16, "M": 0.18, "L": 0.18},
        start_tier="L",
        complexity=0.84,
        knn_used=True,
        neighbours=[],
    )
    plan = initial_plan(analysis(), 0.3, ASK, settings.policy, low)
    assert plan.reason.startswith(
        f"Similar past questions give no model the {bar:.2f} needed (large model 0.18), "
        "so it starts on the large model."
    )
    high = initial_plan(analysis(), 0.3, ASK, settings.policy, estimate("S"))
    assert high.reason.startswith(
        f"Similar past questions give the small model 0.90 (needs {bar:.2f})."
    )


def test_a_walk_checks_every_round(settings):
    plan = initial_plan(analysis(), 0.3, ASK, settings.policy, estimate("S"), verify_all=True)
    assert plan.verify


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("fixed_S_rag", ("S", "low", True, True)),
        ("fixed_M_rag", ("M", "medium", True, True)),
        ("fixed_L_rag", ("L", None, True, True)),
        ("fixed_L_plain", ("L", None, False, False)),
    ],
)
def test_fixed_modes_ignore_the_analysis(settings, mode, expected):
    request = RouteRequest(query="question", mode=mode)
    labels = analysis(risk="high", needs_calculation=True)
    plan = initial_plan(labels, 0.1, request, settings.policy)
    assert (plan.tier, plan.effort, plan.retrieve, plan.calculator) == expected


def shape(graph):
    return [(node.id, node.type, node.deps) for node in graph.nodes]


def test_graph_with_retrieval(settings, services):
    plan = initial_plan(analysis(needs_retrieval=True), 0.3, ASK, settings.policy)
    ctx = Context("q", None, np.zeros(384, np.float32), benchmark=False)
    graph = build_graph(plan, ctx, services, Clock(), after=["r0.analyze"])
    assert shape(graph) == [
        ("r0.retrieve", "retrieve", ["r0.analyze"]),
        ("r0.generate", "generate", ["r0.retrieve"]),
        ("r0.finalize", "finalize", ["r0.generate"]),
    ]
    assert graph.nodes[1].tier == "S"


def test_graph_without_retrieval(settings, services):
    plan = initial_plan(analysis(), 0.3, ASK, settings.policy)
    ctx = Context("q", None, np.zeros(384, np.float32), benchmark=False)
    graph = build_graph(plan, ctx, services, Clock(), after=[])
    assert shape(graph) == [
        ("r0.generate", "generate", []),
        ("r0.finalize", "finalize", ["r0.generate"]),
    ]


def test_a_checked_round_verifies_after_generating(settings, services):
    plan = initial_plan(analysis(risk="high"), 0.3, ASK, settings.policy)
    ctx = Context("q", None, np.zeros(384, np.float32), benchmark=False)
    graph = build_graph(plan, ctx, services, Clock(), after=[])
    assert shape(graph) == [
        ("r0.generate", "generate", []),
        ("r0.verify", "verify", ["r0.generate"]),
        ("r0.finalize", "finalize", ["r0.verify"]),
    ]


def test_later_rounds_reuse_the_handbook_search(settings, services):
    plan = initial_plan(analysis(needs_retrieval=True), 0.3, ASK, settings.policy)
    ctx = Context("q", None, np.zeros(384, np.float32), benchmark=False)
    ctx.retrieved = True  # round 0 searched
    later = plan.model_copy(update={"round": 1, "tier": "M", "move": "tier_M"})
    graph = build_graph(later, ctx, services, Clock(), after=["r0.finalize"])
    assert shape(graph) == [
        ("r1.generate", "generate", ["r0.finalize"]),
        ("r1.finalize", "finalize", ["r1.generate"]),
    ]


def test_a_sample_round_asks_again_without_regenerating(settings, services):
    plan = initial_plan(analysis(), 0.3, ASK, settings.policy, estimate("L"))
    ctx = Context("q", None, np.zeros(384, np.float32), benchmark=False)
    sample = plan.model_copy(update={"round": 3, "move": "sample", "sample": True, "verify": False})
    graph = build_graph(sample, ctx, services, Clock(), after=["r2.finalize"])
    assert shape(graph) == [
        ("r3.sample", "sample", ["r2.finalize"]),
        ("r3.finalize", "finalize", ["r3.sample"]),
    ]


def test_model_nodes_carry_a_projected_cost(settings, services):
    projector = Projector(services.settings)
    plan = initial_plan(analysis(risk="high"), 0.3, ASK, settings.policy)
    ctx = Context("q", None, np.zeros(384, np.float32), benchmark=False)
    graph = build_graph(plan, ctx, services, Clock(), after=[], projector=projector)
    generate, verify, finalize = graph.nodes
    projected = generate.estimate()
    assert projected.model_calls == 1 and projected.cost_usd > 0
    assert verify.estimate().model_calls == 0  # nothing to check until generate has answered
    assert finalize.estimate is None
