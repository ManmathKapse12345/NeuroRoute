"""The number check's measurements (added 2026-12-07): what it catches and what it costs.

Usage, from the repo root with backend/.venv active:
    python bench/number_check.py trial              # calibration split, logged answers (no calls)
    python bench/number_check.py estimate           # replay from the cache: calls that would be new
    python bench/number_check.py run break_it       # spends credit: break-it with the check on
    python bench/number_check.py run balanced       # spends credit: the 90 test questions, balanced
    python bench/number_check.py summary            # bench/results/number_check.json (no calls)

The check (backend/app/confidence/number_check.py) has no threshold of its own, so there is nothing
to tune; these runs only measure it, and every result is written as it comes out.

- trial: on the 60 calibration questions' logged walks (balanced), how often the check flags a
  right answer (a false alarm, which costs an extra step) and a wrong one (a catch). Free.
- break_it: the 5 Dec break-it run again, with the check on. The 5 Dec result (0 of 90) is not
  touched; this run has its own log.
- balanced: NeuroRoute at the balanced preference on the 90 test questions, with the check on,
  beside the frozen 4 Dec run (neuroroute_balanced) on the same questions: what the false alarms
  cost in rupees and whether accuracy moves. The frozen results are not touched.

Outputs (added=2026-12-07):
- bench/raw/number_check_break_it.jsonl, bench/raw/number_check_balanced.jsonl: one graded record
  per question with its full trace.
- bench/raw/number_check_calls.jsonl: the model calls these runs made that the earlier call logs
  lack, so a fresh clone can replay them.
- bench/results/number_check.json and its API copy backend/data/number_check.json, labelled
  MEASURED.
"""

import argparse
import asyncio
import json
import shutil
import statistics
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [p for p in (str(REPO), str(REPO / "backend")) if p not in sys.path]

