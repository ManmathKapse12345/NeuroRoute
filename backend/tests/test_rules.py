"""Rules pass (blueprint 6.2): which cues fire, and when the analyzer model can be skipped."""

import re

import pytest

from app.analyzer import rules
from app.analyzer.rules import extract, fallback
from app.settings import BACKEND_DIR

BILLING = (
    "I'm on Starter and upgrade to Pro with 15 days left in a 30-day billing cycle. "
    "How much do I pay now, including GST?"
)


@pytest.fixture
def limits(settings):
    return settings.policy.rules


def run(query, limits, *, has_image=False):
    return extract(query, has_image=has_image, limits=limits)


@pytest.mark.parametrize(
    "query",
    [
        "Hi there!",
        "Thanks a lot, that fixed it!",
        "Good morning, is anyone there?",
        "Hi, how are you?",
    ],
)
def test_chitchat_skips_the_model(query, limits):
    features = run(query, limits)
    assert features.certain
    assert features.analysis.intent == "chitchat"
    assert features.analysis.reasoning_depth == 1
    assert features.analysis.source == "rules"


@pytest.mark.parametrize(
    "query", ["12*7+3", "What is 1999 * 12?", "calculate (4999 - 1999) / 2", "₹1,999 × 12"]
)
def test_bare_arithmetic_skips_the_model(query, limits):
    features = run(query, limits)
    assert features.certain
    assert features.analysis.intent == "math"
    assert features.analysis.needs_calculation


def test_short_question_without_cues_skips_the_model(limits):
    features = run("What is two-factor authentication?", limits)
    assert features.certain
    assert features.analysis.intent == "factual"
    assert not features.analysis.needs_retrieval
    assert features.cues == ()


def test_a_greeting_that_asks_something_is_not_chitchat(limits):
    features = run("Hey, what is two-factor authentication?", limits)
    assert features.certain
    assert features.analysis.intent == "factual"


def test_handbook_question_goes_to_the_model(limits):
    features = run("Can I get a refund 20 days after upgrading to Pro?", limits)
    assert not features.certain
    assert features.cues == ("handbook",)
    assert features.analysis.needs_retrieval


def test_billing_question_needs_the_handbook_and_arithmetic(limits):
    features = run(BILLING, limits)
    assert not features.certain
    assert features.cues == ("handbook", "calculation")
    assert features.analysis.intent == "private_docs"
    assert features.analysis.reasoning_depth == 4


def test_long_question_without_cues_goes_to_the_model(limits):
    features = run(
        "Explain the difference between a process and a thread, and when I should use each one",
        limits,
    )
    assert not features.certain
    assert features.cues == ()


def test_billing_timeline_words_are_not_fresh_information(limits):
    features = run("We're on Pro with 10 days left. How much is charged today?", limits)
    assert "fresh_info" not in features.cues


@pytest.mark.parametrize(
    "query",
    [
        "What's the latest news about UPI outages?",
        "Who won the cricket match today?",
        "What changes for startups in 2027?",
    ],
)
def test_fresh_information(query, limits):
    features = run(query, limits)
    assert "fresh_info" in features.cues
    assert features.analysis.needs_fresh_info


def test_an_old_year_is_not_fresh_information(limits):
    assert "fresh_info" not in run("Who built the first transistor in 1947?", limits).cues


@pytest.mark.parametrize(
    "query",
    [
        "Should I invest my savings in mutual funds?",
        "Can I claim input tax credit on your GST invoices?",
        "Is this dosage safe for a child?",
    ],
)
def test_high_risk(query, limits):
    assert run(query, limits).analysis.risk == "high"


@pytest.mark.parametrize(
    "query",
    [
        "Does the Pro price include GST?",
        "Can you investigate why my deploy failed?",
        "Please diagnose this error: connection refused",
        "Is my data stored with cryptographic keys?",
    ],
)
def test_support_words_are_not_high_risk(query, limits):
    assert run(query, limits).analysis.risk == "low"


def test_an_image_is_never_certain(limits):
    features = run("What does this error mean?", limits, has_image=True)
    assert not features.certain
    assert features.analysis.modality == "image"


def test_fallback_is_labelled(limits):
    features = run("Can I get a refund 20 days after upgrading to Pro?", limits)
    assert fallback(features).source == "rules_fallback"


def _alternatives(pattern: str) -> list[str]:
    """The top-level alternatives of a pattern shaped like \\b(a|b(c|d)|e)\\b."""
    inner = pattern[pattern.index("(") + 1 : pattern.rindex(")")]
    parts, depth, current = [], 0, ""
    for char in inner:
        depth += {"(": 1, ")": -1}.get(char, 0)
        if char == "|" and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    return [*parts, current]


def test_handbook_vocabulary_comes_from_the_handbook():
    """The cue words must be the handbook's own words, not words picked for test questions."""
    pages = (BACKEND_DIR / "data" / "corpus").glob("*.md")
    corpus = " ".join(page.read_text(encoding="utf-8") for page in pages)
    missing = [
        term
        for term in _alternatives(rules._HANDBOOK.pattern)
        if not re.search(rf"\b{term}\b", corpus, re.IGNORECASE)
    ]
    assert missing == []
