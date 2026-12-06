"""Copy only held-out test items into the backend deployment bundle for U5.

The API needs the rubric and gold answer to grade a live request, but the API response never
returns either. This deterministic export lets Render deploy from `backend/` without changing the
frozen source dataset or exposing calibration items to the endpoint.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "bench" / "items.jsonl"
TARGET = ROOT / "backend" / "data" / "heldout_items.jsonl"


def main() -> None:
    lines = SOURCE.read_text(encoding="utf-8").splitlines()
    heldout = [line for line in lines if line and json.loads(line)["split"] == "test"]
    TARGET.write_text("\n".join(heldout) + "\n", encoding="utf-8")
    print(f"Wrote {len(heldout)} held-out items to {TARGET.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
