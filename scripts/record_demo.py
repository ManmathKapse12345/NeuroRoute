"""Record the demo's example questions as real traces (blueprint 17, moment 7).

Usage, from the repo root with backend/.venv active, against an API that calls models live:
    python scripts/record_demo.py --base-url http://localhost:8000
    python scripts/record_demo.py --base-url http://localhost:8000 --only billing

For each example in backend/config/examples.yaml and each preference, it asks the question
through POST /v1/route, fetches the full trace and saves it, unchanged except recorded=true, to
backend/data/recorded/<id>.<preference>.json. The API replays these only as a labelled fallback
(backend/app/recorded.py). It spends a little credit: well under $0.01 a question.

Start the API with CACHE_MODE=off for a fresh run. Otherwise a call the server made before comes
from its response cache (with the latency it had live) and the recording repeats that answer.
"""

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parent.parent
EXAMPLES_PATH = REPO / "backend" / "config" / "examples.yaml"
RECORDED_DIR = REPO / "backend" / "data" / "recorded"
PREFERENCES = ("cost", "balanced", "quality")
TIMEOUT_S = 240  # a free Render instance can take a minute to wake up


def request(base_url: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    """GET `path` (or POST `body` as JSON) and parse the JSON reply."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"}
    req = urllib.request.Request(f"{base_url}{path}", data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode("utf-8", "replace")
        raise SystemExit(f"{path}: HTTP {e.code}: {detail}") from e


def summary(trace: dict[str, Any]) -> str:
    """One line: the rounds' tiers and moves, double-checks, calculator calls, cost, cache hits."""
    nodes = [n for r in trace["rounds"] for n in r["nodes"]]
    path = " -> ".join(
        f"{r['plan']['tier']}{'/' + r['plan']['move'] if r['plan'].get('move') else ''}"
        for r in trace["rounds"]
    )
    verdicts = [
        n["verdict"]["verdict"] for n in nodes if n["type"] == "verify" and n.get("verdict")
    ]
    calculator = sum(n["type"] == "tool_call" for n in nodes)
    cached = sum(bool(n.get("cached")) for n in nodes if n.get("model"))
    calls = sum(bool(n.get("model")) for n in nodes)
    final = trace["rounds"][trace["answer_round"]].get("final")
    return (
        f"{path}; double-checked {verdicts or 'no'}; {calculator} calculator call(s); "
        f"{'unsure' if trace['low_confidence'] else 'sure'}; ${trace['totals']['cost_usd']:.5f}; "
        f"{cached}/{calls} calls from the cache; FINAL {final!r}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", required=True, help="for example http://localhost:8000")
    parser.add_argument("--only", help="record only this example id")
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")

    examples = yaml.safe_load(EXAMPLES_PATH.read_text(encoding="utf-8"))["examples"]
    if args.only:
        examples = [e for e in examples if e["id"] == args.only]
        if not examples:
            raise SystemExit(f"no example with id {args.only!r} in {EXAMPLES_PATH.name}")
    RECORDED_DIR.mkdir(parents=True, exist_ok=True)
    for example in examples:
        for preference in PREFERENCES:
            body = {"query": example["question"], "preference": preference}
            answer = request(base_url, "/v1/route", body)
            if answer.get("recorded"):
                raise SystemExit("the API replayed a recording: unset DEMO_FORCE_RECORDED first")
            trace = request(base_url, f"/v1/traces/{answer['trace_id']}")
            trace["recorded"] = True
            path = RECORDED_DIR / f"{example['id']}.{preference}.json"
            text = json.dumps(trace, ensure_ascii=False, indent=2) + "\n"
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"{example['id']}.{preference}: {summary(trace)}")
    print(f"\nSaved to {RECORDED_DIR.relative_to(REPO)}. Review them, then commit.")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # ₹ on a Windows console
    sys.exit(main())
