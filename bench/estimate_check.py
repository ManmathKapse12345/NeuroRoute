"""How well the savings estimate sorts questions into easy, moderate and complex (added 2026-12-07).

The savings estimate (backend/app/savings.py) sorts a pasted question by its most similar
calibration questions. This script runs that sorting on the 90 held-out test questions, which are
not in the index, and counts how often it agrees with each question's real category. It calls no
model: only the local embedding model, so it costs nothing.

    python bench/estimate_check.py     # writes bench/results/estimate_check.json and its API copy

Nothing is tuned on this result; it is reported as it comes out, beside every estimate.
"""

import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [p for p in (str(REPO), str(REPO / "backend")) if p not in sys.path]

from app.estimator.embed import Embedder, TextEmbedder  # noqa: E402
from app.estimator.knn import KnnIndex  # noqa: E402
from app.savings import CATEGORIES, categorise  # noqa: E402
from app.settings import KnnPolicy, get_settings  # noqa: E402
from bench.run import load_items  # noqa: E402

CHECK_FILE = REPO / "bench" / "results" / "estimate_check.json"
API_COPY = REPO / "backend" / "data" / "estimate_check.json"
ADDED = "2026-12-07"


def check(
    items: list[dict[str, Any]], embedder: TextEmbedder, index: KnnIndex, policy: KnnPolicy
) -> dict[str, Any]:
    """Agreement with the real category on the test split, and the confusion table."""
    test = [i for i in items if i["split"] == "test"]
    table = {real: {**dict.fromkeys(CATEGORIES, 0), "unlike": 0} for real in CATEGORIES}
    for item in test:
        guess, _ = categorise(embedder.query(item["query"]), index, policy)
        table[item["category"]][guess or "unlike"] += 1
    agreed = sum(table[c][c] for c in CATEGORIES)
    unlike = sum(row["unlike"] for row in table.values())
    return {
        "added": ADDED,
        "label": "measured",
        "split": "test",
        "questions": len(test),
        "agreed": agreed,
        "unlike": unlike,
        "sorted": len(test) - unlike,
        "confusion": table,  # rows: the real category; columns: what the sorting said
        "method": (
            "Each test question's 7 most similar calibration questions vote for their own "
            "category, weighted as the complexity estimate weights them; below the similarity "
            "floor it is "
            "counted as unlike anything tested."
        ),
    }


def main() -> int:
    settings = get_settings()
    report = check(load_items(), Embedder(), KnnIndex.load(), settings.policy.knn)
    text = json.dumps(report, indent=1) + "\n"
    for path in (CHECK_FILE, API_COPY):
        path.write_text(text, encoding="utf-8", newline="\n")
    print(
        f"Sorting agreed with the real category on {report['agreed']} of {report['questions']} "
        f"test questions; {report['unlike']} were unlike anything in the index (measured)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
