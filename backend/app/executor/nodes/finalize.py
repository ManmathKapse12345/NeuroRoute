"""Finalize node: closes a round with its answer (blueprint 5 and 6.4).

It records the round's FINAL line. Whether that answer is returned is the pipeline's decision,
made after the round: it accepts the answer, escalates, or stops and returns the most confident
answer of all rounds (6.11).
"""

from collections.abc import Awaitable, Callable

from app.executor.graph import Context, NodeResult


def finalize_node(ctx: Context) -> Callable[[NodeResult], Awaitable[None]]:
    async def run(out: NodeResult) -> None:
        if ctx.answer is None:
            out.error = "no answer in this round"
        elif ctx.final is None:
            out.summary = "answer ready; it has no FINAL line"
        else:
            out.summary = f"answer ready; FINAL: {ctx.final}"

    return run
