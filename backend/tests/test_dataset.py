"""Benchmark dataset integrity: item format, balanced categories, frozen splits, and every key fact
present in the handbook page it cites. Runs over bench/items.jsonl and backend/data/corpus/."""

import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ITEMS_PATH = REPO / "bench" / "items.jsonl"
SPLITS_PATH = REPO / "bench" / "splits.json"
DATA = REPO / "backend" / "data"

ITEMS = [json.loads(line) for line in ITEMS_PATH.read_text(encoding="utf-8").splitlines() if line]
CONSTRAINT_KEYS = {"max_words", "must_include", "must_include_any", "must_not_include"}


def _sources(item: dict) -> list[str]:
    return [s for s in [item.get("source"), *item.get("extra_sources", [])] if s]


def test_ids_are_unique():
    ids = [item["id"] for item in ITEMS]
    assert len(ids) == len(set(ids))


def test_categories_are_balanced():
    counts = Counter(item["category"] for item in ITEMS)
    assert set(counts) == {"easy", "moderate", "complex"}
    assert max(counts.values()) - min(counts.values()) <= 1
    assert len(ITEMS) >= 40


@pytest.mark.parametrize("item", ITEMS, ids=[i["id"] for i in ITEMS])
def test_item_has_what_its_grader_needs(item):
    assert {"id", "split", "category", "query", "grader", "gold"} <= set(item)
    assert item["split"] in {"calibration", "test"}
    assert item["query"].strip()
    grader = item["grader"]
    if grader == "numeric":
        float(item["gold"])
    elif grader == "key_facts":
        assert item["key_facts"] and all(fact.strip() for fact in item["key_facts"])
    elif grader == "exact_norm":
        assert isinstance(item.get("aliases", []), list)
    elif grader == "constraint":
        assert item["constraints"] and set(item["constraints"]) <= CONSTRAINT_KEYS
    else:
        pytest.fail(f"unknown grader {grader!r}")


def test_splits_json_matches_the_items():
    splits = json.loads(SPLITS_PATH.read_text(encoding="utf-8"))
    for split in ("calibration", "test"):
        assert splits[split] == [item["id"] for item in ITEMS if item["split"] == split]
    assert splits["items_sha256"] == hashlib.sha256(ITEMS_PATH.read_bytes()).hexdigest()


def test_each_category_is_about_forty_percent_calibration():
    splits = json.loads(SPLITS_PATH.read_text(encoding="utf-8"))
    for category, count in splits["counts"].items():
        size = count["calibration"] + count["test"]
        assert count["calibration"] == round(splits["calibration_share"] * size), category


@pytest.mark.parametrize("item", ITEMS, ids=[i["id"] for i in ITEMS])
def test_sources_exist(item):
    for source in _sources(item):
        if source.startswith("gsm8k:test:"):
            continue
        assert (DATA / source).is_file(), source


@pytest.mark.parametrize(
    "item", [i for i in ITEMS if i["grader"] == "key_facts"], ids=lambda i: i["id"]
)
def test_key_facts_appear_in_the_cited_pages(item):
    text = " ".join((DATA / s).read_text(encoding="utf-8") for s in _sources(item)).lower()
    for fact in item["key_facts"]:
        assert fact.lower() in text, f"{fact!r} not found in {_sources(item)}"
