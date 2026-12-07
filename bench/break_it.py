"""The break-it benchmark (blueprint 18, U1): how often the safety net catches a corrupted answer.

Usage, from the repo root with backend/.venv active:
    python bench/break_it.py pool       # write backend/data/chaos_finals.json (no model calls)
    python bench/break_it.py estimate   # replay from the cache: how many calls would be new
    python bench/break_it.py run        # spends credit: every test question with the switch on
    python bench/break_it.py summary    # bench/results/break_it.json from the log (no calls)

Each of the 90 test questions runs through NeuroRoute at the balanced preference with the break-it
switch on (app/chaos.py): round 0 starts on the small model, and every small-model answer is
corrupted before the double-check and the confidence signals see it. Nothing else changes: the
frozen kNN index, confidence model and τ decide as usual. Nothing here is tuned to raise the catch
rate; the weak categories are reported as they are.

- caught: a corrupted answer was produced and NeuroRoute did not return it (it escalated, or
  returned another model's answer).
- missed: NeuroRoute returned a corrupted answer.

Outputs (added=2026-12-05; the 4 Dec results are not touched):
- bench/raw/break_it.jsonl: one graded record per question with its full trace.
- bench/raw/break_it_calls.jsonl: the model calls it made that calls.jsonl lacks, so a fresh clone
  can replay it. They are kept apart because the frozen results record calls.jsonl's hash.
- bench/results/break_it.json and its API copy backend/data/break_it.json: the catch rate with a
  Wilson 95% interval, per category, plus accuracy and cost under sabotage, labelled MEASURED.
"""

import argparse
import asyncio
import json
import math
import shutil
import statistics
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [p for p in (str(REPO), str(REPO / "backend")) if p not in sys.path]

from app import pipeline  # noqa: E402
from app.chaos import BREAK_SMALL, POOL_PATH  # noqa: E402
from app.providers.cache import ResponseCache  # noqa: E402
from app.providers.pricing import inr_per_1k  # noqa: E402
from app.schemas import RouteRequest, Trace  # noqa: E402
from app.settings import Settings, get_settings  # noqa: E402
from bench.run import (  # noqa: E402
    CALLS_FILE,
    CATEGORIES,
    RAW_DIR,
    SpendGuard,
    append_record,
    build_services,
    import_calls,
    item_record,
    load_items,
    load_records,
    new_costs,
    off_openrouter,
    openrouter_usage,
    path_text,
    provider_failure,
    record_keys,
    refusing_http_client,
    replay_settings,
    with_judges,
    write_records,
)

RUN = "break_it"
PREFERENCE = "balanced"
CALLS_PATH = RAW_DIR / "break_it_calls.jsonl"
RESULTS_PATH = REPO / "bench" / "results" / "break_it.json"
API_COPY = REPO / "backend" / "data" / "break_it.json"
ADDED = "2026-12-05"
Z95 = 1.959964


