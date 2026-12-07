"""Image questions (strategy row 20, a Should; added 2026-12-07): one picture beside the text.

Why it is shaped this way:
- Only the large model and the verifier read images (OpenRouter's model listings, checked 7 Dec:
  gpt-6.2-sol and gemini-3.8-flash take image input; gpt-oss-20b and -120b take text only). So an
  image question starts on the large model (planner/compiler.py), and the double-check, which a
  large-model answer always gets, sees the same picture from another model family.
- The picture travels as a data URL inside the message, never as a web link: the server never
  fetches an address someone else chose.
- It is checked before any model call: PNG, JPEG or WebP by its first bytes (not by what the client
  says it is), and no bigger than policy.yaml images.max_bytes.
- Calls with an image are never cached (providers/client.py) and the trace never holds the picture,
  so it is not written to disk. Its text is masked as usual; what is inside the picture is not.
- Its size in tokens can't be counted from the base64 text, so budgets use images.tokens_estimate
  (assumed) for each picture; the provider's usage figures still price the real call.
"""

import base64
import binascii
import json
from typing import Any

from app.providers.pricing import estimate_tokens

# The first bytes of each accepted format.
_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
)
_IMAGE_PART = "image_url"


class ImageError(ValueError):
    """An image the API refuses; the message is shown to the client as it is."""


def media_type(data: bytes) -> str | None:
    for signature, kind in _SIGNATURES:
        if data.startswith(signature):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def to_data_url(image_b64: str, max_bytes: int) -> str:
    """Check an image sent as base64 (a data: URL is accepted too) and return it as a data URL."""
    text = image_b64.strip()
    if text.startswith("data:"):
        header, _, text = text.partition(",")
        if ";base64" not in header:
            raise ImageError("Send the image as base64.")
    # base64 is 4 characters for every 3 bytes: refuse an oversized image before decoding it.
    if len(text) > (max_bytes * 4) // 3 + 4:
        raise ImageError(f"The image is larger than {max_bytes // 1_000_000} MB.")
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as e:
        raise ImageError("The image isn't valid base64.") from e
    if len(data) > max_bytes:
        raise ImageError(f"The image is larger than {max_bytes // 1_000_000} MB.")
    kind = media_type(data)
    if kind is None:
        raise ImageError("Only PNG, JPEG and WebP images are supported.")
    return f"data:{kind};base64,{base64.b64encode(data).decode('ascii')}"


def user_content(text: str, image: str | None) -> str | list[dict[str, Any]]:
    """A user message's content: the text alone, or the text and the picture (OpenAI's format)."""
    if image is None:
        return text
    return [{"type": "text", "text": text}, {"type": _IMAGE_PART, "image_url": {"url": image}}]


def count(messages: list[dict[str, Any]]) -> int:
    """How many pictures these messages carry."""
    return sum(
        1
        for m in messages
        if isinstance(m.get("content"), list)
        for part in m["content"]
        if isinstance(part, dict) and part.get("type") == _IMAGE_PART
    )


def without_images(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The messages with each picture replaced by a short marker, for counting text tokens."""
    out: list[dict[str, Any]] = []
    for m in messages:
        content = m.get("content")
        if isinstance(content, list):
            content = [
                {"type": _IMAGE_PART} if p.get("type") == _IMAGE_PART else p for p in content
            ]
        out.append({**m, "content": content})
    return out


def prompt_tokens(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    *,
    chars_per_token: float,
    image_tokens: int,
) -> int:
    """Estimated prompt tokens: the text by its length, each picture at the assumed allowance."""
    text = json.dumps([without_images(messages), tools or []], ensure_ascii=False)
    return estimate_tokens(text, chars_per_token) + count(messages) * image_tokens
