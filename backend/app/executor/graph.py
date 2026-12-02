"""A round's plan as a graph of typed nodes, and the state the nodes share (blueprint 6.4, 6.5).

A node is an id, a type, the ids it waits for, a timeout, and a `run` coroutine. `run` fills in a
NodeResult as it goes (model calls, chunks, a summary), so the runner can record what a node did
even when it times out half-way.

Dependencies on ids outside the graph (the analyzer, or an earlier round's nodes) are already
done. They are kept so the UI can draw the edges, and the runner skips them when scheduling.
"""

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import numpy as np

from app.providers.client import LLMResult
from app.rag.retriever import ScoredChunk
from app.schemas import ChunkRef, NodeRecord, NodeStatus, NodeType, Tier


class Clock:
    """Milliseconds since the request started. Node start and end times use it (replay)."""

    def __init__(self) -> None:
        self._start = time.perf_counter()

    def ms(self) -> float:
        return round((time.perf_counter() - self._start) * 1000, 1)


@dataclass
class Context:
    """What the nodes of one request share."""

    query: str
    operator_notes: str | None  # the client's own system message (F1, blueprint 6.8)
    query_vector: np.ndarray
    benchmark: bool  # benchmark calls never use live-only fallbacks
    found: list[ScoredChunk] = field(default_factory=list)  # set by retrieve
    answer: str | None = None  # set by generate: the full text, FINAL line included
    final: str | None = None  # the FINAL line's text


@dataclass
class NodeResult:
    """What a node reports back. It fills this in while running."""

    summary: str = ""
    calls: list[LLMResult] = field(default_factory=list)  # every model call, in order
    chunks: list[ChunkRef] = field(default_factory=list)
    children: list[NodeRecord] = field(default_factory=list)  # tool_call nodes
    error: str | None = None


@dataclass
class Node:
    id: str  # "r0.generate": round, then type
    type: NodeType
    deps: list[str]
    run: Callable[[NodeResult], Awaitable[None]]
    timeout_s: float
    tier: Tier | None = None


@dataclass
class Graph:
    round: int
    nodes: list[Node]

    def layers(self) -> list[list[Node]]:
        """The nodes in topological layers: each layer needs only nodes in earlier layers."""
        ids = {node.id for node in self.nodes}
        done: set[str] = set()
        remaining = list(self.nodes)
        layers: list[list[Node]] = []
        while remaining:
            ready = [n for n in remaining if all(d in done or d not in ids for d in n.deps)]
            if not ready:
                stuck = [node.id for node in remaining]
                raise ValueError(f"round {self.round}: dependency cycle among {stuck}")
            layers.append(ready)
            done.update(node.id for node in ready)
            remaining = [node for node in remaining if node.id not in done]
        return layers


def make_record(
    *,
    node_id: str,
    node_type: NodeType,
    round_: int,
    deps: list[str],
    tier: Tier | None,
    started_ms: float,
    ended_ms: float,
    status: NodeStatus,
    result: NodeResult,
) -> NodeRecord:
    """A trace record for one node: its timing and status, with its model calls summed."""
    calls = result.calls
    fallback = next((call.fallback_from for call in calls if call.fallback_from), None)
    return NodeRecord(
        id=node_id,
        type=node_type,
        round=round_,
        deps=deps,
        tier=tier,
        model=calls[-1].key if calls else None,
        t_start_ms=started_ms,
        t_end_ms=ended_ms,
        status=status,
        tokens_in=sum(call.tokens_in for call in calls),
        tokens_out=sum(call.tokens_out for call in calls),
        reasoning_tokens=sum(call.reasoning_tokens for call in calls),
        cost_usd=round(sum(call.cost_usd for call in calls), 8),
        model_calls=len(calls),
        cached=bool(calls) and all(call.cached for call in calls),
        usage_estimated=any(call.usage_estimated for call in calls),
        fallback_from=fallback,
        error=result.error,
        summary=result.summary,
        chunks=result.chunks,
        cache_keys=[call.cache_key for call in calls],
    )
