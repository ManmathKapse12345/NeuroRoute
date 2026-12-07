"""Image questions (added 2026-12-07, app/images.py), against mocked providers only.

What must hold: a picture is checked before any model call; only the large model and the verifier
see it; the budget counts it at the assumed allowance, not by its base64 length; it is never
cached and never saved in the trace; and both API doors accept it in their own format.
"""

import base64
import json
import sqlite3

import pytest

from app import images
from app.pipeline import route
from app.schemas import RouteRequest
from tests.conftest import GEMINI, OPENROUTER, ok
from tests.test_escalation import CORRECT
from tests.test_pipeline import labels

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PNG_B64 = base64.b64encode(PNG).decode()
QUESTION = "What is the total on this invoice, with GST?"


def test_accepts_png_jpeg_and_webp_by_their_bytes():
    assert images.to_data_url(PNG_B64, 1000).startswith("data:image/png;base64,")
    jpeg = base64.b64encode(b"\xff\xd8\xff\xe0" + b"\x00" * 20).decode()
    assert images.to_data_url(jpeg, 1000).startswith("data:image/jpeg;")
    webp = base64.b64encode(b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 20).decode()
    assert images.to_data_url(webp, 1000).startswith("data:image/webp;")
    # A data URL is read by its bytes too, not by the type it claims.
    assert images.to_data_url(f"data:image/gif;base64,{PNG_B64}", 1000).startswith("data:image/png")


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (base64.b64encode(b"GIF89a" + b"\x00" * 20).decode(), "Only PNG, JPEG and WebP"),
        ("not base64!", "isn't valid base64"),
        (base64.b64encode(PNG + b"\x00" * 2000).decode(), "larger than"),
        ("data:image/png,rawtext", "as base64"),
    ],
)
def test_refuses_other_formats_bad_base64_and_big_images(value, message):
    with pytest.raises(images.ImageError, match=message):
        images.to_data_url(value, 1000)


def test_budget_counts_a_picture_at_the_allowance_not_its_base64_length():
    data_url = images.to_data_url(base64.b64encode(PNG * 500).decode(), 10**6)
    with_image = [{"role": "user", "content": images.user_content("Hi", data_url)}]
    text_only = [{"role": "user", "content": "Hi"}]
    tokens = images.prompt_tokens(with_image, None, chars_per_token=4, image_tokens=1500)
    plain = images.prompt_tokens(text_only, None, chars_per_token=4, image_tokens=1500)
    assert 1500 <= tokens - plain < 1520  # the marker adds a few characters, the base64 none


def _has_image(body) -> bool:
    return "image_url" in json.dumps(body)


async def test_image_question_starts_on_the_large_model_and_the_check_sees_the_picture(
    services, fake
):
    fake.add(
        OPENROUTER,
        ok(text=labels(needs_retrieval=False, intent="math")),  # the analyzer: text only
        ok(text="The total is ₹5,898.82.\nFINAL: 5898.82"),
    )
    fake.add(GEMINI, CORRECT)
    image = images.to_data_url(PNG_B64, 10**6)
    trace = await route(RouteRequest(query=QUESTION, image_b64=image), services)

    assert trace.analysis.modality == "image"
    assert trace.rounds[0].plan.tier == "L"
    assert "only the large model can read pictures" in trace.rounds[0].plan.reason
    analyzer, answer = fake.bodies(OPENROUTER)
    assert not _has_image(analyzer)
    assert answer["model"] == services.settings.tiers.roles["L"].model
    assert answer["messages"][-1]["content"][1]["image_url"]["url"] == image
    (check,) = fake.bodies(GEMINI)
    assert check["messages"][-1]["content"][1]["image_url"]["url"] == image
    assert trace.confidence is not None
    assert trace.receipt is not None
    assert "only the large model can read pictures" in trace.receipt.reasons[0]
    assert not any("high-risk" in line for line in trace.receipt.reasons)

    # The picture is in no saved trace and no cache row.
    stored = await services.store.get(trace.id)
    assert stored is not None and "base64," not in stored.model_dump_json()
    db = sqlite3.connect(services.settings.env.sqlite_path)
    rows = db.execute("SELECT request_json FROM llm_cache").fetchall()
    db.close()
    assert rows  # the text-only analyzer call was cached as usual
    assert not any("image_url" in r[0] for r in rows)


async def test_break_it_cannot_send_a_picture_to_the_small_model(services, fake):
    fake.add(OPENROUTER, ok(text=labels()), ok(text="Total ₹100.\nFINAL: 100"))
    fake.add(GEMINI, CORRECT)
    image = images.to_data_url(PNG_B64, 10**6)
    request = RouteRequest(query=QUESTION, image_b64=image, chaos="break-small")
    trace = await route(request, services)
    assert {r.plan.tier for r in trace.rounds} == {"L"}
    assert not trace.sabotaged


def test_route_endpoint_checks_the_picture(make_api, fake):
    with make_api() as api:
        _route_endpoint(api, fake)


def _route_endpoint(api, fake):
    bad = api.post("/v1/route", json={"query": QUESTION, "image_b64": "R0lGODlh"})
    assert bad.status_code == 400 and "Only PNG" in bad.json()["detail"]
    small = api.post(
        "/v1/route", json={"query": QUESTION, "image_b64": PNG_B64, "mode": "fixed_S_rag"}
    )
    assert small.status_code == 400 and "large model" in small.json()["detail"]
    assert fake.requests == []

    fake.add(OPENROUTER, ok(text=labels()), ok(text="₹100.\nFINAL: 100"))
    fake.add(GEMINI, CORRECT)
    good = api.post("/v1/route", json={"query": QUESTION, "image_b64": PNG_B64})
    assert good.status_code == 200 and good.json()["tier"] == "L"


def test_openai_door_takes_one_data_url_picture(make_api, fake):
    with make_api() as api:
        _openai_door(api, fake)


def _openai_door(api, fake):

    def ask(parts):
        content = [{"type": "text", "text": QUESTION}, *parts]
        body = {"model": "neuroroute-balanced", "messages": [{"role": "user", "content": content}]}
        return api.post("/v1/chat/completions", json=body)

    picture = {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{PNG_B64}"}}
    two = ask([picture, picture])
    assert two.status_code == 400 and "one image" in two.json()["error"]["message"]
    link = ask([{"type": "image_url", "image_url": {"url": "https://example.com/a.png"}}])
    assert link.status_code == 400 and "web links" in link.json()["error"]["message"]
    assert fake.requests == []

    fake.add(OPENROUTER, ok(text=labels()), ok(text="₹100.\nFINAL: 100"))
    fake.add(GEMINI, CORRECT)
    reply = ask([picture])
    assert reply.status_code == 200
    assert reply.headers["X-NeuroRoute-Tier"] == "L"
    assert reply.json()["choices"][0]["message"]["content"] == "₹100."
