"""Hand-built round records for tests of the signals and the "why" lines.

Building rounds directly, rather than running the pipeline, lets a test set exactly the trace
event it is about: a verdict, a calculator result, a citation.
"""

from typing import Any

from app.schemas import ChunkRef, NodeRecord, Plan, RoundRecord, Verdict


def plan(tier: str = "S", effort: str | None = "low", **overrides: Any) -> Plan:
    values = {
        "round": 0,
        "tier": tier,
        "effort": effort,
        "retrieve": False,
        "web_search": False,
        "calculator": False,
        "verify": False,
        "sample": False,
        "reason": "start",
    }
    return Plan(**{**values, **overrides})


def node(type_: str, round_: int = 0, **fields: Any) -> NodeRecord:
    values = {
        "id": f"r{round_}.{type_}",
        "type": type_,
        "round": round_,
        "deps": [],
        "t_start_ms": 0,
        "t_end_ms": 1,
        "status": "ok",
    }
    return NodeRecord(**{**values, **fields})


def retrieved(*ids: str, round_: int = 0) -> NodeRecord:
    chunks = [ChunkRef(id=cid, heading="Handbook", score=0.8) for cid in ids]
    return node("retrieve", round_, chunks=chunks)


def checked(verdict: str, round_: int = 0, issue: str = "") -> NodeRecord:
    return node("verify", round_, verdict=Verdict(verdict=verdict, issue=issue))


def calc(output: str, round_: int = 0, status: str = "ok") -> NodeRecord:
    return node("tool_call", round_, output=output, status=status)


def round_(
    final: str | None,
    *nodes: NodeRecord,
    body: str = "",
    current: Plan | None = None,
    **fields: Any,
) -> RoundRecord:
    answer = None if final is None else f"{body}\nFINAL: {final}".strip()
    values = {
        "plan": current or plan(),
        "nodes": list(nodes),
        "answer": answer,
        "final": final,
        "signals": {},
        "p_correct": None,
        "decision": None,
        "stop_reason": None,
    }
    return RoundRecord(**{**values, **fields})
