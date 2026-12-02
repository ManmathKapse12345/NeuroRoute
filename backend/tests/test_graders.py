"""Benchmark graders (bench/graders.py, M2 plan decision 6): each reads only the FINAL line."""

import json
from pathlib import Path

import pytest

from bench.graders import grade, normalise, parse_number

ITEMS_PATH = Path(__file__).resolve().parents[2] / "bench" / "items.jsonl"
ITEMS = [json.loads(line) for line in ITEMS_PATH.read_text(encoding="utf-8").splitlines() if line]


def numeric(gold, query=""):
    return {"grader": "numeric", "gold": gold, "query": query}


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("₹1,770", 1770),
        ("₹3,146.67 charged today.", 3146.67),
        ("**₹1,29,990**", 129990),  # Indian commas
        ("$1,234,567.5", 1234567.5),
        ("(4999 - 1999) * 15 / 30 * 1.18 = ₹1,770", 1770),  # the number after the last "="
        ("₹1,500 + 18% GST → ₹1,770", 1770),
        ("18% GST included: ₹1,770", 1770),  # percentages are skipped
        ("₹1.53 lakh", 153000),
        ("2 crore", 20000000),
        ("No number here", None),
    ],
)
def test_parse_number(text, value):
    assert parse_number(text) == (pytest.approx(value) if value is not None else None)


@pytest.mark.parametrize(
    ("question", "final", "value"),
    [
        ("How many seconds are in 3 hours?", "3 hours is 10,800 seconds.", 10800),
        ("If 1 GB is 1,024 MB, how many GB is 5,120 MB?", "5,120 MB is 5 GB.", 5),
        ("How many minutes is 0.1% of a 30-day month?", "0.1% of a 30-day month is 43.2", 43.2),
        ("Is the window 7 or 30 days?", "30 days", 30),  # every number repeated: the first
    ],
)
def test_parse_number_skips_numbers_repeated_from_the_question(question, final, value):
    assert parse_number(final, question) == pytest.approx(value)


def test_a_restated_question_is_graded_on_its_answer():
    item = numeric("720", "How many hours are in a 30-day month?")
    assert grade(item, "A 30-day month has 720 hours.").correct
    assert not grade(item, "A 30-day month has 700 hours.").correct


def test_numeric_tolerance_is_half_a_percent():
    assert grade(numeric("1770"), "₹1,778").correct  # 0.45% off
    assert not grade(numeric("1770"), "₹1,780").correct  # 0.56% off
    assert grade(numeric("2740.65"), "₹2,740.64").correct  # rounding to the paisa


def test_a_missing_final_line_is_wrong():
    for item in (numeric("5"), {"grader": "exact_norm", "gold": "404"}):
        assert grade(item, None).reason == "no FINAL line"
        assert not grade(item, "  ").correct


def test_exact_norm():
    item = {"grader": "exact_norm", "gold": "software as a service", "aliases": []}
    assert grade(item, "SaaS stands for Software-as-a-Service.").correct
    assert not grade(item, "Software service").correct
    code = {"grader": "exact_norm", "gold": "404"}
    assert grade(code, "HTTP 404 (Not Found)").correct
    assert not grade(code, "4040").correct
    alias = {"grader": "exact_norm", "gold": "know your customer", "aliases": ["know your client"]}
    assert grade(alias, "Know Your Client").correct


def test_key_facts_with_alternatives_and_number_words():
    item = {"grader": "key_facts", "key_facts": [["1 year", "12 months"]]}
    assert grade(item, "One year").correct
    assert grade(item, "12 months").correct
    assert not grade(item, "30 days").correct
    no = {"grader": "key_facts", "key_facts": [["no", "not", "cannot", "cant"]]}
    assert grade(no, "No.").correct
    assert grade(no, "You can't.").correct
    assert not grade(no, "Yes, any time.").correct


def test_key_facts_match_whole_words_only():
    item = {"grader": "key_facts", "key_facts": ["10"]}
    assert grade(item, "10 recovery codes").correct
    assert not grade(item, "100 codes").correct
    money = {"grader": "key_facts", "key_facts": ["2,000"]}
    assert grade(money, "₹2000 per referral").correct
    assert grade({"grader": "key_facts", "key_facts": ["5 GB"]}, "5GB").correct
    assert grade({"grader": "key_facts", "key_facts": ["70%"]}, "above 70 %").correct


def test_every_key_fact_is_needed():
    item = {"grader": "key_facts", "key_facts": [["merged", "closed"], ["7 days"]]}
    assert grade(item, "When the PR is merged, or after 7 days without a commit").correct
    assert grade(item, "After 7 days").reason == "missing 'merged'"


def test_constraint_rules():
    rules = {"max_words": 8, "must_include": ["invoice"], "must_not_include": ["unfortunately"]}
    item = {"grader": "constraint", "constraints": rules}
    assert grade(item, "Your invoice is ready").correct
    assert not grade(item, "Your invoice is ready to download from the dashboard now").correct
    assert not grade(item, "Unfortunately your invoice is late").correct
    assert not grade(item, "Your bill is ready").correct
    greeting = {"grader": "constraint", "constraints": {"must_include_any": ["help", "assist"]}}
    assert grade(greeting, "How may I be of assistance?").correct  # words match at their start
    assert not grade(greeting, "Hello there").correct


def test_normalise():
    assert normalise("Can’t: ₹10,00,000 — two days, 5GB!") == "cant 1000000 2 days 5 gb"
    assert normalise("99.9% uptime.") == "99.9% uptime"


@pytest.mark.parametrize(
    "item", [i for i in ITEMS if i["grader"] != "constraint"], ids=lambda i: i["id"]
)
def test_each_gold_answer_passes_its_own_grader(item):
    """Catches a key fact, alias or number that the item's own gold answer can't satisfy."""
    assert grade(item, item["gold"]).correct
