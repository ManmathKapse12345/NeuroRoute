"""Demo-moment checks (blueprint section 17), run against a local or deployed API.

Usage:  python scripts/demo_check.py --base-url https://<api>.onrender.com

Milestone 1 checks only that the API is up. Each later milestone adds the moments it builds:
1-3 in M2, 4 in M3, 6 in M4, 5 and 7 in M5. The exit code is 0 only if every built check passes.
Uses only the standard library, so it runs without the backend's virtualenv.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable

# A sleeping free Render instance takes about a minute to wake up.
TIMEOUT_S = 90

NOT_BUILT_YET = [
    ("1", "The two-line switch (OpenAI SDK gets an answer and a trace header)", "M2"),
    ("2", "A general question draws one small-model node", "M2"),
    ("3", "A refund question searches the handbook and cites real chunks", "M2"),
    ("4", "A billing question escalates and is double-checked", "M3"),
    ("5", "A receipt beside every answer", "M5"),
    ("6", "The before/after card matches results.json", "M4"),
    ("7", "Recorded fallback replays, labelled recorded", "M5"),
]


def check_health(base_url: str) -> tuple[bool, str]:
    """GET /health returns {"status": "ok"}."""
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(f"{base_url}/health", timeout=TIMEOUT_S) as response:
            body = json.loads(response.read())
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        return False, f"unreachable: {e}"
    seconds = time.perf_counter() - started
    ok = body.get("status") == "ok"
    return ok, f"status={body.get('status')} commit={body.get('commit')} ({seconds:.1f} s)"


CHECKS: list[tuple[str, str, Callable[[str], tuple[bool, str]]]] = [
    ("0", "The API is up (GET /health)", check_health),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", required=True, help="for example http://localhost:8000")
    base_url = parser.parse_args().base_url.rstrip("/")

    print(f"Demo-moment checks against {base_url}\n")
    all_ok = True
    for number, name, check in CHECKS:
        ok, detail = check(base_url)
        all_ok = all_ok and ok
        print(f"  [{'PASS' if ok else 'FAIL'}] {number}. {name}: {detail}")
    for number, name, milestone in NOT_BUILT_YET:
        print(f"  [----] {number}. {name}: arrives in {milestone}")
    print("\nAll built checks passed." if all_ok else "\nSome checks FAILED.")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
