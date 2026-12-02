"""Data contracts: input limits, mode names, and a full trace that survives a JSON round trip."""

from typing import get_args

import pytest
from pydantic import ValidationError

from app.schemas import Analysis, Budget, Mode, RouteRequest, Trace

TRACE = {
    "id": "tr_1",
    "created_at": "2026-12-02T10:00:00Z",
    "query": "What is two-factor authentication?",
    "preference": "balanced",
    "analysis": {
        "intent": "factual",
        "domain": "security",
        "risk": "low",
        "modality": "text",
        "needs_retrieval": False,
        "needs_calculation": False,
        "needs_fresh_info": False,
        "reasoning_depth": 1,
        "source": "rules",
    },
    "estimate": {
        "p_ok": {"S": 0.86, "M": 0.9, "L": 0.95},
        "start_tier": "S",
        "complexity": 0.14,
        "knn_used": True,
        "neighbours": [
            {
                "item_id": "easy-005",
                "query": "What does 2FA stand for?",
                "similarity": 0.81,
                "correct": {"S": True, "M": True, "L": True},
            }
        ],
    },
    "rounds": [
        {
            "plan": {
                "round": 0,
                "tier": "S",
                "effort": "low",
                "retrieve": False,
                "web_search": False,
                "calculator": False,
                "verify": False,
                "sample": False,
                "reason": "Short general question, so the small model answered.",
            },
            "nodes": [
                {
                    "id": "generate-0",
                    "type": "generate",
                    "round": 0,
                    "deps": [],
                    "tier": "S",
                    "model": "groq/openai/gpt-oss-20b",
                    "t_start_ms": 3.0,
                    "t_end_ms": 410.0,
                    "status": "ok",
                    "tokens_in": 180,
                    "tokens_out": 120,
                    "reasoning_tokens": 70,
                    "cost_usd": 0.0000738,
                }
            ],
            "answer": "A second proof of identity at login.\nFINAL: a second login step",
            "final": "a second login step",
            "signals": {"prior": 0.86, "format_ok": 1.0},
            "p_correct": 0.83,
            "decision": "accept",
            "stop_reason": None,
        }
    ],
    "answer": "Two-factor authentication asks for a second proof of identity.",
    "confidence": 0.83,
    "low_confidence": False,
    "totals": {
        "cost_usd": 0.0000738,
        "tokens_in": 180,
        "tokens_out": 120,
        "latency_ms": 420.0,
        "model_calls": 1,
        "router_overhead_ms": 10.0,
        "router_overhead_usd": 0.0,
    },
    "receipt": {
        "cost_usd": 0.0000738,
        "fixed_cost_usd": 0.0036,
        "saved_pct": 97.9,
        "inr_per_1k": 6.83,
        "fixed_inr_per_1k": 333.0,
        "basis": "estimated",
        "reasons": ["Short general question, so the small model answered."],
    },
}


def test_trace_round_trips_through_json():
    trace = Trace.model_validate(TRACE)
    again = Trace.model_validate_json(trace.model_dump_json())
    assert again == trace
    assert again.rounds[0].nodes[0].fallback_from is None  # defaults filled in


def test_query_length_limits():
    with pytest.raises(ValidationError):
        RouteRequest(query="")
    with pytest.raises(ValidationError):
        RouteRequest(query="x" * 4001)
    assert RouteRequest(query="hi").preference == "balanced"


def test_run_modes_match_the_benchmark_runs():
    assert set(get_args(Mode)) == {
        "adaptive",
        "fixed_S_rag",
        "fixed_M_rag",
        "fixed_L_rag",
        "fixed_L_plain",
    }


def test_reasoning_depth_is_one_to_five():
    with pytest.raises(ValidationError):
        Analysis.model_validate({**TRACE["analysis"], "reasoning_depth": 6})


def test_budget_must_be_positive():
    with pytest.raises(ValidationError):
        Budget(max_cost_usd=0, max_latency_ms=1000, max_model_calls=1, max_escalations=0)
