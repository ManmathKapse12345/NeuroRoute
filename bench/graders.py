"""Graders for the benchmark (blueprint 9): is an answer's FINAL line right for its item?

Every grader reads only the FINAL line (blueprint 6.8). An answer without one is wrong, whichever
tier wrote it, so a model that ignores the contract pays for it in every run alike.

- numeric: after the last "=" (or "≈", "→") if there is one, the first number that is neither a
  percentage nor repeated from the question, so "3 hours is 10,800 seconds" reads 10,800; if
  every number is repeated, the first. (Until 3 Dec it took the first number, which misgraded 6
  big-model answers that restate the question; no other logged grade changed.) Parses ₹, $,
  Indian and Western commas, and "lakh", "crore" and "million". Correct within 0.5% of the gold.
- exact_norm: after normalising (app/answers.py) and dropping articles, the gold or one of its
  aliases appears in the FINAL line as a whole phrase.
- key_facts: every fact appears as a whole phrase. A fact is a string or a list of accepted
  wordings ("1 year" / "12 months", or "no" / "not" / "cannot" for a yes/no question).
- constraint: rules on the FINAL line itself: max_words, must_include (all), must_include_any (at
  least one), must_not_include (none). Words match at their start, so "assist" counts in
  "assistance".

Normalising and number reading live in backend/app/answers.py, shared with the confidence
signals so both read an answer the same way.
"""

from dataclasses import dataclass
from typing import Any

from app.answers import contains, normalise, parse_number, words

TOLERANCE = 0.005  # relative, for numeric golds
__all__ = ["Grade", "TOLERANCE", "grade", "normalise", "parse_number"]


@dataclass(frozen=True)
class Grade:
    """The verdict on one answer, with a short reason for the raw log."""

    correct: bool
    reason: str


def grade(item: dict[str, Any], final: str | None) -> Grade:
    """Grade one FINAL line against one benchmark item."""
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
        if not any(contains(answer, normalise(w)) for w in wordings):
            return Grade(False, f"missing {wordings[0]!r}")
    return Grade(True, f"all {len(facts)} key fact(s)")


def _constraint(final: str, rules: dict[str, Any]) -> Grade:
    answer = normalise(final)
    words = len(final.split())
    if "max_words" in rules and words > rules["max_words"]:
        return Grade(False, f"{words} words, more than {rules['max_words']}")
    for phrase in rules.get("must_include", []):
        if not contains(answer, normalise(phrase), whole_word=False):
            return Grade(False, f"missing {phrase!r}")
    any_of = rules.get("must_include_any", [])
    if any_of and not any(contains(answer, normalise(p), whole_word=False) for p in any_of):
        return Grade(False, f"none of {any_of!r}")
    for phrase in rules.get("must_not_include", []):
        if contains(answer, normalise(phrase), whole_word=False):
            return Grade(False, f"contains {phrase!r}")
    return Grade(True, "meets every rule")
