"""Live progress of one request (added 2026-12-08): what the streaming endpoints send as it happens.

Why it is shaped this way:
- One optional callback, `Emit`, is handed down from the API to the pipeline and the executor.
  Where it is None (every benchmark run, /v1/route, the OpenAI endpoint without stream=true)
  nothing changes: the request runs exactly as before and nothing extra is built.
- It is a plain function, not a coroutine: the streaming endpoint puts each event on a queue and
  returns at once, so reporting progress never slows a model call.
- The events say only what the saved trace will say anyway (each step as it starts and as it
  ends, and each round's plan and decision), so the live graph and the replayed one agree.

Events, in the order a request sends them:
- node_start {id, type, round, tier, deps, t_start_ms}: a step began.
- node_done {the step's full NodeRecord}: a step ended, with its status, time and cost.
- round_start {round, plan}: a round's plan was made (its first steps may already have run:
  the transcription and the analyzer belong to round 0 but come before its plan).
- round_end {round, decision, p_correct, threshold, stop_reason}: accepted, stepped up or stopped.
The streaming endpoint then sends done or error itself (app/api/stream.py).
"""

import json
from collections.abc import Callable
from typing import Any

from app.schemas import NodeRecord, NodeType, Plan, RoundRecord, Tier

Emit = Callable[[str, dict[str, Any]], None]


def node_start(
    emit: Emit | None,
    *,
    node_id: str,
    node_type: NodeType,
    round_: int,
    tier: Tier | None,
    deps: list[str],
    t_start_ms: float,
) -> None:
    if emit is not None:
        emit(
            "node_start",
            {
                "id": node_id,
                "type": node_type,
                "round": round_,
                "tier": tier,
                "deps": deps,
                "t_start_ms": t_start_ms,
            },
        )


def node_done(emit: Emit | None, record: NodeRecord) -> None:
    if emit is not None:
        emit("node_done", record.model_dump(mode="json"))


def round_start(emit: Emit | None, plan: Plan) -> None:
    if emit is not None:
        emit("round_start", {"round": plan.round, "plan": plan.model_dump(mode="json")})


def round_end(emit: Emit | None, record: RoundRecord) -> None:
    if emit is not None:
        emit(
            "round_end",
            {
                "round": record.plan.round,
                "decision": record.decision,
                "p_correct": record.p_correct,
                "threshold": record.threshold,
                "stop_reason": record.stop_reason,
            },
        )


def sse(event: str, data: dict[str, Any]) -> str:
    """One server-sent event: its name and its data as one line of JSON."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
