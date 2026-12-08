"""Executor (blueprint 6.5): runs a round's graph layer by layer, in parallel within a layer.

- A layer's nodes start together (asyncio.gather) once everything they depend on has finished.
- Budget: before a node that calls a model starts, the guard compares its projected cost, calls
  and time with what is left (planner/budget.py). A refused node never runs; it is recorded as
  `skipped_budget`, and the guard remembers why, for the round's stop reason. Every finished node
  is charged to the guard.
- Each node has its own timeout (asyncio.wait_for); a node that runs out is marked "timeout".
- A failing node never fails the request. It is marked "error" and the round goes on: a failed
  retrieval means no context, a failed generation means no answer, a failed check means no
  verdict (blueprint 6.5).
- Every node becomes a NodeRecord with timing, tokens, cost and status, even after a timeout,
  because nodes report into their NodeResult as they go.
- With `emit` (the streaming endpoints, added 2026-12-08), each node is reported as it starts and
  as it ends (app/events.py); without it nothing changes.
"""

import asyncio
import logging

from app import events
from app.executor.graph import Clock, Graph, Node, NodeResult, make_record
from app.planner.budget import REFUSALS, BudgetGuard
from app.schemas import NodeRecord, NodeStatus

log = logging.getLogger(__name__)


async def run(
    graph: Graph,
    clock: Clock,
    guard: BudgetGuard | None = None,
    emit: events.Emit | None = None,
) -> list[NodeRecord]:
    """Run every node of `graph`; return their records (tool calls follow their generate node)."""
    records: list[NodeRecord] = []
    for layer in graph.layers():
        results = await asyncio.gather(
            *(_run_node(node, graph.round, clock, guard, emit) for node in layer)
        )
        for node_records in results:
            records.extend(node_records)
    return records


async def _run_node(
    node: Node, round_: int, clock: Clock, guard: BudgetGuard | None, emit: events.Emit | None
) -> list[NodeRecord]:
    result = NodeResult()
    started = clock.ms()
    events.node_start(
        emit,
        node_id=node.id,
        node_type=node.type,
        round_=round_,
        tier=node.tier,
        deps=node.deps,
        t_start_ms=started,
    )
    status: NodeStatus = "ok"
    refusal = None
    if guard is not None and node.estimate is not None:
        refusal = guard.refusal(node.estimate())
    if guard is not None and refusal is not None:
        status, result.summary = "skipped_budget", f"not run: it would pass {REFUSALS[refusal]}"
        guard.refused = refusal
    else:
        try:
            await asyncio.wait_for(node.run(result), node.timeout_s)
        except TimeoutError:
            status, result.error = "timeout", f"no result within {node.timeout_s:g} s"
        except Exception as e:  # one failing node must not fail the request (blueprint 6.5)
            log.exception("node %s failed", node.id)
            status, result.error = "error", f"{type(e).__name__}: {e}"
        if status == "ok" and result.error is not None:
            status = "error"  # the node finished but reported a failure, e.g. an empty answer
    record = make_record(
        node_id=node.id,
        node_type=node.type,
        round_=round_,
        deps=node.deps,
        tier=node.tier,
        started_ms=started,
        ended_ms=clock.ms(),
        status=status,
        result=result,
    )
    if guard is not None:
        guard.charge(record)
    for done in (record, *result.children):
        events.node_done(emit, done)
    return [record, *result.children]
