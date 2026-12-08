"""F1 measured: the one-line switch gives the benchmark's answers (added 2026-12-08).

Usage, from the repo root with backend/.venv active (no model calls, no API key needed):
    python bench/endpoint_check.py

The benchmark measured NeuroRoute by calling pipeline.route() directly. Priya never does that: she
points the official OpenAI SDK at /v1/chat/completions. This check closes the gap. It sends each of
the 90 test questions, at each of the three preferences (model neuroroute-cost, -balanced and
-quality), through the real API app with the official OpenAI Python SDK, and also asks
pipeline.route() the same question the way bench/run.py does, from the same cache. Then it compares:

1. endpoint vs pipeline: does the switch change anything? This is the claim F1 makes.
2. endpoint vs the frozen logs (bench/raw/neuroroute_<preference>.jsonl): does the endpoint give
   what the benchmark measured? Where it doesn't, the row says whether the direct pipeline replay
   differs from the log in the same way, which makes it a replay difference (the cache keeps one
   answer per request, so a run that got a model error there replays differently), not the
   endpoint's.

How it stays free and honest:
- The SDK talks to the app in this process (FastAPI's TestClient, which is an httpx client), so the
  request passes through the real endpoint, its validation, masking, hand-off check and trace store.
- Model answers come only from the response cache loaded from bench/raw/calls.jsonl, and every
  outgoing HTTP request is refused (bench/run.py's refusing client). A question whose calls aren't
  in the cache fails and is counted, never paid for.
- Conditions that differ from the public API are only those a replay needs: web search off (the
  4 Dec runs had none), the per-visitor rate limit off (270 requests from one "visitor"), the daily
  spend cap raised (replayed calls are priced at list price but cost nothing), and a throwaway
  SQLite file. They are written into the result.

"Same" means the same FINAL line, answering model, number of step-ups and cost (to 1e-8 USD). The
endpoint is also checked against its own trace: the SDK's message, token usage and the trace and
cost headers. Each endpoint answer is graded with the benchmark's grader. Nothing is tuned and
nothing frozen changes: the output is a new file, bench/results/endpoint_check.json, MEASURED.
"""

import functools
import json
import sys
import tempfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
BACKEND = REPO / "backend"
sys.path[:0] = [p for p in (str(REPO), str(BACKEND)) if p not in sys.path]  # for app and bench

from fastapi.testclient import TestClient
from openai import OpenAI

from app import pipeline
from app.api.guards import limiter
from app.main import create_app
from app.providers.cache import ResponseCache
from app.schemas import Trace
from app.settings import Settings, get_settings
from bench.break_it import wilson
from bench.run import (
    RAW_DIR,
    ROUTED,
    import_calls,
    item_record,
    load_items,
    load_records,
    refusing_http_client,
    replay_settings,
    request_for,
    run_items,
)

RESULTS_PATH = REPO / "bench" / "results" / "endpoint_check.json"
MODEL_FOR = {pref: f"neuroroute-{pref}" for pref in ROUTED.values()}
RUN_FOR = {pref: run for run, pref in ROUTED.items()}
COST_TOLERANCE_USD = 1e-8  # the cost header prints 8 decimals
PARTS = ("final", "tier", "escalations", "cost")
SDK_PARTS = ("message", "usage", "trace_header", "cost_header")


def check_settings(settings: Settings, sqlite_path: Path) -> Settings:
    """The API's settings, changed only where a free, offline replay needs it (module docstring)."""
    settings = replay_settings(settings)
    env = settings.env.model_copy(
        update={
            "sqlite_path": sqlite_path,
            "cache_mode": "read",
            "tavily_api_key": None,
            "daily_spend_cap_usd": 1_000.0,
            "demo_force_recorded": False,
        }
    )
    policy = settings.policy.model_copy(
        update={"web_search": settings.policy.web_search.model_copy(update={"enabled": False})}
    )
    return settings.model_copy(update={"env": env, "policy": policy})


def compare(expected: dict[str, Any], got: dict[str, Any]) -> dict[str, bool]:
    """Which parts of two answer records are the same (records as bench/run.py writes them)."""
    return {
        "final": got["final"] == expected["final"],
        "tier": got["tier"] == expected["tier"],
        "escalations": got["escalations"] == expected["escalations"],
        "cost": abs(got["cost_usd"] - expected["cost_usd"]) <= COST_TOLERANCE_USD,
    }


def sdk_agrees(content: str | None, usage: Any, headers: Any, trace: Trace) -> dict[str, bool]:
    """Whether what the OpenAI SDK handed back agrees with the trace the server saved."""
    totals = trace.totals
    cost_header = headers.get("x-neuroroute-cost-usd")
    return {
        "message": content == trace.answer,
        "usage": usage is not None
        and usage.prompt_tokens == totals.tokens_in
        and usage.completion_tokens == totals.tokens_out,
        "trace_header": headers.get("x-neuroroute-trace") == trace.id,
        "cost_header": cost_header is not None
        and abs(float(cost_header) - totals.cost_usd) <= COST_TOLERANCE_USD,
    }


