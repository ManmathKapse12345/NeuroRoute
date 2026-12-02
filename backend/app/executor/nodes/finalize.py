"""Finalize node: the round's answer, ready to return (blueprint 5 and 6.4).

In M2 a round has one generate node, so finalize takes its answer as it is. From M3 the pipeline
picks the best answer across rounds (highest confidence) and adds the receipt.
"""

from collections.abc import Awaitable, Callable

from app.executor.graph import Context, NodeResult


def finalize_node(ctx: Context) -> Callable[[NodeResult], Awaitable[None]]:
    async def run(out: NodeResult) -> None:
        if ctx.answer is None:
            out.error = "no answer to return"
        elif ctx.final is None:
            out.summary = "answer returned; it has no FINAL line"
        else:
            out.summary = f"answer returned; FINAL: {ctx.final}"

    return run
