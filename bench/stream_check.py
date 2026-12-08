"""Streaming and the side-by-side compare, measured (added 2026-12-08).

Usage, from the repo root with backend/.venv active (no model calls, no API key needed):
    python bench/stream_check.py

Three features were "built, not yet measured". Each is checked here on the 90 test questions,
through the real API app in this process, with answers read from the response cache
(bench/raw/calls.jsonl) and every outgoing request refused, exactly as bench/endpoint_check.py
does (same settings changes, written into the result):

1. The Playground's live graph, POST /v1/route/stream, at the three preferences: the `done` event
   gives the same FINAL line, answering model, step-ups and cost as pipeline.route() asked the same
   question from the same cache; and the events drew the whole trace: every step in the saved
   trace started and ended in the stream, and every round sent its end.
2. The OpenAI endpoint with stream=true, at the three preferences, read with the official OpenAI
   SDK: the streamed text equals the saved answer, the last chunk's usage equals the trace's, and
   the trace (its id is the chunks' id) gives the same record as pipeline.route().
3. The Playground's compare, which asks POST /v1/route with mode fixed_L_rag: the same FINAL line,
   model and cost as pipeline.route() in that mode, and as the frozen fixed_L_rag benchmark log.

Nothing is tuned and nothing frozen changes: the output is a new file,
bench/results/stream_check.json, labelled MEASURED.
"""

import functools
import json
import sys
import tempfile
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
from app.settings import get_settings
from bench.break_it import wilson
from bench.endpoint_check import COST_TOLERANCE_USD, MODEL_FOR, check_settings, compare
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

RESULTS_PATH = REPO / "bench" / "results" / "stream_check.json"
COMPARE_RUN = "fixed_L_rag"  # what the Playground's compare asks (Compare.tsx)


def direct(http: TestClient, run: str, item: dict[str, Any]) -> dict[str, Any]:
    """The benchmark's own answer: pipeline.route() on the app's services and cache."""
    services = http.app.state.services  # type: ignore[attr-defined]
    call = functools.partial(pipeline.route, benchmark=True)
    assert http.portal is not None  # set inside `with TestClient(...)`
    trace = http.portal.call(call, request_for(run, item["query"]), services)
    return item_record(run, item, trace, 0.0)


def saved_trace(http: TestClient, trace_id: str) -> Trace:
    response = http.get(f"/v1/traces/{trace_id}")
    response.raise_for_status()
    return Trace.model_validate(response.json())


def parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    """The named events of a server-sent event stream; comment lines are skipped."""
    found = []
    for block in text.split("\n\n"):
        lines = [x for x in block.splitlines() if x and not x.startswith(":")]
        name = next((x[7:] for x in lines if x.startswith("event: ")), None)
        data = next((x[6:] for x in lines if x.startswith("data: ")), None)
        if name is not None and data is not None:
            found.append((name, json.loads(data)))
    return found


def graph_complete(found: list[tuple[str, dict[str, Any]]], trace: Trace) -> bool:
    """Every step of the saved trace ended in the stream, and every step but a calculator call
    also started there (a calculator call takes microseconds and is reported once it has ended,
    by design: app/executor/nodes/generate.py, and liveTrace.ts adds it then); every round ended."""
    started = {d["id"] for e, d in found if e == "node_start"}
    ended = {d["id"] for e, d in found if e == "node_done"}
    nodes = {n.id for r in trace.rounds for n in r.nodes}
    timed = {n.id for r in trace.rounds for n in r.nodes if n.type != "tool_call"}
    rounds_ended = sum(e == "round_end" for e, _ in found)
    return timed <= started and nodes <= ended and rounds_ended == len(trace.rounds)


