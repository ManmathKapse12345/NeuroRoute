"""Reading answers: their numbers, normalised words and overlap.

The benchmark's graders (bench/graders.py) and the confidence signals (app/confidence/signals.py)
must read an answer the same way. If the agreement signal parsed "₹1,770" differently from the
numeric grader, two answers the grader scores alike could count as disagreeing. So both import
these helpers, and they live in the backend because Render deploys only backend/.

Normalising, applied to both sides of every comparison: lower case; apostrophes dropped ("can't" ->
"cant"); number words to digits ("two days" -> "2 days"); thousands commas dropped ("₹2,000" ->
"2000"); a space between a number and a unit ("5GB" -> "5 gb"); other punctuation becomes spaces,
except "%" and a decimal point.
"""

import re
from collections import Counter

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


def parse_number(text: str, question: str = "") -> float | None:
    """The answer's number: after the last result mark ("=", "≈", "→"), the first that is neither
    a percentage nor repeated from the question; if every number is repeated, the first one.

    So "3 hours is 10,800 seconds" reads 10,800 when the question asked about 3 hours.
    """
    marks = list(_RESULT_MARK.finditer(text))
    if marks:
        text = text[marks[-1].end() :]
    found = numbers(text)
    asked = set(numbers(question))
    fresh = [value for value in found if value not in asked]
    if fresh:
        return fresh[0]
    return found[0] if found else None


def numbers(text: str) -> list[float]:
    """Every number in the text that isn't a percentage, with lakh, crore or million applied."""
    values = []
    for match in _NUMBER.finditer(text):
        suffix = _AFTER_NUMBER.match(text, match.end()).group(1)
        if suffix and suffix.lower() in {"%", "percent"}:
            continue
        value = float(match.group().replace(",", ""))
        values.append(value * SCALES.get(suffix.lower(), 1.0) if suffix else value)
    return values


def close(a: float, b: float, tolerance: float) -> bool:
    """Whether two numbers agree within a relative tolerance (0.005 is 0.5%), either way round."""
    return abs(a - b) <= tolerance * max(abs(a), abs(b))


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


def words(text: str) -> list[str]:
    """The normalised words of a text, without articles."""
    return [word for word in normalise(text).split() if word not in ARTICLES]


def token_f1(a: str, b: str) -> float:
    """Word overlap of two answers, as the F1 of their normalised words (the SQuAD measure).

    1.0 means the same words, 0.0 none in common. Used where two answers have no number to
    compare, such as "7 days" against "within seven days of the charge".
    """
    left, right = Counter(words(a)), Counter(words(b))
    shared = sum((left & right).values())
    if shared == 0:
        return 0.0
    precision = shared / sum(left.values())
    recall = shared / sum(right.values())
    return 2 * precision * recall / (precision + recall)
