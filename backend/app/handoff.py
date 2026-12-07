"""Small, deterministic privacy and refusal rules for requests outside support scope.

These regexes are deliberately narrow and visible: they are a first-line heuristic, not a
complete PII detector or a substitute for a staffed human-support integration.
"""

import re
from dataclasses import dataclass

from app.analyzer import rules
from app.schemas import RouteRequest
from app.settings import RulesPolicy

EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}(?![\w.-])")
PHONE = re.compile(
    r"(?<!\w)(?:\+\d{1,3}[ .-]?)?(?:\d{10,13}|\d{5}[ .-]\d{5}|"
    r"\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}|\d{4}[ .-]\d{3}[ .-]\d{3})(?!\w)"
)
ACCOUNT_TAKEOVER = re.compile(
    r"\b(account (?:takeover|hacked|compromised)|my account (?:was )?(?:hacked|compromised)|"
    r"someone (?:stole|took over) my account|"
    r"can't access my account after (?:it was )?hacked)\b",
    re.IGNORECASE,
)

HANDOFF_MESSAGE = (
    "I can’t handle this request in the support assistant. Please contact a qualified person "
    "through your organisation’s support channel. No model was called."
)
# A spoken question has to be transcribed before it can be checked (added 2026-12-08).
HANDOFF_MESSAGE_SPOKEN = (
    "I can’t handle this request in the support assistant. Please contact a qualified person "
    "through your organisation’s support channel. Only the recording was turned into text; no "
    "model answered."
)


@dataclass(frozen=True)
class MaskedText:
    text: str
    count: int


def mask(text: str | None) -> MaskedText:
    """Replace email addresses and phone-like numbers before text reaches providers or storage."""
    if not text:
        return MaskedText(text or "", 0)
    text, emails = EMAIL.subn("[email]", text)
    text, phones = PHONE.subn("[phone]", text)
    return MaskedText(text, emails + phones)


def prepare(request: RouteRequest, policy: RulesPolicy) -> tuple[RouteRequest, int, str | None]:
    """Return a privacy-filtered request and a deterministic handoff reason, if triggered."""
    query = mask(request.query)
    system = mask(request.system)
    cleaned = request.model_copy(
        update={"query": query.text, "system": system.text if request.system is not None else None}
    )
    features = rules.extract(query.text, has_image=request.image_b64 is not None, limits=policy)
    if ACCOUNT_TAKEOVER.search(request.query):
        return cleaned, query.count + system.count, "Account access or takeover needs a person."
    if features.analysis.risk == "high":
        return (
            cleaned,
            query.count + system.count,
            "This high-risk topic is outside Acme Cloud support.",
        )
    return cleaned, query.count + system.count, None
