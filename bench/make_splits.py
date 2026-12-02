"""Assign calibration and test splits to benchmark items, and write bench/splits.json.

Why a script: splits must never be hand-picked. Within each category, items without a split are
shuffled with a fixed seed and assigned so that about 40% of the category is calibration and 60% is
test (60 / 90 at the full 150 items, blueprint section 9). Items that already have a split keep it,
so adding items later never moves an existing one. splits.json records the ids, the counts and a
hash of items.jsonl, so any later edit to the items is detectable.

Usage, from the repo root:  python bench/make_splits.py
"""

import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path

BENCH = Path(__file__).resolve().parent
ITEMS = BENCH / "items.jsonl"
SPLITS = BENCH / "splits.json"
SEED = 7
CALIBRATION_SHARE = 0.4


def assign_splits(items: list[dict], seed: int = SEED, share: float = CALIBRATION_SHARE) -> None:
    """Give every item without a split one, keeping each category near the calibration share."""
    by_category: dict[str, list[dict]] = defaultdict(list)
    for item in items:
        by_category[item["category"]].append(item)
    for category, group in sorted(by_category.items()):
        target = round(share * len(group))
        calibration = sum(1 for item in group if item.get("split") == "calibration")
        unassigned = [item for item in group if "split" not in item]
        random.Random(f"{seed}:{category}").shuffle(unassigned)
        for item in unassigned:
            if calibration < target:
                item["split"] = "calibration"
                calibration += 1
            else:
                item["split"] = "test"


def _split_after_id(item: dict) -> dict:
    """Same item with "split" placed right after "id", as in blueprint section 9."""
    ordered = {}
    for key, value in item.items():
        if key == "split":
            continue
        ordered[key] = value
        if key == "id":
            ordered["split"] = item["split"]
    return ordered


def main() -> None:
    items = [json.loads(line) for line in ITEMS.read_text(encoding="utf-8").splitlines() if line]
    assign_splits(items)
    text = "".join(json.dumps(_split_after_id(i), ensure_ascii=False) + "\n" for i in items)
    ITEMS.write_text(text, encoding="utf-8", newline="\n")

    counts: dict[str, dict[str, int]] = defaultdict(lambda: {"calibration": 0, "test": 0})
    for item in items:
        counts[item["category"]][item["split"]] += 1
    splits = {
        "seed": SEED,
        "calibration_share": CALIBRATION_SHARE,
        "items_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "counts": dict(sorted(counts.items())),
        "calibration": [i["id"] for i in items if i["split"] == "calibration"],
        "test": [i["id"] for i in items if i["split"] == "test"],
    }
    SPLITS.write_text(json.dumps(splits, indent=2) + "\n", encoding="utf-8", newline="\n")
    total = {s: len(splits[s]) for s in ("calibration", "test")}
    print(f"{len(items)} items: {total['calibration']} calibration, {total['test']} test")
    for category, count in splits["counts"].items():
        print(f"  {category:9} {count['calibration']:3} calibration  {count['test']:3} test")


if __name__ == "__main__":
    main()
