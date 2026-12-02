"""Graders for the benchmark (blueprint 9): is an answer's FINAL line right for its item?

Every grader reads only the FINAL line (blueprint 6.8). An answer without one is wrong, whichever
tier wrote it, so a model that ignores the contract pays for it in every run alike.

- numeric: after the last "=" (or "≈", "→") if there is one, the first number that is neither a
  percentage nor repeated from the question, so "3 hours is 10,800 seconds" reads 10,800; if
  every number is repeated, the first. (Until 3 Dec it took the first number, which misgraded 6
  big-model answers that restate the question; no other logged grade changed.) Parses ₹, $,
  Indian and Western commas, and "lakh", "crore" and "million". Correct within 0.5% of the gold.
- exact_norm: after normalising (below) and dropping articles, the gold or one of its aliases
  appears in the FINAL line as a whole phrase.
- key_facts: every fact appears as a whole phrase. A fact is a string or a list of accepted
  wordings ("1 year" / "12 months", or "no" / "not" / "cannot" for a yes/no question).
- constraint: rules on the FINAL line itself: max_words, must_include (all), must_include_any (at
  least one), must_not_include (none). Words match at their start, so "assist" counts in
  "assistance".

Normalising, applied to both sides: lower case; apostrophes dropped ("can't" -> "cant"); number
words to digits ("two days" -> "2 days"); thousands commas dropped ("₹2,000" -> "2000"); a space
between a number and a unit ("5GB" -> "5 gb"); other punctuation becomes spaces, except "%" and a
decimal point.
"""

import re
from dataclasses import dataclass
from typing import Any

TOLERANCE = 0.005  # relative, for numeric golds
ARTICLES = {"a", "an", "the"}
NUMBER_WORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12",
    "thirteen": "13", "fourteen": "14", "fifteen": "15", "sixteen": "16", "seventeen": "17",
    "eighteen": "18", "nineteen": "19", "twenty": "20", "thirty": "30", "forty": "40",
    "fifty": "50", "sixty": "60", "seventy": "70", "eighty": "80", "ninety": "90",
}  # fmt: skip
SCALES = {"lakh": 1e5, "lakhs": 1e5, "crore": 1e7, "crores": 1e7, "million": 1e6}

_RESULT_MARK = re.compile(r"=|≈|→")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_AFTER_NUMBER = re.compile(r"\s*(%|percent\b|lakhs?\b|crores?\b|million\b)?", re.IGNORECASE)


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


def parse_number(text: str, question: str = "") -> float | None:
    """The answer's number: after the last result mark, the first that is neither a percentage
    nor repeated from the question; if every number is repeated, the first one."""
    marks = list(_RESULT_MARK.finditer(text))
    if marks:
        text = text[marks[-1].end() :]
    found = _numbers(text)
    asked = set(_numbers(question))
    fresh = [value for value in found if value not in asked]
    if fresh:
        return fresh[0]
    return found[0] if found else None


def _numbers(text: str) -> list[float]:
    """Every number in the text that isn't a percentage, with lakh, crore or million applied."""
    values = []
    for match in _NUMBER.finditer(text):
        suffix = _AFTER_NUMBER.match(text, match.end()).group(1)
        if suffix and suffix.lower() in {"%", "percent"}:
            continue
        value = float(match.group().replace(",", ""))
        values.append(value * SCALES.get(suffix.lower(), 1.0) if suffix else value)
    return values


def normalise(text: str) -> str:
    """Lower case, digits for number words, no thousands commas or stray punctuation."""
    text = text.lower().replace("’", "'").replace("'", "")
    text = re.sub(r"(?<=\d),(?=\d)", "", text)  # 10,00,000 -> 1000000
    text = re.sub(r"(?<=\d)(?=[a-z])", " ", text)  # 5gb -> 5 gb
    text = re.sub(r"(?<=\d)\s+%", "%", text)  # 70 % -> 70%
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", text)  # keep only decimal points
    text = re.sub(r"[^a-z0-9%.]+", " ", text)
    words = [NUMBER_WORDS.get(word, word) for word in text.split()]
    return " ".join(words)


def contains(haystack: str, phrase: str, *, whole_word: bool = True) -> bool:
    """Whether the normalised phrase appears in the normalised text, starting at a word."""
    end = r"(?![a-z0-9])" if whole_word else ""
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}{end}", haystack) is not None


def _numeric(final: str, gold: float, question: str) -> Grade:
    value = parse_number(final, question)
    if value is None:
        return Grade(False, "no number in FINAL")
    ok = abs(value - gold) <= TOLERANCE * abs(gold) if gold else value == 0
    return Grade(ok, f"read {value:g}, gold {gold:g}")


def _without_articles(text: str) -> str:
    return " ".join(word for word in normalise(text).split() if word not in ARTICLES)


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
