"""The image and web search measurements (bench/image_check.py, bench/web_check.py, added
2026-12-08): each committed result matches its log and is labelled. No model calls."""

import json

from bench.analyze import REPO

RESULTS = REPO / "bench" / "results"
RAW = REPO / "bench" / "raw"


def _rows(name: str) -> list[dict]:
    return [json.loads(x) for x in (RAW / name).read_text("utf-8").splitlines() if x]


def test_the_image_result_matches_its_log_and_items():
    result = json.loads((RESULTS / "image_check.json").read_text("utf-8"))
    rows = _rows("image_check.jsonl")
    items = [
        json.loads(x)
        for x in (REPO / "bench" / "image_items.jsonl").read_text("utf-8").splitlines()
        if x
    ]
    assert result["label"] == "MEASURED" and result["added"] == "2026-12-08"
    assert result["n"] == len(rows) == len({r["id"] for r in rows})
    assert result["correct"] == sum(r["correct"] for r in rows)
    gold = {i["id"]: i["gold"] for i in items}
    assert all(r["gold"] == gold[r["id"]] for r in rows)  # graded against the committed answers
    assert all((REPO / i["image"]).exists() for i in items)


def test_the_web_result_matches_its_log():
    result = json.loads((RESULTS / "web_check.json").read_text("utf-8"))
    rows = _rows("web_check.jsonl")
    assert result["label"] == "MEASURED" and "Not accuracy" in result["what"]
    should = [r for r in rows if r["should_search"]]
    assert result["searched_when_it_should"]["k"] == sum(r["searched"] for r in should)
    assert result["searched_when_it_should"]["n"] == len(should)
    assert len(result["missed"]) == len(should) - result["searched_when_it_should"]["k"]