def via_endpoint(
    sdk: OpenAI, http: TestClient, item: dict[str, Any], preference: str
) -> tuple[dict[str, Any], dict[str, bool]] | str:
    """One question through /v1/chat/completions: its record and the SDK checks, or why it
    failed."""
    try:
        raw = sdk.chat.completions.with_raw_response.create(
            model=MODEL_FOR[preference],
            messages=[{"role": "user", "content": item["query"]}],
        )
    except Exception as e:  # any SDK error is a failure of the switch, and is reported as one
        return f"{type(e).__name__}: {e}"
    completion = raw.parse()
    trace_id = raw.headers.get("x-neuroroute-trace")
    if not trace_id:
        return "no X-NeuroRoute-Trace header"
    response = http.get(f"/v1/traces/{trace_id}")
    if response.status_code != 200:
        return f"trace {trace_id} not found ({response.status_code})"
    trace = Trace.model_validate(response.json())
    if trace.handoff or not trace.rounds:
        return f"handed off to a person ({trace.handoff_reason})"
    record = item_record(RUN_FOR[preference], item, trace, 0.0)
    content = completion.choices[0].message.content
    return record, sdk_agrees(content, completion.usage, raw.headers, trace)


def via_pipeline(http: TestClient, item: dict[str, Any], preference: str) -> dict[str, Any]:
    """The same question the way the benchmark asks it: pipeline.route() with benchmark=True, on
    the app's own services and cache."""
    run = RUN_FOR[preference]
    services = http.app.state.services  # type: ignore[attr-defined]
    call = functools.partial(pipeline.route, benchmark=True)
    assert http.portal is not None  # set inside `with TestClient(...)`
    trace = http.portal.call(call, request_for(run, item["query"]), services)
    return item_record(run, item, trace, 0.0)


def check_item(
    sdk: OpenAI, http: TestClient, item: dict[str, Any], preference: str, logged: dict[str, Any]
) -> dict[str, Any]:
    """One row of the result: the endpoint against the pipeline and against the log."""
    row: dict[str, Any] = {
        "id": item["id"],
        "category": item["category"],
        "preference": preference,
        "logged_final": logged["final"],
        "logged_correct": logged["correct"],
    }
    result = via_endpoint(sdk, http, item, preference)
    if isinstance(result, str):
        return row | {
            "failure": result,
            "final": None,
            "correct": False,
            "sdk": {},
            "vs_pipeline": {},
            "vs_log": {},
            "same_as_pipeline": False,
            "same_as_log": False,
            "pipeline_differs_from_log_too": None,
        }
    record, checks = result
    direct = via_pipeline(http, item, preference)
    vs_pipeline = compare(direct, record)
    vs_log = compare(logged, record)
    return row | {
        "failure": None,
        "final": record["final"],
        "correct": record["correct"],
        "sdk": checks,
        "vs_pipeline": vs_pipeline,
        "vs_log": vs_log,
        "same_as_pipeline": all(vs_pipeline.values()) and all(checks.values()),
        "same_as_log": all(vs_log.values()) and all(checks.values()),
        # True: the direct replay differs from the log in exactly the same parts.
        "pipeline_differs_from_log_too": compare(logged, direct) == vs_log,
    }


