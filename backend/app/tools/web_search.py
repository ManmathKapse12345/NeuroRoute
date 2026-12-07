"""Web search (blueprint 6.7, a Should; added 2026-12-08): Tavily, fetched by the planner.

Why it is shaped this way:
- The search depends only on the question, so the planner fetches it up front, beside the handbook
  search, instead of offering it to the model as a tool (blueprint 6.7). That saves a round trip.
- It runs only for a question that needs fresh information and is not about Acme Cloud (planner/
  compiler.py). The analyzer marks Acme prices as "fresh" too, because prices change; searching the
  web for a made-up company would only bring back noise. Under that rule none of the 150 benchmark
  questions searches, so the measured results still describe the live service.
- Results are never cached: a cached search would not be fresh.
- The question it sends has already had emails and phone numbers masked (app/handoff.py), and a
  question handed to a person never gets here.
- A failed or slow search never stops the answer: the round goes on without it (blueprint 6.5).

Tavily's API, checked 8 Dec 2026 (https://docs.tavily.com/documentation/api-reference/endpoint/search):
POST https://api.tavily.com/search with "Authorization: Bearer <key>"; a basic search costs one
credit (https://docs.tavily.com/documentation/api-credits).
"""

from dataclasses import dataclass
from datetime import date

import httpx

from app.settings import WebSearchPolicy

SEARCH_URL = "https://api.tavily.com/search"


@dataclass(frozen=True)
class WebResult:
    id: str  # "w1", "w2", ...: how the answer cites it
    title: str
    url: str
    content: str


class WebSearchError(RuntimeError):
    """A search that returned no results; the message never contains the key."""


class WebSearch:
    """One Tavily account. Built at API start-up only when TAVILY_API_KEY is set."""

    def __init__(
        self,
        api_key: str,
        policy: WebSearchPolicy,
        usd_per_search: float,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._key = api_key
        self.policy = policy
        self.usd_per_search = usd_per_search
        self._http = http_client or httpx.AsyncClient()
        self._owns_http = http_client is None

    async def search(self, query: str) -> list[WebResult]:
        body = {
            "query": query,
            "search_depth": self.policy.search_depth,
            "max_results": self.policy.max_results,
            "topic": "general",
        }
        try:
            response = await self._http.post(
                SEARCH_URL,
                json=body,
                headers={"Authorization": f"Bearer {self._key}"},
                timeout=self.policy.timeout_s,
            )
        except httpx.HTTPError as e:
            raise WebSearchError(f"Tavily unreachable ({type(e).__name__})") from e
        if response.status_code != 200:
            raise WebSearchError(f"Tavily returned HTTP {response.status_code}")
        items = response.json().get("results") or []
        cap = self.policy.max_chars_per_result
        return [
            WebResult(
                id=f"w{n}",
                title=str(item.get("title") or item.get("url") or ""),
                url=str(item.get("url") or ""),
                content=" ".join(str(item.get("content") or "").split())[:cap],
            )
            for n, item in enumerate(items[: self.policy.max_results], start=1)
            if item.get("url")
        ]

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()


def format_web(results: list[WebResult], searched_on: date) -> str:
    """The WEB RESULTS block the answer is written from, one result per paragraph."""
    lines = [f"WEB RESULTS (searched {searched_on.isoformat()}):"]
    for r in results:
        lines.append(f"[{r.id}] {r.title} ({r.url}): {r.content}")
    return "\n\n".join(lines)
