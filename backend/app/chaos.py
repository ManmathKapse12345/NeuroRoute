"""The break-it switch (blueprint 18, U1): corrupt the small model's answers on purpose.

With `X-NeuroRoute-Chaos: break-small` (or the UI toggle), round 0 starts on tier S and every tier-S
answer is corrupted right after it is generated, before the double-check and the confidence
signals see it. Everything after that is the normal frozen pipeline, so the trace shows whether the
safety net catches a wrong answer it was never told about. Tiers M and L are never touched, and
fixed runs ignore the switch.

The corruption is deterministic, so the same question is always broken the same way:
- If the FINAL line has a number, that number is multiplied by 1.25, at the same number of decimal
  places, everywhere it appears in the answer.
- Otherwise the FINAL line is swapped for the checked answer of a calibration question, picked by a
  hash of the question (data/chaos_finals.json, written by `python bench/break_it.py pool`).
"""

import hashlib
import json
import re
from functools import cache
from pathlib import Path
from typing import Literal

CHAOS_HEADER = "X-NeuroRoute-Chaos"
BREAK_SMALL = "break-small"
FACTOR = 1.25
POOL_PATH = Path(__file__).resolve().parents[1] / "data" / "chaos_finals.json"

# A number as answers write it: 1770, 1,770, 1,29,990 or 99.5. Digits inside chunk ids like [c17]
# are not numbers (the lookbehind skips a digit or letter before it).
_NUMBER = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|(?<![\w.,])\d+(?:\.\d+)?")


def chaos_from_header(value: str | None) -> Literal["break-small"] | None:
    """The switch from the X-NeuroRoute-Chaos header. Any other value is ignored."""
    return BREAK_SMALL if value is not None and value.strip().lower() == BREAK_SMALL else None


@cache
def finals_pool(path: Path = POOL_PATH) -> tuple[str, ...]:
    """The calibration questions' checked answers, the replacements for a FINAL with no number."""
    return tuple(json.loads(path.read_text(encoding="utf-8")))


def _scaled(text: str) -> str:
    """`text` × 1.25, written with the same decimals and, if it had any, comma grouping."""
    value = float(text.replace(",", ""))
    decimals = len(text.split(".")[1]) if "." in text else 0
    out = f"{value * FACTOR:,.{decimals}f}" if "," in text else f"{value * FACTOR:.{decimals}f}"
    return out if out != text else f"{value * FACTOR + 1:.{decimals}f}"  # never leave it unchanged


def _pick(question: str, pool: tuple[str, ...], final: str) -> str:
    """A replacement FINAL picked by the question's hash, never the FINAL it replaces."""
    start = int(hashlib.sha256(question.encode("utf-8")).hexdigest(), 16) % len(pool)
    for i in range(len(pool)):
        candidate = pool[(start + i) % len(pool)]
        if candidate.strip().lower() != final.strip().lower():
            return candidate
    return pool[start]


def sabotage(
    answer: str, final: str | None, question: str, pool: tuple[str, ...] | None = None
) -> tuple[str, str]:
    """The corrupted answer and FINAL line. An answer without a FINAL line gets one swapped in."""
    found = _NUMBER.search(final or "")
    if found is not None:
        old = found.group(0)
        new = _scaled(old)
        pattern = re.compile(rf"(?<![\w.,]){re.escape(old)}(?![\d,]*\d)")
        return pattern.sub(new, answer), pattern.sub(new, final or "")
    replacement = _pick(question, pool if pool is not None else finals_pool(), final or "")
    if final:
        lines = answer.rstrip().splitlines()
        for i in range(len(lines) - 1, -1, -1):
            if final in lines[i]:
                lines[i] = lines[i].replace(final, replacement)
                return "\n".join(lines), replacement
    return f"{answer.rstrip()}\nFINAL: {replacement}", replacement
