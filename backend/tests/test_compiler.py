"""Plan compiler (blueprint 6.4): analyses map to plans, plans map to graph shapes."""

import numpy as np
import pytest

from app.executor.graph import Clock, Context
from app.planner.compiler import build_graph, initial_plan
from app.schemas import Analysis, RouteRequest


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
        ({}, 0.30, ("S", "low", False, False)),  # short general question
        ({"needs_retrieval": True}, 0.30, ("S", "low", True, False)),  # handbook topic
        ({}, 0.95, ("S", "low", True, False)),  # handbook looks close
        ({"needs_calculation": True}, 0.30, ("S", "low", False, True)),
        ({"needs_retrieval": True, "needs_calculation": True}, 0.8, ("S", "low", True, True)),
        ({"risk": "high"}, 0.30, ("M", "medium", False, False)),  # risk floor
        ({"risk": "high", "reasoning_depth": 4}, 0.30, ("M", "high", False, False)),
        ({"risk": "medium", "reasoning_depth": 5}, 0.30, ("S", "low", False, False)),
    ],
)
def test_round_zero_rules(settings, labels, probe, expected):
    plan = initial_plan(analysis(**labels), probe, ASK, settings.policy)
    assert (plan.tier, plan.effort, plan.retrieve, plan.calculator) == expected
    assert plan.round == 0
    assert not plan.verify and not plan.sample and not plan.web_search
    assert plan.reason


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
