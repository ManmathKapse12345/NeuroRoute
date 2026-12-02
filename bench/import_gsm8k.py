"""Add GSM8K test problems to the benchmark as an outside check on arithmetic (blueprint section 9).

GSM8K (OpenAI, MIT licence) is a set of grade-school maths word problems. The selection is
reproducible and not hand-picked: the official test file's line numbers are shuffled with a fixed
seed and the first N are taken. Asking for more later (M2 needs 15) keeps the first ones, and items
already in items.jsonl are skipped.

Usage, from the repo root:
    python bench/import_gsm8k.py --path <test.jsonl> --n 4
where test.jsonl is grade_school_math/data/test.jsonl from https://github.com/openai/grade-school-math
Then run `python bench/make_splits.py` to give the new items a split.
"""

import argparse
import hashlib
import json
import random
from pathlib import Path

BENCH = Path(__file__).resolve().parent
ITEMS = BENCH / "items.jsonl"
SOURCE_URL = (
    "https://raw.githubusercontent.com/openai/grade-school-math/master/"
    "grade_school_math/data/test.jsonl"
)


def gsm8k_item(index: int, record: dict) -> dict:
    """One benchmark item from a GSM8K record; the gold is the number after '####'."""
    gold = record["answer"].split("####")[-1].strip().replace(",", "")
    float(gold)  # every GSM8K answer is a number; fail loudly if not
    return {
        "id": f"cpx-gsm-{index:04d}",
        "category": "complex",
        "query": record["question"],
        "grader": "numeric",
        "gold": gold,
        "source": f"gsm8k:test:{index}",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--path", type=Path, required=True, help="local copy of GSM8K test.jsonl")
    parser.add_argument("--n", type=int, required=True, help="how many problems in total")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()

    raw = args.path.read_bytes()
    lines = raw.decode("utf-8").splitlines()
    order = list(range(len(lines)))
    random.Random(args.seed).shuffle(order)

    existing = {json.loads(line)["id"] for line in ITEMS.read_text(encoding="utf-8").splitlines()}
    new = [gsm8k_item(i, json.loads(lines[i])) for i in order[: args.n]]
    new = [item for item in new if item["id"] not in existing]
    with ITEMS.open("a", encoding="utf-8", newline="\n") as f:
        for item in new:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")

    print(f"GSM8K file: {len(lines)} problems, sha256 {hashlib.sha256(raw).hexdigest()}")
    print(f"Source: {SOURCE_URL}")
    print(f"Added {len(new)} item(s): {', '.join(item['id'] for item in new) or 'none'}")


if __name__ == "__main__":
    main()
