"""The single-answer grader shared by live judge questions and the offline benchmark.

Keeping this code under `app` lets the backend grade an answer when Render deploys only
`backend/`. `bench.graders` re-exports it so the frozen benchmark keeps the same import path.
"""

from dataclasses import dataclass
from typing import Any

from app.answers import contains, normalise, parse_number, words

TOLERANCE = 0.005  # relative, for numeric golds
__all__ = ["Grade", "TOLERANCE", "grade", "normalise", "parse_number"]


@dataclass(frozen=True)
class Grade:
    """The verdict on one answer and a private explanation for logs/tests."""

    correct: bool
    reason: str


def grade(item: dict[str, Any], final: str | None) -> Grade:
    """Grade only the answer's FINAL line using the benchmark's existing rubric."""
    if final is None or not final.strip():
        return Grade(False, "no FINAL line")
    grader = item["grader"]
    if grader == "numeric":
        return _numeric(final, float(item["gold"]), item["query"])
    if grader == "exact_norm":
        return _exact_norm(final, [item["gold"], *item.get("aliases", [])])
    if grader == "key_facts":
        return _key_facts(final, item["key_facts"])
    if grader == "constraint":
        return _constraint(final, item["constraints"])
    raise ValueError(f"unknown grader {grader!r}")


def _numeric(final: str, gold: float, question: str) -> Grade:
    value = parse_number(final, question)
    if value is None:
        return Grade(False, "no number in FINAL")
    ok = abs(value - gold) <= TOLERANCE * abs(gold) if gold else value == 0
    return Grade(ok, f"read {value:g}, gold {gold:g}")


def _without_articles(text: str) -> str:
    return " ".join(words(text))


def _exact_norm(final: str, accepted: list[str]) -> Grade:
    answer = _without_articles(final)
    for phrase in accepted:
        if contains(answer, _without_articles(phrase)):
            return Grade(True, f"found {phrase!r}")
    return Grade(False, f"none of {accepted!r}")


def _key_facts(final: str, facts: list[str | list[str]]) -> Grade:
    answer = normalise(final)
    for fact in facts:
        wordings = [fact] if isinstance(fact, str) else fact
        if not any(contains(answer, normalise(wording)) for wording in wordings):
            return Grade(False, f"missing {wordings[0]!r}")
    return Grade(True, f"all {len(facts)} key fact(s)")


def _constraint(final: str, rules: dict[str, Any]) -> Grade:
    answer = normalise(final)
    word_count = len(final.split())
    if "max_words" in rules and word_count > rules["max_words"]:
        return Grade(False, f"{word_count} words, more than {rules['max_words']}")
    for phrase in rules.get("must_include", []):
        if not contains(answer, normalise(phrase), whole_word=False):
            return Grade(False, f"missing {phrase!r}")
    any_of = rules.get("must_include_any", [])
    if any_of and not any(
        contains(answer, normalise(phrase), whole_word=False) for phrase in any_of
    ):
        return Grade(False, f"none of {any_of!r}")
    for phrase in rules.get("must_not_include", []):
        if contains(answer, normalise(phrase), whole_word=False):
            return Grade(False, f"contains {phrase!r}")
    return Grade(True, "meets every rule")
