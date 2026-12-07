"""Web search node (blueprint 6.7, a Should; added 2026-12-08): Tavily results for the question.

It runs beside the handbook search, before the answer. Its results go to the answer and to the
second-model check as a WEB RESULTS block (nodes/generate.py, nodes/verify.py). A failure is
recorded and the round goes on without the web (runner.py).
"""

from collections.abc import Awaitable, Callable

from app.executor.graph import Context, NodeResult
from app.schemas import WebSource
from app.tools.web_search import WebSearch


def web_search_node(ctx: Context, web: WebSearch) -> Callable[[NodeResult], Awaitable[None]]:
    async def run(out: NodeResult) -> None:
        ctx.searched = True  # searched once per request, like the handbook
        out.tool_cost_usd = web.usd_per_search  # Tavily bills the search, whatever it returns
        ctx.web = await web.search(ctx.query)
        out.sources = [WebSource(id=r.id, title=r.title, url=r.url) for r in ctx.web]
        if ctx.web:
            out.summary = f"{len(ctx.web)} web results"
        else:
            out.summary = "the web search found nothing"

    return run