def check_route_stream(http: TestClient, item: dict[str, Any], run: str) -> dict[str, Any]:
    response = http.post("/v1/route/stream", json=request_for(run, item["query"]).model_dump())
    found = parse_sse(response.text)
    done = next((d for e, d in found if e == "done"), None)
    if response.status_code != 200 or done is None:
        return {"failure": f"no done event (HTTP {response.status_code})"}
    trace = saved_trace(http, done["trace_id"])
    streamed = {
        "final": done["final"],
        "tier": done["tier"],
        "escalations": done["escalations"],
        "cost_usd": done["cost_usd"],
    }
    same = compare(direct(http, run, item), streamed)
    return {
        "failure": None,
        "same": same,
        "graph_complete": graph_complete(found, trace),
        "ok": all(same.values()) and graph_complete(found, trace),
    }


def check_chat_stream(
    sdk: OpenAI, http: TestClient, item: dict[str, Any], run: str
) -> dict[str, Any]:
    try:
        stream = sdk.chat.completions.create(
            model=MODEL_FOR[ROUTED[run]],
            messages=[{"role": "user", "content": item["query"]}],
            stream=True,
        )
        chunks = list(stream)
    except Exception as e:  # any SDK error is a failure of the stream, reported as one
        return {"failure": f"{type(e).__name__}: {e}"}
    if not chunks:
        return {"failure": "no chunks"}
    text = "".join(c.choices[0].delta.content or "" for c in chunks if c.choices)
    usage = chunks[-1].usage
    trace = saved_trace(http, chunks[0].id.removeprefix("chatcmpl-"))
    totals = trace.totals
    sdk_ok = {
        "text": text == trace.answer,
        "usage": usage is not None
        and usage.prompt_tokens == totals.tokens_in
        and usage.completion_tokens == totals.tokens_out,
    }
    same = compare(direct(http, run, item), item_record(run, item, trace, 0.0))
    return {
        "failure": None,
        "same": same,
        "sdk": sdk_ok,
        "ok": all(same.values()) and all(sdk_ok.values()),
    }


def check_compare(http: TestClient, item: dict[str, Any], logged: dict[str, Any]) -> dict[str, Any]:
    response = http.post("/v1/route", json={"query": item["query"], "mode": COMPARE_RUN})
    if response.status_code != 200:
        return {"failure": f"HTTP {response.status_code}"}
    trace = saved_trace(http, response.json()["trace_id"])
    got = item_record(COMPARE_RUN, item, trace, 0.0)
    want = direct(http, COMPARE_RUN, item)
    parts = ("final", "tier", "cost")
    vs_pipeline = {k: v for k, v in _fixed_compare(want, got).items() if k in parts}
    vs_log = {k: v for k, v in _fixed_compare(logged, got).items() if k in parts}
    return {
        "failure": None,
        "same": vs_pipeline,
        "same_as_log": vs_log,
        "correct": got["correct"],
        "logged_correct": logged["correct"],
        "ok": all(vs_pipeline.values()),
    }


def _fixed_compare(expected: dict[str, Any], got: dict[str, Any]) -> dict[str, bool]:
    """compare() for fixed runs, whose records have no step-ups."""
    return {
        "final": got["final"] == expected["final"],
        "tier": got["tier"] == expected["tier"],
        "cost": abs(got["cost_usd"] - expected["cost_usd"]) <= COST_TOLERANCE_USD,
    }


