"""Retrieve node (blueprint 6.6): the handbook chunks closest to the question.

The question's vector was computed once, before planning (blueprint section 1), so this node is a
single matrix-vector product: about a millisecond.
"""

from collections.abc import Awaitable, Callable

from app.executor.graph import Context, NodeResult
from app.rag.retriever import Retriever
from app.schemas import ChunkRef


def retrieve_node(ctx: Context, retriever: Retriever) -> Callable[[NodeResult], Awaitable[None]]:
    async def run(out: NodeResult) -> None:
        ctx.found = retriever.search(ctx.query_vector)
        ctx.retrieved = True
        out.chunks = [
            ChunkRef(id=s.chunk.id, heading=s.chunk.heading, score=s.score) for s in ctx.found
        ]
        if ctx.found:
            out.summary = f"{len(ctx.found)} handbook chunks, best match {ctx.found[0].score:.2f}"
        else:
            out.summary = "no handbook chunk was close enough to the question"

    return run
