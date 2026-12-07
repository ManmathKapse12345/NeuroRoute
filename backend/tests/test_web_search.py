"""Web search (added 2026-12-08, app/tools/web_search.py), against a mocked Tavily only.

What must hold: it searches only for fresh information that isn't about Acme Cloud; the results
reach the answer as a WEB RESULTS block; a failed search never stops the answer; the question it
sends is already masked; and without a key, or in the benchmark, nothing is searched.
"""

import json
from dataclasses import replace

import httpx
import pytest

from app.pipeline import route
from app.recorded import Recordings, answer
from app.schemas import RouteRequest
from app.tools.web_search import WebSearch
from tests.conftest import OPENROUTER, ok
from tests.test_pipeline import labels

TAVILY = "api.tavily.com"
FRESH = "What is the latest stable version of Python?"
FRESH_LABELS = labels(
    intent="current_events", domain="software", needs_retrieval=False, needs_fresh_info=True
)


def tavily_reply(n: int = 3) -> httpx.Response:
    results = [
        {"title": f"Result {i}", "url": f"https://example.org/{i}", "content": f"Text {i}."}
        for i in range(1, n + 1)
    ]
    return httpx.Response(200, json={"query": "q", "results": results, "response_time": 0.5})


@pytest.fixture
def web_services(services, fake):
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    web = WebSearch("test-tavily", services.settings.policy.web_search, 0.008, http_client=http)
    return replace(services, web=web)


async def test_fresh_question_searches_the_web_and_the_answer_sees_the_results(
    web_services, fake
):
    fake.add(OPENROUTER, ok(text=FRESH_LABELS), ok(text="Python 3.15 [w1].\nFINAL: 3.15"))
    fake.add(TAVILY, tavily_reply())
    trace = await route(RouteRequest(query=FRESH), web_services)

    search = next(n for n in trace.rounds[0].nodes if n.type == "web_search")
    assert search.status == "ok" and [s.id for s in search.sources] == ["w1", "w2", "w3"]
    assert search.cost_usd == pytest.approx(0.008)
    generate = next(n for n in trace.rounds[0].nodes if n.type == "generate")
    assert "r0.web_search" in generate.deps
    prompt = fake.bodies(OPENROUTER)[1]["messages"]
    web_block = [m["content"] for m in prompt if str(m["content"]).startswith("WEB RESULTS")]
    assert len(web_block) == 1 and "[w1] Result 1 (https://example.org/1): Text 1." in web_block[0]
    assert trace.totals.cost_usd >= 0.008  # the search is priced into the answer's cost
    assert trace.receipt is not None
    assert any("web was searched (3 results)" in line for line in trace.receipt.reasons)

    (sent,) = [r for r in fake.requests if r.url.host == TAVILY]
    assert sent.headers["Authorization"] == "Bearer test-tavily"
    body = json.loads(sent.content)
    assert body["query"] == FRESH and body["max_results"] == 3 and body["search_depth"] == "basic"


async def test_fresh_question_about_acme_cloud_searches_only_the_handbook(web_services, fake):
    # The analyzer calls Acme prices "fresh"; the web knows nothing about a made-up company.
    acme = labels(needs_fresh_info=True)  # needs_retrieval stays true: it is about Acme Cloud
    fake.add(OPENROUTER, ok(text=acme), ok(text="₹4,999 [c1].\nFINAL: 4999"))
    trace = await route(RouteRequest(query="What does Pro cost per month now?"), web_services)
    assert not trace.rounds[0].plan.web_search
    assert not any(r.url.host == TAVILY for r in fake.requests)


async def test_a_failed_search_never_stops_the_answer(web_services, fake):
    fake.add(OPENROUTER, ok(text=FRESH_LABELS), ok(text="Probably 3.14.\nFINAL: 3.14"))
    fake.add(TAVILY, httpx.Response(432, json={"detail": "plan limit"}))
    trace = await route(RouteRequest(query=FRESH), web_services)

    search = next(n for n in trace.rounds[0].nodes if n.type == "web_search")
    assert search.status == "error" and "HTTP 432" in (search.error or "")
    assert "test-tavily" not in (search.error or "")  # the key never reaches the trace
    assert trace.answer == "Probably 3.14."
    prompt = fake.bodies(OPENROUTER)[1]["messages"]
    assert not any(str(m["content"]).startswith("WEB RESULTS") for m in prompt)
    assert trace.receipt is not None
    assert any("didn't return results" in line for line in trace.receipt.reasons)


async def test_without_a_key_nothing_is_searched(services, fake):
    assert services.web is None
    fake.add(OPENROUTER, ok(text=FRESH_LABELS), ok(text="3.14.\nFINAL: 3.14"))
    trace = await route(RouteRequest(query=FRESH), services)
    assert not trace.rounds[0].plan.web_search
    assert all(n.type != "web_search" for n in trace.rounds[0].nodes)


async def test_the_question_is_masked_before_it_is_searched(web_services, fake):
    fake.add(OPENROUTER, ok(text=FRESH_LABELS), ok(text="3.15.\nFINAL: 3.15"))
    fake.add(TAVILY, tavily_reply(1))
    question = f"{FRESH} Email me at priya@example.com"
    await answer(RouteRequest(query=question), web_services, Recordings([], {}))
    (sent,) = [r for r in fake.requests if r.url.host == TAVILY]
    assert "priya@example.com" not in sent.content.decode()
    assert "[email]" in json.loads(sent.content)["query"]


def test_the_benchmark_never_searches(settings):
    from bench.run import build_services

    services, cache = build_services(settings, "off", http=None)
    try:
        assert services.web is None  # the 4 and 5 Dec runs had no web search
    finally:
        cache.close()


def test_native_web_citations_are_normalised_like_handbook_ones():
    from app.executor.nodes.generate import normalise_citations

    assert normalise_citations("Python 3.14【w1】【c3†L1】") == "Python 3.14[w1][c3]"