def block(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    ok = sum(bool(r.get("ok")) for r in rows)
    return {
        "n": n,
        "same": ok,
        "same_wilson_95": wilson(ok, n),
        "failed": sum(r.get("failure") is not None for r in rows),
    }


def main() -> int:
    items = load_items()
    limiter.enabled = False  # one in-process "visitor"; see bench/endpoint_check.py
    rows: dict[str, list[dict[str, Any]]] = {"route_stream": [], "chat_stream": [], "compare": []}
    with tempfile.TemporaryDirectory() as tmp:
        settings = check_settings(get_settings(), Path(tmp) / "stream_check.sqlite")
        settings = replay_settings(settings)
        cache = ResponseCache(settings.env.sqlite_path, "readwrite")
        print(f"Loaded {import_calls(cache, RAW_DIR)} response(s) into a throwaway cache")
        cache.close()
        app = create_app(settings=settings, http_client=refusing_http_client())
        with TestClient(app) as http:
            sdk = OpenAI(base_url="http://testserver/v1", api_key="any", http_client=http)
            for run, preference in ROUTED.items():
                logs = load_records(run, RAW_DIR)
                for item in [i for i in run_items(run, items) if i["id"] in logs]:
                    for kind, row in (
                        ("route_stream", check_route_stream(http, item, run)),
                        ("chat_stream", check_chat_stream(sdk, http, item, run)),
                    ):
                        row |= {"id": item["id"], "preference": preference}
                        rows[kind].append(row)
                        if not row.get("ok"):
                            print(f"  {kind} {preference} {item['id']}: {_why(row)}")
                print(f"{preference}: streams checked")
            logs = load_records(COMPARE_RUN, RAW_DIR)
            for item in [i for i in run_items("fixed_L_plain", items) if i["id"] in logs]:
                row = check_compare(http, item, logs[item["id"]]) | {"id": item["id"]}
                rows["compare"].append(row)
                if not row.get("ok"):
                    print(f"  compare {item['id']}: {_why(row)}")
    compare_rows = rows["compare"]
    result = {
        "added": "2026-12-08",
        "label": "MEASURED",
        "what": (
            "The 90 test questions through the live-graph stream (/v1/route/stream) and the OpenAI "
            "endpoint with stream=true, at the three preferences, and through the Playground's "
            "compare (/v1/route, mode fixed_L_rag), answered from the response cache and compared "
            "with pipeline.route() asked the same question. Same means the same FINAL line, "
            "answering model, step-ups (routed only) and cost; for the live graph also every step "
            "and round of the saved trace in the stream; for stream=true also the streamed text "
            "and usage equal to the trace's."
        ),
        "conditions": [
            "no model calls: every outgoing HTTP request refused, answers from the cache",
            "web search off (the 4 Dec runs had none)",
            "per-visitor rate limit off and daily spend cap raised, for one local client",
            "single questions: no earlier messages, no pictures",
        ],
        "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "route_stream": block(rows["route_stream"]),
        "chat_stream": block(rows["chat_stream"]),
        "compare": block(compare_rows)
        | {
            "same_as_frozen_log": sum(
                all(r.get("same_as_log", {}).values()) and not r.get("failure")
                for r in compare_rows
            ),
            "correct": sum(bool(r.get("correct")) for r in compare_rows),
            "correct_in_frozen_log": sum(bool(r.get("logged_correct")) for r in compare_rows),
        },
        "differences": [r | {"kind": k} for k, rs in rows.items() for r in rs if not r.get("ok")],
    }
    text = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    RESULTS_PATH.write_text(text, encoding="utf-8", newline="\n")
    for kind in ("route_stream", "chat_stream", "compare"):
        b = result[kind]
        print(f"{kind}: {b['same']}/{b['n']} same (Wilson 95% {b['same_wilson_95']})")
    c = result["compare"]
    print(
        f"compare vs frozen fixed_L_rag log: {c['same_as_frozen_log']}/{c['n']}; right "
        f"{c['correct']}/{c['n']} (log {c['correct_in_frozen_log']}/{c['n']})"
    )
    print(f"Wrote {RESULTS_PATH.relative_to(REPO)} (MEASURED, added 2026-12-08)")
    return 0


def _why(row: dict[str, Any]) -> str:
    if row.get("failure"):
        return f"failed: {row['failure']}"
    off = [k for k, v in {**row.get("same", {}), **row.get("sdk", {})}.items() if not v]
    if row.get("graph_complete") is False:
        off.append("graph incomplete")
    return "differs in " + ", ".join(off)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    sys.exit(main())