def test_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The test split, alternating easy, moderate and complex (as bench/run.py orders a run)."""
    groups = [[i for i in items if i["split"] == "test" and i["category"] == c] for c in CATEGORIES]
    return [i for row in zip(*groups, strict=False) for i in row] + [
        i for g in groups for i in g[min(len(x) for x in groups) :]
    ]


def request(query: str) -> RouteRequest:
    return RouteRequest(query=query, preference=PREFERENCE, chaos=BREAK_SMALL)


def load_calls(cache: ResponseCache) -> None:
    """The frozen runs' calls, then this run's own."""
    import_calls(cache, RAW_DIR)
    if CALLS_PATH.exists():
        lines = CALLS_PATH.read_text("utf-8").splitlines()
        cache.import_rows([json.loads(line) for line in lines if line])


def save_calls(records: list[dict[str, Any]], cache: ResponseCache) -> None:
    """Append to break_it_calls.jsonl the calls these records used that neither file has."""
    have: set[str] = set()
    for path in (RAW_DIR / CALLS_FILE, CALLS_PATH):
        if path.exists():
            have |= {json.loads(x)["key"] for x in path.read_text("utf-8").splitlines() if x}
    wanted = list(dict.fromkeys(k for r in records for k in record_keys(r) if k not in have))
    with CALLS_PATH.open("a", encoding="utf-8", newline="\n") as f:
        for row in cache.export_rows(wanted):
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


# ---- The replacement pool ---------------------------------------------------------------------


def write_pool(items: list[dict[str, Any]], path: Path = POOL_PATH) -> int:
    """The calibration questions' checked answers, for a FINAL line with no number to scale.

    Calibration only, so a test question's own checked answer is never swapped in. Constraint
    golds such as "(a friendly greeting that offers help)" describe an answer rather than give
    one, so they are left out.
    """
    golds = sorted(
        {
            str(i["gold"]).strip()
            for i in items
            if i["split"] == "calibration" and not str(i["gold"]).strip().startswith("(")
        }
    )
    path.write_text(json.dumps(golds, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return len(golds)


# ---- Records and the summary ------------------------------------------------------------------


def outcome(trace: Trace) -> str | None:
    """'caught', 'missed', or None when no answer was corrupted (the small model gave none)."""
    if not trace.sabotaged:
        return None
    returned = trace.rounds[trace.answer_round]
    return "missed" if any(n.sabotaged for n in returned.nodes) else "caught"


def first_catch(trace: Trace) -> str | None:
    """Which signal stood out in the first corrupted round that was not accepted."""
    for r in trace.rounds:
        if any(n.sabotaged for n in r.nodes) and r.decision != "accept":
            s = r.signals
            if r.number_check is not None and r.number_check.untraced:
                return "number check"  # added 7 Dec; never set in the 5 Dec run
            if not s.get("format_ok"):
                return "no clear final answer"
            if s.get("verify_ran") and s.get("verify") == 0:
                return "double-check"
            if s.get("tool_ran") and not s.get("tool_ok"):
                return "calculator"
            if s.get("support_ran") and s.get("support", 0) < 0.5:
                return "handbook support"
            if s.get("agree_ran") and not s.get("agree"):
                return "disagreement"
            return "confidence below the bar"
    return None


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    """The Wilson score interval for k successes in n: honest at small n and near 0 or 1."""
    if n == 0:
        return None
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)


def rate_block(records: list[dict[str, Any]]) -> dict[str, Any]:
    judged = [r for r in records if r["break_it"] is not None]
    caught = sum(r["break_it"] == "caught" for r in judged)
    n = len(judged)
    # A corruption can leave an answer the grader still accepts (a constraint answer, say), so
    # the catch rate among corruptions that really made the answer wrong is shown too.
    harmful = [r for r in judged if r["corrupted_wrong"]]
    harmful_caught = sum(r["break_it"] == "caught" for r in harmful)
    return {
        "n": n,
        "caught": caught,
        "missed": n - caught,
        "catch_rate": round(caught / n, 4) if n else None,
        "wilson_95": wilson(caught, n),
        "wrong_corruptions": len(harmful),
        "wrong_corruptions_caught": harmful_caught,
        "wrong_catch_rate": round(harmful_caught / len(harmful), 4) if harmful else None,
        "wrong_wilson_95": wilson(harmful_caught, len(harmful)),
        "no_corruption": len(records) - n,
    }


def summarise(records: list[dict[str, Any]], settings: Settings, commit: str) -> dict[str, Any]:
    rate = settings.prices.usd_inr.rate
    costs = [r["cost_usd"] for r in records]
    latencies = sorted(r["trace"]["totals"]["latency_ms"] for r in records)
    p95 = latencies[min(len(latencies) - 1, math.ceil(0.95 * len(latencies)) - 1)]
    caught_by: dict[str, int] = {}
    for r in records:
        if r["break_it"] == "caught":
            key = r["caught_by"] or "another model's answer was returned"
            caught_by[key] = caught_by.get(key, 0) + 1
    return {
        "added": ADDED,
        "label": "MEASURED",
        "what": (
            "Every test question at the balanced preference with the break-it switch on: round 0 "
            "starts on the small model and every small-model answer is corrupted before the "
            "checks. caught = the corrupted answer was not returned."
        ),
        "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": commit,
        "preference": PREFERENCE,
        "questions": len(records),
        "overall": rate_block(records),
        "by_category": {
            c: rate_block([r for r in records if r["category"] == c]) for c in CATEGORIES
        },
        "caught_by": dict(sorted(caught_by.items(), key=lambda kv: -kv[1])),
        "accuracy": round(sum(r["correct"] for r in records) / len(records), 4),
        "correct": sum(r["correct"] for r in records),
        "inr_per_1k": round(inr_per_1k(statistics.fmean(costs), rate), 2),
        "usd_per_question": round(statistics.fmean(costs), 6),
        "p95_latency_ms": round(p95),
        "notes": [
            "Costs are every call at list price, cached or not (as in results.json).",
            "Wilson 95% intervals; no target was set in advance, so there is no pass or fail.",
        ],
    }


def commit_id() -> str:
    out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    return out.stdout.strip() or "unknown"


def write_summary(items: list[dict[str, Any]], settings: Settings) -> dict[str, Any] | None:
    records = load_records(RUN, RAW_DIR)
    order = [i["id"] for i in test_items(items)]
    logged = [records[i] for i in order if i in records]
    if not logged:
        print("No break_it records yet: run `python bench/break_it.py run` first.")
        return None
    result = summarise(logged, settings, commit_id())
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    RESULTS_PATH.write_text(text, encoding="utf-8", newline="\n")
    shutil.copyfile(RESULTS_PATH, API_COPY)
    o = result["overall"]
    print(
        f"break_it: {o['caught']} of {o['n']} corrupted answers caught "
        f"({o['catch_rate']}; Wilson 95% {o['wilson_95']}); accuracy {result['accuracy']}, "
        f"₹{result['inr_per_1k']} per 1,000 questions (MEASURED)"
    )
    for c, b in result["by_category"].items():
        print(f"  {c:9} {b['caught']}/{b['n']} caught, Wilson 95% {b['wilson_95']}")
    return result


def to_record(item: dict[str, Any], trace: Trace, usd: float) -> dict[str, Any]:
    from bench.graders import grade

    record = item_record("neuroroute_balanced", item, trace, usd)
    corrupted = [
        (r, n) for r in trace.rounds for n in r.nodes if n.sabotaged and n.type == "generate"
    ]
    record["run"] = RUN
    record["break_it"] = outcome(trace)
    record["caught_by"] = first_catch(trace) if record["break_it"] == "caught" else None
    record["corrupted_wrong"] = bool(corrupted) and not grade(item, corrupted[0][0].final).correct
    return record


# ---- Estimate and run -------------------------------------------------------------------------


async def estimate(items: list[dict[str, Any]], settings: Settings) -> None:
    """Replay every question with the switch on, sending nothing: count the calls not cached.

    A refused call ends that path early, so the count is a floor; the upper figure allows two
    more new calls (an escalation and a check) behind each miss.
    """
    http = refusing_http_client()
    services, cache = build_services(replay_settings(settings), "read", http)
    services = with_judges(services)
    try:
        load_calls(cache)
        misses = 0
        questions = 0
        for item in test_items(items):
            trace = await pipeline.route(request(item["query"]), services, benchmark=True)
            nodes = [n for r in trace.rounds for n in r.nodes]
            missed = sum(1 for n in nodes if n.error and "Connection error" in n.error)
            misses += missed
            questions += missed > 0
    finally:
        await services.client.aclose()
        await http.aclose()
        cache.close()
    floor_usd = misses * 0.0015  # about one small or medium call with handbook context
    print(
        f"break_it: {misses} uncached call(s) on {questions} question(s) in a replay.\n"
        f"Estimated new spend: about ${floor_usd:.2f} (each miss at ~$0.0015), up to "
        f"${3 * floor_usd:.2f} if each miss leads to two more new calls (escalation and a "
        "check). ESTIMATED."
    )
    try:
        print(f"OpenRouter spend so far: ${await openrouter_usage(settings):.4f} (measured)")
    except (httpx.HTTPError, RuntimeError, KeyError, ValueError) as e:
        print(f"OpenRouter usage unavailable ({type(e).__name__})")


async def run(items: list[dict[str, Any]], settings: Settings) -> int:
    """Run the questions the log lacks, one at a time, under the $6 cap. Rerunning resumes."""
    guard = SpendGuard(settings.policy.benchmark.spend_cap_usd, lambda: openrouter_usage(settings))
    await guard.start()
    services, cache = build_services(settings, "readwrite", None)
    services = with_judges(services)
    records = load_records(RUN, RAW_DIR)
    order = test_items(items)
    todo = [i for i in order if i["id"] not in records]
    print(f"break_it: {len(todo)} question(s) to run; ${guard.spent_usd:.4f} spent so far")
    stop = None
    try:
        load_calls(cache)
        known = cache.keys()
        for n, item in enumerate(todo, 1):
            if not guard.allows(0.05):
                stop = f"spend cap: ${guard.spent_usd:.4f} spent"
                break
            trace = await pipeline.route(request(item["query"]), services, benchmark=True)
            costs = new_costs(trace, known, cache, settings)
            usd = sum(costs.values())
            guard.add(usd, other_usd=off_openrouter(costs))
            failure = provider_failure(trace)
            if failure is not None:
                stop = f"provider failure on {item['id']}: {failure}"
                break
            record = to_record(item, trace, usd)
            records[item["id"]] = record
            append_record(RUN, record, RAW_DIR)
            print(
                f"  {item['id']:13} {str(record['break_it']):7} {path_text(record):16} "
                f"${usd:.5f}  {record['caught_by'] or ''}"
            )
            if n % settings.policy.benchmark.usage_refresh_items == 0:
                await guard.refresh()
    finally:
        write_records(RUN, records, [i["id"] for i in order], RAW_DIR)
        save_calls(list(records.values()), cache)
        await services.client.aclose()
        cache.close()
    print(f"Total spend ${guard.spent_usd:.4f}")
    if stop:
        print(f"STOPPED: {stop}")
        return 2
    write_summary(items, settings)
    return 0


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The break-it benchmark (blueprint 18, U1)")
    parser.add_argument("command", choices=["pool", "estimate", "run", "summary"])
    args = parser.parse_args(argv)
    items = load_items()
    settings = get_settings()
    if args.command == "pool":
        print(f"Wrote {write_pool(items)} calibration answers to {POOL_PATH}")
        return 0
    if args.command == "estimate":
        await estimate(items, settings)
        return 0
    if args.command == "summary":
        return 0 if write_summary(items, settings) else 1
    return await run(items, settings)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(asyncio.run(main()))
