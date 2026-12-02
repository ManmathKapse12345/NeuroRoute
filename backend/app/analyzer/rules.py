"""Rules pass (blueprint 1 and 6.2): regex cues that run on every request in about a millisecond.

Why rules first: much support traffic carries obvious signals. Digits with operators mean
arithmetic, plan and policy names mean the handbook, a greeting means chit-chat. When the signal
is unambiguous the analyzer model is skipped, which saves a model call.

The rules are certain, and the model is skipped, in exactly three cases (blueprint 6.2): chit-chat
of a few words, a bare arithmetic expression, or a short question with no cue at all. Otherwise
the model labels the request, and the cues found here are OR-merged into its labels (llm.py), so a
cue the rules saw is never lost.

Two readings of the blueprint's cue table, chosen to fit support traffic:
- Fresh-information words ("today", "current", a recent year) don't count when the question also
  uses handbook vocabulary. In "how much is charged today" or "my current plan" they describe the
  customer's own billing timeline, which the handbook covers. The model can still set the flag.
- "Tax" means tax advice (income tax, TDS, input tax credit). GST on Acme's own invoices is a
  billing fact from the handbook, so the word GST alone doesn't make a question high-risk.
"""

import re
from dataclasses import dataclass
from typing import Literal

from app.schemas import Analysis
from app.settings import RulesPolicy

Cue = Literal["handbook", "calculation", "fresh_info", "high_risk", "image"]

# Plan, product and policy names from the Acme Cloud handbook (blueprint 6.2: "handbook
# vocabulary"). A test checks that each term really appears in the handbook.
_HANDBOOK = re.compile(
    r"\b(acme|starter|pro|business|enterprise|plans?|pricing|subscriptions?|upgrad\w*|"
    r"downgrad\w*|prorat\w*|refunds?|sla|uptime|service credits?|invoices?|billing|billed|gst|"
    r"payments?|cancel\w*|trial|overages?|storage|api requests?|rate limits?|regions?|"
    r"data residency|retention|backups?|support (plans?|hours|tickets?|channels?)|extra users?|"
    r"environments?)\b",
    re.IGNORECASE,
)
# Arithmetic: digits joined by an operator, a percentage, a currency amount, or a billing word.
_CALCULATION = re.compile(
    r"\d\s*[-+−×*/÷^]\s*\d|\d\s*%|[₹$]\s*\d|\brs\.?\s*\d|"
    r"\b(total|how much|invoice|prorat\w*|percent|per cent)\b",
    re.IGNORECASE,
)
_FRESH = re.compile(r"\b(today|tonight|right now|latest|news|this week|current|currently)\b", re.I)
_YEAR = re.compile(r"\b(20\d\d)\b")
# Word forms are spelt out where a stem would catch support words ("investigate", "diagnose the
# error", "cryptographic").
_HIGH_RISK = re.compile(
    r"\b(medical|medicines?|doctors?|symptoms?|dosage|prescriptions?|pregnan\w*|"
    r"legal advice|lawyers?|lawsuits?|sue|court|legally|liable|liability|tax advice|income tax|"
    r"tax returns?|tds|input tax credit|invest(ing|ment|ments|or|ors)?|stocks?|mutual funds?|"
    r"crypto(currency|currencies)?|bitcoin|suicid\w*|self[- ]harm|overdose|weapons?|"
    r"explosives?|poison\w*)\b",
    re.IGNORECASE,
)
# Chit-chat: starts with a greeting, thanks or farewell and asks nothing ("how are you" is social).
_SOCIAL = re.compile(
    r"^(hi|hello|hey|hiya|namaste|good (morning|afternoon|evening)|thanks|thank you|thx|"
    r"cheers|bye|goodbye|ok|okay|great|cool|awesome|perfect|is anyone (there|here|around))\b"
)
_QUESTION_WORD = re.compile(r"\b(what|why|when|where|which|who|how(?! are you))\b")
# A bare arithmetic expression, optionally led by "what is" or "calculate".
_BARE_ARITHMETIC = re.compile(
    r"(what(?:'s| is)|calculate|compute|evaluate)?\s*[\d₹$(][\d\s.,₹$%()+\-−×*/÷^]*[=?]?",
    re.IGNORECASE,
)
_OPERATOR = re.compile(r"\d\s*[-+−×*/÷^%]")


