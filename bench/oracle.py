"""Labels and the oracle (blueprint 9): which tiers answered each question right in the fixed runs.

- labels(): for every item that fixed_S_rag, fixed_M_rag and fixed_L_rag all logged, whether each
  tier's answer was graded correct.
- oracle tier: the cheapest tier that was right, or None when none was. An all-knowing router
  would send the question there; M4 scores NeuroRoute's routing against it.
- --write-knn: backend/data/knn.npz, the kNN estimate's index (backend/app/estimator/knn.py): the
  60 calibration questions, embedded with bge-small exactly as the API embeds a query, and their
  S, M and L labels. No model calls; test questions are never in it.

Usage, from the repo root with backend/.venv active:
    python bench/oracle.py              # labels and the oracle, per split (measured)
    python bench/oracle.py --write-knn  # also (re)build backend/data/knn.npz
"""

import argparse
import sys
from pathlib import Path
from typing import Any

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [p for p in (str(REPO), str(REPO / "backend")) if p not in sys.path]

from app.estimator.embed import Embedder, TextEmbedder
from app.estimator.knn import KNN_PATH, TIERS, KnnIndex
from app.schemas import Tier
from bench.run import RAW_DIR, load_items, load_records

TIER_RUNS: dict[Tier, str] = {"S": "fixed_S_rag", "M": "fixed_M_rag", "L": "fixed_L_rag"}

Labels = dict[str, dict[Tier, bool]]


def labels(raw: Path = RAW_DIR) -> Labels:
    """Per item id: did each tier's fixed run answer it correctly? Only items all three logged."""
    runs = {tier: load_records(run, raw) for tier, run in TIER_RUNS.items()}
    common = set.intersection(*(set(records) for records in runs.values()))
    return {
        item_id: {tier: bool(runs[tier][item_id]["correct"]) for tier in TIERS}
        for item_id in sorted(common)
    }


def oracle_tier(label: dict[Tier, bool]) -> Tier | None:
    """The cheapest tier that answered correctly; None if none did."""
    return next((tier for tier in TIERS if label[tier]), None)


def build_knn(items: list[dict[str, Any]], known: Labels, embedder: TextEmbedder) -> KnnIndex:
    """The calibration questions with their labels and query embeddings, in items.jsonl order."""
    chosen = [i for i in items if i["split"] == "calibration" and i["id"] in known]
    missing = [i["id"] for i in items if i["split"] == "calibration" and i["id"] not in known]
    if missing:
        raise SystemExit(f"no S/M/L labels yet for {missing}: finish the fixed runs first")
    return KnnIndex(
        ids=[i["id"] for i in chosen],
        queries=[i["query"] for i in chosen],
        vectors=np.stack([embedder.query(i["query"]) for i in chosen]),
        correct=np.array([[known[i["id"]][t] for t in TIERS] for i in chosen], dtype=bool),
    )


def report(items: list[dict[str, Any]], known: Labels) -> None:
    """Per split: how many items each tier got right, and where the oracle sends them."""
    print("Labels from the fixed runs (measured; each tier with the handbook and the calculator)")
    print(f"{'split':12} {'items':>5} {'S right':>8} {'M right':>8} {'L right':>8}  oracle tier")
    for split in ("calibration", "test"):
        ids = [i["id"] for i in items if i["split"] == split and i["id"] in known]
        if not ids:
            continue
        right = {t: sum(known[i][t] for i in ids) for t in TIERS}
        oracle = [oracle_tier(known[i]) for i in ids]
        mix = ", ".join(f"{t} {oracle.count(t)}" for t in TIERS)
        print(
            f"{split:12} {len(ids):5} {right['S']:8} {right['M']:8} {right['L']:8}  "
            f"{mix}, none right {oracle.count(None)}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write-knn", action="store_true", help=f"(re)build {KNN_PATH.name}")
    args = parser.parse_args(argv)
    items = load_items()
    known = labels()
    report(items, known)
    if args.write_knn:
        index = build_knn(items, known, Embedder())
        index.save(KNN_PATH)
        right = index.correct.sum(axis=0)
        print(
            f"\nWrote {KNN_PATH.relative_to(REPO)}: {len(index.ids)} calibration questions; "
            f"right on S {right[0]}, M {right[1]}, L {right[2]}"
        )
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
