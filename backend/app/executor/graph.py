"""A round's plan as a graph of typed nodes, and the state the nodes share (blueprint 6.4, 6.5).

A node is an id, a type, the ids it waits for, a timeout, a `run` coroutine and, for nodes that
call a model, an `estimate` of what it will cost. `run` fills in a NodeResult as it goes (model
calls, chunks, a summary), so the runner can record what a node did even when it times out
half-way. `estimate` is called just before the node would start, when its prompt is known, so the
budget guard can refuse it (6.5, 6.11).

The Context lives for the whole request. Retrieved chunks persist from round to round; the answer,
its calculator results and its verdict belong to one round and are cleared before a round that
writes a new answer.

Dependencies on ids outside the graph (the analyzer, or an earlier round's nodes) are already
done. They are kept so the UI can draw the edges, and the runner skips them when scheduling.
"""

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

import numpy as np

from app.providers.client import LLMResult
from app.rag.retriever import ScoredChunk
from app.schemas import ChunkRef, NodeRecord, NodeStatus, NodeType, Tier, Verdict, WebSource
from app.tools.web_search import WebResult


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
    retrieved: bool = False  # retrieval has run; its chunks serve every later round
    answer: str | None = None  # set by generate: the full text, FINAL line included
    final: str | None = None  # the FINAL line's text
    tool_results: list[str] = field(default_factory=list)  # "calculate(...) = ..." behind answer
    verdict: Verdict | None = None  # set by verify
    sample_answer: str | None = None  # set by sample: a second answer, for the agreement signal
    sample_final: str | None = None
    chaos: bool = False  # the break-it switch: corrupt tier-S answers (app/chaos.py)
    image: str | None = None  # the question's picture as a data URL (app/images.py), never stored
    web: list[WebResult] = field(default_factory=list)  # set by web_search (added 8 Dec)
    searched: bool = False  # the web search has run; its results serve every later round
    searched_on: date = field(default_factory=lambda: datetime.now(UTC).date())

    def new_answer(self) -> None:
        """Forget the previous round's answer, before a round that writes its own."""
        self.answer = self.final = self.verdict = None
        self.tool_results = []
        self.new_sample()

    def new_sample(self) -> None:
        self.sample_answer = self.sample_final = None


@dataclass(frozen=True)
class Projection:
    """What a node is expected to use before it runs (blueprint 6.11)."""

    cost_usd: float = 0.0
    model_calls: int = 0
    latency_ms: float = 0.0


@dataclass
class NodeResult:
    """What a node reports back. It fills this in while running."""

    summary: str = ""
    calls: list[LLMResult] = field(default_factory=list)  # every model call, in order
    chunks: list[ChunkRef] = field(default_factory=list)
    sources: list[WebSource] = field(default_factory=list)  # web_search
    tool_cost_usd: float = 0.0  # web_search: a paid request that is not a model call
    children: list[NodeRecord] = field(default_factory=list)  # tool_call nodes
    error: str | None = None
    final: str | None = None  # generate and sample: the answer's FINAL line
    verdict: Verdict | None = None  # verify
    sabotaged: bool = False  # generate: corrupted by the break-it switch


@dataclass
class Node:
    id: str  # "r0.generate": round, then type
    type: NodeType
    deps: list[str]
    run: Callable[[NodeResult], Awaitable[None]]
    timeout_s: float
    tier: Tier | None = None
    estimate: Callable[[], Projection] | None = None  # None: the node calls no model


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
        cost_usd=round(sum(call.cost_usd for call in calls) + result.tool_cost_usd, 8),
        model_calls=len(calls),
        cached=bool(calls) and all(call.cached for call in calls),
        usage_estimated=any(call.usage_estimated for call in calls),
        fallback_from=fallback,
        error=result.error,
        summary=result.summary,
        chunks=result.chunks,
        sources=result.sources,
        final=result.final,
        verdict=result.verdict,
        sabotaged=result.sabotaged,
        cache_keys=[call.cache_key for call in calls],
    )