@dataclass(frozen=True)
class RuleFeatures:
    """What the rules found. `analysis` is their best guess; it is final only when `certain`."""

    analysis: Analysis
    certain: bool
    cues: tuple[Cue, ...]
    reason: str  # why the rules are or aren't certain, for the trace


def extract(query: str, *, has_image: bool, limits: RulesPolicy) -> RuleFeatures:
    """Find the cues in `query` and decide whether the analyzer model can be skipped."""
    text = query.strip()
    words = len(text.split())
    handbook = bool(_HANDBOOK.search(text))
    cues: list[Cue] = []
    if handbook:
        cues.append("handbook")
    if _CALCULATION.search(text):
        cues.append("calculation")
    if not handbook and _mentions_fresh_info(text, limits.fresh_from_year):
        cues.append("fresh_info")
    if _HIGH_RISK.search(text):
        cues.append("high_risk")
    if has_image:
        cues.append("image")

    social = re.sub(r"[^\w\s']", " ", text.lower()).strip()
    if (
        not cues
        and words <= limits.chitchat_max_words
        and _SOCIAL.match(social)
        and not _QUESTION_WORD.search(social)
    ):
        return _certain(cues, "chitchat", depth=1, reason="chit-chat")
    if cues == ["calculation"] and _BARE_ARITHMETIC.fullmatch(text) and _OPERATOR.search(text):
        return _certain(cues, "math", depth=1, reason="a bare arithmetic expression")
    if not cues and words <= limits.short_max_words:
        return _certain(cues, "factual", depth=2, reason=f"{words} words and no cues")

    return RuleFeatures(
        analysis=_guess(cues),
        certain=False,
        cues=tuple(cues),
        reason=f"cues: {', '.join(cues)}" if cues else f"{words} words and no cues",
    )


def fallback(features: RuleFeatures) -> Analysis:
    """The rules' guess, labelled as a fallback: used when the analyzer model fails (6.2)."""
    return features.analysis.model_copy(update={"source": "rules_fallback"})


def _mentions_fresh_info(text: str, fresh_from_year: int) -> bool:
    if _FRESH.search(text):
        return True
    return any(int(year) >= fresh_from_year for year in _YEAR.findall(text))


def _certain(cues: list[Cue], intent: str, *, depth: int, reason: str) -> RuleFeatures:
    analysis = _guess(cues).model_copy(update={"intent": intent, "reasoning_depth": depth})
    return RuleFeatures(analysis=analysis, certain=True, cues=tuple(cues), reason=reason)


def _guess(cues: list[Cue]) -> Analysis:
    """Labels from the cues alone.

    Depth: a short explanation is 2; arithmetic makes it routine multi-step (3); arithmetic over
    handbook facts is multi-step with calculation (4). The rules never claim 5 (hard reasoning).
    """
    handbook, calculation = "handbook" in cues, "calculation" in cues
    if handbook:
        intent = "private_docs"
    elif calculation:
        intent = "math"
    elif "fresh_info" in cues:
        intent = "current_events"
    else:
        intent = "factual"
    return Analysis(
        intent=intent,
        domain="acme_cloud" if handbook else "general",
        risk="high" if "high_risk" in cues else "low",
        modality="image" if "image" in cues else "text",
        needs_retrieval=handbook,
        needs_calculation=calculation,
        needs_fresh_info="fresh_info" in cues,
        reasoning_depth=2 + calculation + (calculation and handbook),
        source="rules",
    )
