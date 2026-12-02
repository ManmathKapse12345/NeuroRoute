"""Executor (blueprint 6.5): runs a round's graph layer by layer, in parallel within a layer.

- A layer's nodes start together (asyncio.gather) once everything they depend on has finished.
- Each node has its own timeout (asyncio.wait_for); a node that runs out is marked "timeout".
- A failing node never fails the request. It is marked "error" and the round goes on: a failed
  retrieval means no context, a failed generation means no answer (blueprint 6.5).
- Every node becomes a NodeRecord with timing, tokens, cost and status, even after a timeout,
  because nodes report into their NodeResult as they go.

The budget guard, checked before each node starts, arrives with the escalation ladder in M3.
"""

import asyncio
import logging

from app.executor.graph import Clock, Graph, Node, NodeResult, make_record
from app.schemas import NodeRecord, NodeStatus

log = logging.getLogger(__name__)


async def run(graph: Graph, clock: Clock) -> list[NodeRecord]:
    """Run every node of `graph`; return their records (tool calls follow their generate node)."""
    records: list[NodeRecord] = []
    for layer in graph.layers():
        results = await asyncio.gather(*(_run_node(node, graph.round, clock) for node in layer))
        for node_records in results:
            records.extend(node_records)
    return records


async def _run_node(node: Node, round_: int, clock: Clock) -> list[NodeRecord]:
    result = NodeResult()
    started = clock.ms()
    status: NodeStatus = "ok"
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
    return [record, *result.children]
