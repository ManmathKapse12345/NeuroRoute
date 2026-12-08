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
# A follow-up whose rewrite was handed off (added 2026-12-08): the small model read the
# conversation to understand the question, but no model answered it.
HANDOFF_MESSAGE_FOLLOWUP = (
    "I can’t handle this request in the support assistant. Please contact a qualified person "
    "through your organisation’s support channel. The conversation was only read to understand "
    "the question; no model answered."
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
    """Return a privacy-filtered request and a deterministic handoff reason, if triggered.

    A follow-up's earlier messages (added 2026-12-08) are masked too, before any model reads them.
    """
    query = mask(request.query)
    system = mask(request.system)
    history = [(turn, mask(turn.content)) for turn in request.history]
    cleaned = request.model_copy(
        update={
            "query": query.text,
            "system": system.text if request.system is not None else None,
            "history": [turn.model_copy(update={"content": m.text}) for turn, m in history],
        }
    )
    masked = query.count + system.count + sum(m.count for _, m in history)
    # As before 8 Dec: the account check reads the message as sent, the rules its masked text.
    if ACCOUNT_TAKEOVER.search(request.query):
        return cleaned, masked, "Account access or takeover needs a person."
    return cleaned, masked, screen(query.text, request.image_b64 is not None, policy)


def screen(question: str, has_image: bool, policy: RulesPolicy) -> str | None:
    """Why `question` goes to a person instead of a model, or None.

    Used on the message as sent and, for a follow-up (added 2026-12-08), on the standalone
    question it was read as, so a risky topic split over two messages is still handed off."""
    if ACCOUNT_TAKEOVER.search(question):
        return "Account access or takeover needs a person."
    features = rules.extract(question, has_image=has_image, limits=policy)
    if features.analysis.risk == "high":
        return "This high-risk topic is outside Acme Cloud support."
    return None
