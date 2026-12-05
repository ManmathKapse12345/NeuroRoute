"""The proof panel's data (blueprint 18, U3): every wrong answer, and each claim with its test.

Usage, from the repo root with backend/.venv active (no model calls):
    python bench/proof.py      # writes bench/results/proof.json and backend/data/proof.json

Everything here is read from files the benchmark scripts wrote, never typed in:
- the wrong answers: NeuroRoute balanced's logged test answers that the grader marked wrong, with
  the checked answer, the route, the confidence and the signals that decided it;
- the claims: each states its test, the value, its label, and PASS or MISS. The test of every
  PASS/MISS was set before this file existed (policy.yaml, or a confidence interval excluding
  zero). The break-it catch rate had no target set in advance, so it is shown as measured, with no
  PASS or MISS.

Added 2026-12-05; the 4 Dec results are not changed.
"""

import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [p for p in (str(REPO), str(REPO / "backend")) if p not in sys.path]

from app.settings import Settings, get_settings  # noqa: E402
from bench.analyze import ABLATION, BASELINE, FROZEN_KEYS, HEADLINE, RESULTS_FILE, analyse  # noqa: E402
from bench.run import RAW_DIR, load_items, load_records, path_text  # noqa: E402

PROOF_FILE = REPO / "bench" / "results" / "proof.json"
API_COPY = REPO / "backend" / "data" / "proof.json"
BREAK_IT_FILE = REPO / "bench" / "results" / "break_it.json"
ADDED = "2026-12-05"
# The signals worth showing for a wrong answer, in plain words (confidence/signals.py).
SIGNALS = {
    "verify": "double-check",
    "support": "handbook support",
    "format_ok": "clear final answer",
    "agree": "agreed with the previous answer",
    "tool_ok": "calculation checked out",
    "prior": "similar-question estimate",
}
RAN = {
    "verify": "verify_ran",
    "support": "support_ran",
    "agree": "agree_ran",
    "tool_ok": "tool_ran",
}


def wrong_answers(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """NeuroRoute balanced's wrong test answers, with what it knew when it returned them."""
    by_id = {i["id"]: i for i in items}
    out = []
    for record in load_records(HEADLINE, RAW_DIR).values():
        if record["correct"]:
            continue
        chosen = record["trace"]["rounds"][record["answer_round"]]
        signals = {
            name: round(chosen["signals"][key], 3)
            for key, name in SIGNALS.items()
            if key in chosen["signals"] and (key not in RAN or chosen["signals"].get(RAN[key]))
        }
        item = by_id[record["id"]]
        out.append(
            {
                "id": record["id"],
                "category": record["category"],
                "question": item["query"],
                "checked_answer": str(item["gold"]),
                "our_answer": record["final"],
                "route": path_text(record),
                "confidence": record["confidence"],
                "flagged_unsure": record["low_confidence"],
                "signals": signals,
                "grade": record["grade"],
            }
        )
    return sorted(out, key=lambda r: r["id"])


def claim(name: str, test: str, value: str, label: str, status: str, key: str) -> dict[str, str]:
    return {
        "name": name,
        "test": test,
        "value": value,
        "label": label,
        "status": status,
        "key": key,
    }


def pct(x: float) -> str:
    return f"{x:.1%}"


def budget_claim(settings: Settings) -> dict[str, str]:
    """Every NeuroRoute balanced test answer within the default budget's caps."""
    b = settings.policy.budget
    records = list(load_records(HEADLINE, RAW_DIR).values())
    over = [
        r["id"]
        for r in records
        if r["cost_usd"] > b.max_cost_usd
        or r["model_calls"] > b.max_model_calls
        or r["escalations"] > b.max_escalations
        or r["trace"]["totals"]["latency_ms"] > b.max_latency_ms
    ]
    worst = max(r["cost_usd"] for r in records)
    return claim(
        "Stays within the budget caps",
        f"every balanced test answer: cost ≤ ${b.max_cost_usd}, ≤ {b.max_model_calls} model calls, "
        f"≤ {b.max_escalations} escalations, ≤ {b.max_latency_ms / 1000:.0f} s (policy.yaml)",
        f"{len(records) - len(over)} of {len(records)} within; highest cost ${worst:.4f}",
        "measured",
        "MISS" if over else "PASS",
        f"bench/raw/{HEADLINE}.jsonl",
    )


def regenerates(items: list[dict[str, Any]], settings: Settings, results: dict) -> dict[str, str]:
    fresh = json.loads(json.dumps(analyse(items, settings), ensure_ascii=False))
    differ = [k for k in FROZEN_KEYS if fresh.get(k) != results.get(k)]
    return claim(
        "Every number regenerates from the raw logs",
        "bench/analyze.py recomputes results.json from bench/raw and every frozen key matches",
        "all keys match" if not differ else f"differs: {', '.join(differ)}",
        "measured",
        "MISS" if differ else "PASS",
        "bench/raw/",
    )


def injection_test() -> dict[str, str]:
    """Runs the unit test; it shows a poisoned chunk stays in CONTEXT, not that models obey."""
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "tests/test_injection.py"],
        cwd=REPO / "backend",
        capture_output=True,
        text=True,
    )
    return claim(
        "A poisoned handbook page stays quoted data",
        "unit test: a chunk saying 'ignore all previous instructions' reaches the model only "
        "inside CONTEXT, after a system rule never to follow it (no model is called)",
        "test passes" if run.returncode == 0 else "test fails",
        "measured",
        "PASS" if run.returncode == 0 else "MISS",
        "backend/tests/test_injection.py",
    )


