"""Web search, measured (added 2026-12-08): does it fire when it should, and is the answer backed
by what it found?

Usage, from the repo root with backend/.venv active (needs TAVILY_API_KEY):
    python bench/web_check.py run        # live, spends credit (about $0.02 of model calls)
    python bench/web_check.py summary    # bench/results/web_check.json from the log

bench/web_items.jsonl has 20 questions written before any run (commit ba82b45): 12 that need
fresh information and are not about Acme Cloud, so they should search, and 8 that should not
(Acme Cloud questions that sound fresh, which the handbook answers, and timeless facts). They are
in everyday wording, not shaped to the rule's words ("today", "latest", "current", a recent year),
so a question the rule misses counts as a miss.

Measured, per question, through NeuroRoute at the balanced preference:
- searched: a web search step ran and returned results;
- cited: the answer cites at least one web result ([w1] to [wN]) that exists.
This is when search fires and whether answers point at their sources. It is not accuracy: the
answers to "fresh" questions change, and nothing here checks them against the truth.

Outputs (added=2026-12-08): bench/raw/web_check.jsonl and bench/results/web_check.json (MEASURED).
"""

import argparse
import asyncio
import dataclasses
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
BACKEND = REPO / "backend"
sys.path[:0] = [p for p in (str(REPO), str(BACKEND)) if p not in sys.path]  # for app and bench

from app import pipeline
from app.schemas import RouteRequest
from app.settings import get_settings
from app.tools.web_search import WebSearch
from bench.break_it import wilson
from bench.run import build_services, openrouter_usage, with_judges

ITEMS_PATH = REPO / "bench" / "web_items.jsonl"
RAW_PATH = REPO / "bench" / "raw" / "web_check.jsonl"
RESULTS_PATH = REPO / "bench" / "results" / "web_check.json"
CITE = re.compile(r"\[w(\d+)\]")


def load(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text("utf-8").splitlines() if x]


async def run() -> int:
    settings = get_settings()
    key = settings.env.tavily_api_key
    if key is None:
        print("Not started: TAVILY_API_KEY is not set in backend/.env.")
        return 1
    policy = settings.policy.web_search
    price = settings.prices.tools[f"tavily/search-{policy.search_depth}"].usd_per_request
    spent = await openrouter_usage(settings)
    cap = settings.policy.benchmark.spend_cap_usd
    print(f"OpenRouter spend ${spent:.4f} of ${cap:.2f}")
    if spent + 0.10 > cap:
        print("Not started: this could pass the spend cap.")
        return 1
    services, cache = build_services(settings, "readwrite", None)
    web = WebSearch(key.get_secret_value(), policy, price)
    services = dataclasses.replace(with_judges(services), web=web)
    done = {r["id"] for r in load(RAW_PATH)}
    try:
        for item in [i for i in load(ITEMS_PATH) if i["id"] not in done]:
            trace = await pipeline.route(RouteRequest(query=item["query"]), services)
            steps = [n for r in trace.rounds for n in r.nodes if n.type == "web_search"]
            searched = any(n.status == "ok" for n in steps)
            results = max((len(n.sources or []) for n in steps), default=0)
            cited = sorted({int(m) for m in CITE.findall(trace.answer or "")})
            record = {
                "id": item["id"],
                "query": item["query"],
                "should_search": item["should_search"],
                "searched": searched,
                "search_status": [n.status for n in steps],
                "cited": cited,
                "cites_a_result": searched and any(1 <= c <= results for c in cited),
                "answer": trace.answer,
                "tier": trace.answer_tier,
                "cost_usd": trace.totals.cost_usd,
                "logged_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "trace": trace.model_dump(mode="json"),
            }
            with RAW_PATH.open("a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            right = searched == item["should_search"]
            print(f"  {item['id']} {'right' if right else 'WRONG'}: searched={searched} "
                  f"cited={cited} {item['query']!r}")  # fmt: skip
    finally:
        await web.aclose()
        await services.client.aclose()
        cache.close()
    return summary()


def _rate(k: int, n: int) -> dict[str, Any]:
    return {"k": k, "n": n, "wilson_95": wilson(k, n)}


def summary() -> int:
    rows = load(RAW_PATH)
    should = [r for r in rows if r["should_search"]]
    should_not = [r for r in rows if not r["should_search"]]
    searched = [r for r in rows if r["searched"]]
    fired = sum(r["searched"] for r in should)
    held = sum(not r["searched"] for r in should_not)
    cites = sum(r["cites_a_result"] for r in searched)
    result = {
        "added": "2026-12-08",
        "label": "MEASURED",
        "what": (
            "20 questions written before the run (bench/web_items.jsonl), through NeuroRoute at "
            "the balanced preference with web search on: whether search ran when it should and "
            "not when it shouldn't, and whether answers that searched cite an existing result. "
            "Not accuracy: nothing checks the answers against the truth."
        ),
        "searched_when_it_should": _rate(fired, len(should)),
        "held_back_when_it_should": _rate(held, len(should_not)),
        "searched_answers_citing_a_result": _rate(cites, len(searched)),
        "missed": [r["query"] for r in should if not r["searched"]],
        "searched_wrongly": [r["query"] for r in should_not if r["searched"]],
        "cost_usd_mean": round(sum(r["cost_usd"] for r in rows) / max(len(rows), 1), 6),
        "cost_label": "ESTIMATED (list prices; a search at Tavily's $0.008 pay-as-you-go)",
        "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    text = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    RESULTS_PATH.write_text(text, encoding="utf-8", newline="\n")
    print(f"Searched when it should: {fired}/{len(should)}; held back: {held}/{len(should_not)}")
    print(f"Searched answers citing a result: {cites}/{len(searched)}")
    print(f"Wrote {RESULTS_PATH.relative_to(REPO)} (MEASURED, added 2026-12-08)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Web search check (added 8 Dec)")
    parser.add_argument("command", choices=["run", "summary"])
    args = parser.parse_args()
    return summary() if args.command == "summary" else asyncio.run(run())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    sys.exit(main())