def block(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts for one slice: same as the pipeline, same as the log, and accuracy both ways."""
    n = len(rows)
    answered = [r for r in rows if r["failure"] is None]
    same_pipeline = sum(r["same_as_pipeline"] for r in rows)
    same_log = sum(r["same_as_log"] for r in rows)
    replay_only = sum(
        not r["same_as_log"] and bool(r["pipeline_differs_from_log_too"]) for r in rows
    )
    return {
        "n": n,
        "answered": len(answered),
        "failed": n - len(answered),
        "same_as_pipeline": same_pipeline,
        "same_as_pipeline_wilson_95": wilson(same_pipeline, n),
        "same_as_log": same_log,
        "same_as_log_wilson_95": wilson(same_log, n),
        "differs_from_log_without_endpoint_too": replay_only,
        "vs_pipeline": {p: sum(r["vs_pipeline"].get(p, False) for r in rows) for p in PARTS},
        "vs_log": {p: sum(r["vs_log"].get(p, False) for r in rows) for p in PARTS},
        "sdk_agrees": {p: sum(r["sdk"].get(p, False) for r in rows) for p in SDK_PARTS},
        "correct_via_endpoint": sum(r["correct"] for r in answered),
        "correct_in_benchmark_log": sum(r["logged_correct"] for r in rows),
    }


def run_check(items: list[dict[str, Any]], settings: Settings) -> list[dict[str, Any]]:
    """Every logged test question at every preference, through the endpoint and the pipeline."""
    rows: list[dict[str, Any]] = []
    app = create_app(settings=settings, http_client=refusing_http_client())
    with TestClient(app) as http:
        sdk = OpenAI(base_url="http://testserver/v1", api_key="any", http_client=http)
        for run, preference in ROUTED.items():
            logs = load_records(run, RAW_DIR)
            for item in [i for i in run_items(run, items) if i["id"] in logs]:
                row = check_item(sdk, http, item, preference, logs[item["id"]])
                if not (row["same_as_pipeline"] and row["same_as_log"]):
                    print(f"  {preference} {item['id']}: {_difference(row)}")
                rows.append(row)
            done = [r for r in rows if r["preference"] == preference]
            print(
                f"{MODEL_FOR[preference]}: same as the pipeline "
                f"{sum(r['same_as_pipeline'] for r in done)}/{len(done)}, as the log "
                f"{sum(r['same_as_log'] for r in done)}/{len(done)}"
            )
    return rows


def main() -> int:
    items = load_items()
    limiter.enabled = False  # one in-process "visitor" sends 270 requests; see the docstring
    with tempfile.TemporaryDirectory() as tmp:
        settings = check_settings(get_settings(), Path(tmp) / "endpoint_check.sqlite")
        cache = ResponseCache(settings.env.sqlite_path, "readwrite")
        loaded = import_calls(cache, RAW_DIR)
        cache.close()
        print(f"Loaded {loaded} response(s) from bench/raw/calls.jsonl into a throwaway cache")
        rows = run_check(items, settings)
    result = {
        "added": "2026-12-08",
        "label": "MEASURED",
        "what": (
            "The 90 test questions at each preference, sent with the official OpenAI Python SDK "
            "to /v1/chat/completions and answered from the response cache (bench/raw/calls.jsonl). "
            "Each answer is compared with pipeline.route() asked the same question from the same "
            "cache (the benchmark's own code path), and with the frozen benchmark logs. Same means "
            "the same FINAL line, answering model, number of step-ups and cost, and an SDK reply "
            "(message, usage, trace and cost headers) that matches the saved trace."
        ),
        "conditions": [
            "no model calls: every outgoing HTTP request refused, answers from the cache",
            "web search off (the 4 Dec runs had none)",
            "per-visitor rate limit off and daily spend cap raised, for one local client",
            "single-turn requests: one user message, no system message",
        ],
        "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "openai_sdk": _sdk_version(),
        "overall": block(rows),
        "by_preference": {
            p: block([r for r in rows if r["preference"] == p]) for p in ROUTED.values()
        },
        "by_category": {
            c: block([r for r in rows if r["category"] == c])
            for c in ("easy", "moderate", "complex")
        },
        "failures": dict(Counter(r["failure"] for r in rows if r["failure"])),
        "differences": [r for r in rows if not (r["same_as_pipeline"] and r["same_as_log"])],
    }
    text = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    RESULTS_PATH.write_text(text, encoding="utf-8", newline="\n")
    o = result["overall"]
    print(
        f"\nSame as the pipeline: {o['same_as_pipeline']}/{o['n']} "
        f"(Wilson 95% {o['same_as_pipeline_wilson_95']})\n"
        f"Same as the frozen log: {o['same_as_log']}/{o['n']}; of the rest, "
        f"{o['differs_from_log_without_endpoint_too']} differ the same way without the endpoint\n"
        f"Right through the endpoint {o['correct_via_endpoint']}/{o['n']}, "
        f"in the log {o['correct_in_benchmark_log']}/{o['n']}"
    )
    print(f"Wrote {RESULTS_PATH.relative_to(REPO)} (MEASURED, added 2026-12-08)")
    return 0


def _difference(row: dict[str, Any]) -> str:
    if row["failure"]:
        return f"failed: {row['failure']}"
    off_pipeline = [p for p, ok in {**row["vs_pipeline"], **row["sdk"]}.items() if not ok]
    off_log = [p for p, ok in row["vs_log"].items() if not ok]
    parts = []
    if off_pipeline:
        parts.append(f"differs from the pipeline in {', '.join(off_pipeline)}")
    if off_log:
        too = " (the direct replay too)" if row["pipeline_differs_from_log_too"] else ""
        parts.append(f"differs from the log in {', '.join(off_log)}{too}")
    return "; ".join(parts) + f"; FINAL {row['logged_final']!r} -> {row['final']!r}"


def _sdk_version() -> str:
    import openai

    return openai.__version__


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    sys.exit(main())