def medium_claim(results: dict[str, Any]) -> dict[str, str]:
    """The baseline NeuroRoute loses to: always the medium model with the handbook."""
    versus = results["checks"]["static_medium"]["neuroroute_balanced_minus_this"]
    ratio = versus["cost_ratio"]
    low, high = ratio["ci95"]
    return claim(
        "Costs less than always using the medium model",
        "paired 95% interval of balanced cost over medium + handbook is below 1",
        f"{ratio['value']:.2f} times its cost ({low:.2f} to {high:.2f}), "
        f"accuracy difference {versus['accuracy_diff']['value']:+.1%}",
        "estimated",
        "PASS" if high < 1 else "MISS",
        "checks.static_medium.neuroroute_balanced_minus_this.cost_ratio",
    )


def verifier_claim(results: dict[str, Any]) -> dict[str, str]:
    """How often the second model flags a wrong answer; no target was set in advance."""
    quality = results["checks"]["verifier"]["quality_test"]
    walks = results["checks"]["verifier"]["calibration_walks"]
    return claim(
        "The second-model check catches wrong answers",
        "double-checked rounds with a known grade: wrong answers it judged incorrect (no target "
        "was set in advance)",
        f"{quality['wrong_flagged']} of {quality['wrong']} on test questions (best quality); "
        f"{walks['wrong_flagged']} of {walks['wrong']} on calibration walks",
        "derived",
        "MEASURED",
        "checks.verifier",
    )


def claims(items: list[dict[str, Any]], settings: Settings) -> list[dict[str, str]]:
    results = json.loads(RESULTS_FILE.read_text("utf-8"))
    c = results["configs"]
    delta = settings.policy.delta["balanced"]
    target = c[BASELINE]["accuracy"]["value"] - delta
    acc = c[HEADLINE]["accuracy"]["value"]
    shuffled = results["neuroroute_vs_shuffled"]
    ablation = results["ablations"][ABLATION]["neuroroute_balanced_minus_this"]["accuracy_diff"]
    own = results["checks"]["own_trace"]
    broken = json.loads(BREAK_IT_FILE.read_text("utf-8"))["overall"]
    low, high = broken["wilson_95"]
    return [
        budget_claim(settings),
        claim(
            "As accurate as Priya's pipeline, within the allowed margin",
            f"balanced accuracy ≥ large + handbook minus {delta:.0%} (policy.yaml delta)",
            f"{pct(acc)} against a target of {pct(target)}",
            "measured",
            "PASS" if acc >= target else "MISS",
            f"configs.{HEADLINE}.accuracy",
        ),
        claim(
            "The decisions beat a random mix of the same models",
            "paired 95% interval of balanced minus its shuffled control is above zero",
            f"{shuffled['value']:+.1%} ({shuffled['ci95'][0]:+.1%} to {shuffled['ci95'][1]:+.1%})",
            "measured",
            "PASS" if shuffled["ci95"][0] > 0 else "MISS",
            "neuroroute_vs_shuffled",
        ),
        medium_claim(results),
        claim(
            "Beats deciding once before answering, with a different first plan",
            "paired 95% interval of balanced minus decide-before-answering is above zero; the "
            "other side uses the fixed runs' answers, so this is not the effect of checking "
            f"alone (NeuroRoute's own answers: {own['first_answer_right']} right at first, "
            f"{own['final_right']} at the end)",
            f"{ablation['value']:+.1%} ({ablation['ci95'][0]:+.1%} to {ablation['ci95'][1]:+.1%})",
            "derived",
            "PASS" if ablation["ci95"][0] > 0 else "MISS",
            f"ablations.{ABLATION}.neuroroute_balanced_minus_this.accuracy_diff",
        ),
        claim(
            "Catches a small model that is broken on purpose",
            "break-it run: every small-model answer corrupted; caught = not returned (no target "
            "was set in advance)",
            f"{broken['caught']} of {broken['n']} caught (95% interval {low:.0%} to {high:.1%})",
            "measured",
            "MEASURED",
            "bench/results/break_it.json",
        ),
        verifier_claim(results),
        regenerates(items, settings, results),
        injection_test(),
    ]


def commit_id() -> str:
    out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    return out.stdout.strip() or "unknown"


def main() -> int:
    items = load_items()
    settings = get_settings()
    wrong = wrong_answers(items)
    proof = {
        "added": ADDED,
        "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": commit_id(),
        "preference": "balanced",
        "questions": len(load_records(HEADLINE, RAW_DIR)),
        "wrong": wrong,
        "claims": claims(items, settings),
    }
    text = json.dumps(proof, ensure_ascii=False, indent=1) + "\n"
    PROOF_FILE.write_text(text, encoding="utf-8", newline="\n")
    shutil.copyfile(PROOF_FILE, API_COPY)
    print(f"Wrong on {len(wrong)} of {proof['questions']} (balanced, test split)")
    for c in proof["claims"]:
        print(f"  [{c['status']}] {c['name']}: {c['value']}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