from app import pipeline  # noqa: E402
from app.confidence import number_check  # noqa: E402
from app.providers.cache import ResponseCache  # noqa: E402
from app.providers.pricing import inr_per_1k  # noqa: E402
from app.rag.ingest import CORPUS_DIR, build_chunks  # noqa: E402
from app.rag.retriever import format_chunk  # noqa: E402
from app.schemas import RouteRequest, Trace  # noqa: E402
from app.settings import Settings, get_settings  # noqa: E402
from bench import break_it  # noqa: E402
from bench.run import (  # noqa: E402
    CALLS_FILE,
    CATEGORIES,
    RAW_DIR,
    WALKS_FILE,
    SpendGuard,
    append_record,
    build_services,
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

ADDED = "2026-12-07"
RUNS = {"break_it": "number_check_break_it", "balanced": "number_check_balanced"}
FROZEN_BALANCED = "neuroroute_balanced"
CALLS_PATH = RAW_DIR / "number_check_calls.jsonl"
RESULTS_PATH = REPO / "bench" / "results" / "number_check.json"
API_COPY = REPO / "backend" / "data" / "number_check.json"
# Rough cost of one uncached call, for the estimate only (list prices, 2 Dec; ESTIMATED).
MISS_USD = {"L": 0.009, "verify": 0.004, "other": 0.0015}


def request(kind: str, query: str) -> RouteRequest:
    if kind == "break_it":
        return break_it.request(query)
    return RouteRequest(query=query, preference="balanced")


def flagged(trace: dict[str, Any] | Trace) -> list[int]:
    """The rounds whose number check found a figure in no source."""
    rounds = trace.rounds if isinstance(trace, Trace) else Trace.model_validate(trace).rounds
    return [i for i, r in enumerate(rounds) if r.number_check and r.number_check.untraced]


def to_record(kind: str, item: dict[str, Any], trace: Trace, usd: float) -> dict[str, Any]:
    if kind == "break_it":
        record = break_it.to_record(item, trace, usd)
    else:
        record = item_record(FROZEN_BALANCED, item, trace, usd)
    record["run"] = RUNS[kind]
    record["number_check_flagged"] = flagged(trace)
    return record


# ---- The calibration trial ---------------------------------------------------------------------


def chunk_texts(settings: Settings) -> dict[str, str]:
    policy = settings.policy
    chunks = build_chunks(CORPUS_DIR, policy.chunking, policy.usage_estimate.chars_per_token)
    return {c.id: format_chunk(c) for c in chunks}


def trial(settings: Settings, raw: Path = RAW_DIR) -> dict[str, Any]:
    """The check on every round of the 60 calibration walks at the balanced preference, against
    each round's logged grade. Walks double-check every round and climb the whole ladder, so this
    covers more rounds per question than a real request would run."""
    texts = chunk_texts(settings)
    tolerance = settings.policy.signals.agree_tolerance
    table: Counter[tuple[str, str, str]] = Counter()
    for line in (raw / WALKS_FILE).read_text("utf-8").splitlines():
        walk = json.loads(line) if line else None
        if walk is None or walk["preference"] != "balanced":
            continue
        trace = Trace.model_validate(walk["trace"])
        for i, graded in enumerate(walk["rounds"]):
            result = number_check.check(
                trace.rounds, i, query=trace.query, chunk_text=texts.get, tolerance=tolerance
            )
            state = "not_checked" if result is None else "flagged" if result.untraced else "passed"
            table[(graded["tier"], "right" if graded["correct"] else "wrong", state)] += 1

    def block(rows: list[tuple[str, str, str]]) -> dict[str, int]:
        counts = {state: sum(table[r] for r in rows if r[2] == state) for state in
                  ("passed", "flagged", "not_checked")}  # fmt: skip
        return counts | {"checked": counts["passed"] + counts["flagged"]}

    keys = list(table)
    return {
        "label": "MEASURED",
        "split": "calibration",
        "preference": "balanced",
        "rounds": sum(table.values()),
        "right": block([k for k in keys if k[1] == "right"]),
        "wrong": block([k for k in keys if k[1] == "wrong"]),
        "by_tier": {
            tier: {
                "right": block([k for k in keys if k[0] == tier and k[1] == "right"]),
                "wrong": block([k for k in keys if k[0] == tier and k[1] == "wrong"]),
            }
            for tier in ("S", "M", "L")
        },
        "what": (
            "Every round of the logged calibration walks (balanced), graded as logged. flagged on "
            "a right answer is a false alarm (an extra step); flagged on a wrong answer is a catch."
        ),
    }


# ---- Calls, estimate and runs -------------------------------------------------------------------


def load_calls(cache: ResponseCache) -> None:
    """The frozen runs' calls, the break-it run's, then these runs' own."""
    break_it.load_calls(cache)
    if CALLS_PATH.exists():
        lines = CALLS_PATH.read_text("utf-8").splitlines()
        cache.import_rows([json.loads(line) for line in lines if line])


def save_calls(records: list[dict[str, Any]], cache: ResponseCache) -> None:
    """Append to number_check_calls.jsonl the calls these records used that no call log has."""
    have: set[str] = set()
    for path in (RAW_DIR / CALLS_FILE, break_it.CALLS_PATH, CALLS_PATH):
        if path.exists():
            have |= {json.loads(x)["key"] for x in path.read_text("utf-8").splitlines() if x}
    wanted = list(dict.fromkeys(k for r in records for k in record_keys(r) if k not in have))
    with CALLS_PATH.open("a", encoding="utf-8", newline="\n") as f:
        for row in cache.export_rows(wanted):
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def miss_usd(trace: Trace) -> tuple[int, float]:
    """Calls the replay could not answer from the cache, and their rough cost (ESTIMATED)."""
    count, usd = 0, 0.0
    for node in (n for r in trace.rounds for n in r.nodes):
        if node.error and "Connection error" in node.error:
            count += 1
            key = "L" if node.tier == "L" else "verify" if node.type == "verify" else "other"
            usd += MISS_USD[key]
    return count, usd


async def estimate(items: list[dict[str, Any]], settings: Settings) -> None:
    """Replay both runs with the check on, sending nothing: what would be new. A refused call ends
    its path early, so each figure is a floor; the upper figure allows two more calls per miss."""
    http = refusing_http_client()
    services, cache = build_services(replay_settings(settings), "read", http, number_check=True)
    services = with_judges(services)
    try:
        load_calls(cache)
        for kind in RUNS:
            done = load_records(RUNS[kind], RAW_DIR)
            todo = [i for i in break_it.test_items(items) if i["id"] not in done]
            misses, usd, questions, flags = 0, 0.0, 0, 0
            for item in todo:
                trace = await pipeline.route(request(kind, item["query"]), services, benchmark=True)
                n, cost = miss_usd(trace)
                misses, usd, questions = misses + n, usd + cost, questions + (n > 0)
                flags += bool(flagged(trace))
            print(
                f"{kind}: {len(todo)} question(s) to run; {misses} uncached call(s) on "
                f"{questions}; number check fired on {flags} in the replay. Estimated new spend "
                f"about ${usd:.2f}, up to ${3 * usd:.2f} (ESTIMATED)."
            )
    finally:
        await services.client.aclose()
        await http.aclose()
        cache.close()
    try:
        print(f"OpenRouter spend so far: ${await openrouter_usage(settings):.4f} (measured)")
    except (httpx.HTTPError, RuntimeError, KeyError, ValueError) as e:
        print(f"OpenRouter usage unavailable ({type(e).__name__})")


async def run(kind: str, items: list[dict[str, Any]], settings: Settings) -> int:
    """Run the questions this run's log lacks, one at a time, under the $6 cap. Rerun resumes."""
    guard = SpendGuard(settings.policy.benchmark.spend_cap_usd, lambda: openrouter_usage(settings))
    await guard.start()
    services, cache = build_services(settings, "readwrite", None, number_check=True)
    services = with_judges(services)
    name = RUNS[kind]
    records = load_records(name, RAW_DIR)
    order = break_it.test_items(items)
    todo = [i for i in order if i["id"] not in records]
    print(f"{name}: {len(todo)} question(s) to run; ${guard.spent_usd:.4f} spent so far")
    stop = None
    try:
        load_calls(cache)
        known = cache.keys()
        for n, item in enumerate(todo, 1):
            if not guard.allows(0.05):
                stop = f"spend cap: ${guard.spent_usd:.4f} spent"
                break
            trace = await pipeline.route(request(kind, item["query"]), services, benchmark=True)
            costs = new_costs(trace, known, cache, settings)
            usd = sum(costs.values())
            guard.add(usd, other_usd=off_openrouter(costs))
            failure = provider_failure(trace)
            if failure is not None:
                stop = f"provider failure on {item['id']}: {failure}"
                break
            record = to_record(kind, item, trace, usd)
            records[item["id"]] = record
            append_record(name, record, RAW_DIR)
            outcome = record.get("break_it") or ("right" if record["correct"] else "wrong")
            fired = "number check" if record["number_check_flagged"] else ""
            print(f"  {item['id']:13} {outcome:7} {path_text(record):16} ${usd:.5f}  {fired}")
            if n % settings.policy.benchmark.usage_refresh_items == 0:
                await guard.refresh()
    finally:
        write_records(name, records, [i["id"] for i in order], RAW_DIR)
        save_calls(list(records.values()), cache)
        await services.client.aclose()
        cache.close()
    print(f"Total spend ${guard.spent_usd:.4f}")
    if stop:
        print(f"STOPPED: {stop}")
        return 2
    write_summary(items, settings)
    return 0


# ---- The summary --------------------------------------------------------------------------------


def cost_block(records: list[dict[str, Any]], rate: float) -> dict[str, Any]:
    """Accuracy and cost of a set of records, figured the same way for both runs compared."""
    usd = statistics.fmean(r["cost_usd"] for r in records)
    return {
        "questions": len(records),
        "correct": sum(r["correct"] for r in records),
        "accuracy": round(sum(r["correct"] for r in records) / len(records), 4),
        "usd_per_question": round(usd, 6),
        "inr_per_1k": round(inr_per_1k(usd, rate), 2),
        "stepped_up": sum(r["escalations"] > 0 for r in records),
        "by_category": {
            c: round(statistics.fmean(r["correct"] for r in records if r["category"] == c), 4)
            for c in CATEGORIES
            if any(r["category"] == c for r in records)
        },
    }


def balanced_block(records: list[dict[str, Any]], settings: Settings) -> dict[str, Any]:
    """The run with the check beside the frozen 4 Dec run, on the same questions."""
    rate = settings.prices.usd_inr.rate
    frozen = load_records(FROZEN_BALANCED, RAW_DIR)
    pairs = [(frozen[r["id"]], r) for r in records if r["id"] in frozen]
    before = [b for b, _ in pairs]
    after = [a for _, a in pairs]
    return {
        "label": "MEASURED",
        "split": "test",
        "before": cost_block(before, rate) | {"run": FROZEN_BALANCED, "frozen": "4 Dec 2026"},
        "after": cost_block(after, rate)
        | {
            "run": RUNS["balanced"],
            "number_check_fired": sum(bool(a["number_check_flagged"]) for a in after),
        },
        "changed": {
            "right_to_wrong": sum(b["correct"] and not a["correct"] for b, a in pairs),
            "wrong_to_right": sum(a["correct"] and not b["correct"] for b, a in pairs),
        },
    }


def break_it_block(records: list[dict[str, Any]], settings: Settings) -> dict[str, Any]:
    after = break_it.summarise(records, settings, break_it.commit_id())
    before_path = break_it.RESULTS_PATH
    before = json.loads(before_path.read_text("utf-8")) if before_path.exists() else {}
    keep = ("questions", "overall", "by_category", "caught_by", "accuracy", "inr_per_1k")
    return {
        "label": "MEASURED",
        "before": {k: before.get(k) for k in ("overall", "accuracy", "inr_per_1k", "generated")},
        "after": {k: after[k] for k in keep}
        | {"number_check_fired": sum(bool(r["number_check_flagged"]) for r in records)},
    }


def write_summary(items: list[dict[str, Any]], settings: Settings) -> dict[str, Any]:
    order = [i["id"] for i in break_it.test_items(items)]
    result: dict[str, Any] = {
        "added": ADDED,
        "label": "MEASURED",
        "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": break_it.commit_id(),
        "rule": (
            "When a round used the handbook or the calculator, every number in its FINAL line "
            "must be within 0.5% of a number in the question, the handbook pages it was given or "
            "a calculator result; otherwise the round is not accepted and the ladder steps up."
        ),
        "trial": trial(settings),
    }
    for kind, block in (("break_it", break_it_block), ("balanced", balanced_block)):
        records = load_records(RUNS[kind], RAW_DIR)
        logged = [records[i] for i in order if i in records]
        result[kind] = block(logged, settings) if logged else None
    result["notes"] = [
        "Costs are every call at list price, cached or not (as in results.json).",
        "The rule has no threshold; nothing was tuned on these results.",
        "The 4 Dec results and the 5 Dec break-it result are unchanged; these are added beside "
        "them.",
    ]
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(result, ensure_ascii=False, indent=1) + "\n"
    RESULTS_PATH.write_text(text, encoding="utf-8", newline="\n")
    shutil.copyfile(RESULTS_PATH, API_COPY)
    report(result)
    return result


def report(result: dict[str, Any]) -> None:
    t = result["trial"]
    print(
        f"trial (calibration, logged): flagged {t['right']['flagged']} of {t['right']['checked']} "
        f"checked right answers and {t['wrong']['flagged']} of {t['wrong']['checked']} checked "
        "wrong ones (MEASURED)"
    )
    if result["break_it"]:
        b = result["break_it"]
        o = b["after"]["overall"]
        was = b["before"]["overall"]
        print(
            f"break_it: {o['caught']} of {o['n']} caught with the check "
            f"(5 Dec: {was['caught']} of {was['n']}) (MEASURED)"
        )
    if result["balanced"]:
        b = result["balanced"]
        before, after = b["before"], b["after"]
        print(
            f"balanced: accuracy {before['accuracy']} -> {after['accuracy']}, "
            f"₹{before['inr_per_1k']} -> ₹{after['inr_per_1k']} per 1,000 questions; "
            f"check fired on {after['number_check_fired']} of {after['questions']} (MEASURED)"
        )


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The number check's measurements (7 Dec)")
    parser.add_argument("command", choices=["trial", "estimate", "run", "summary"])
    parser.add_argument("kind", nargs="?", choices=list(RUNS))
    args = parser.parse_args(argv)
    items = load_items()
    settings = get_settings()
    if args.command == "trial":
        report({"trial": trial(settings), "break_it": None, "balanced": None})
        return 0
    if args.command == "estimate":
        await estimate(items, settings)
        return 0
    if args.command == "summary":
        write_summary(items, settings)
        return 0
    if args.kind is None:
        parser.error("run needs break_it or balanced")
    return await run(args.kind, items, settings)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # ₹ on a Windows console
    sys.exit(asyncio.run(main()))
