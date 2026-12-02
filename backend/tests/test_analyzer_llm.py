"""Analyzer model (blueprint 6.2): JSON mode, one repair, the rules fallback, OR-merged cues."""

import json

from app.analyzer.llm import analyze, merge, parse
from app.analyzer.rules import extract
from tests.conftest import OPENROUTER, error, ok

REFUND = "Can I get a refund 20 days after upgrading to Pro?"


def labels(**overrides):
    values = {
        "intent": "private_docs",
        "domain": "billing",
        "risk": "low",
        "modality": "text",
        "needs_retrieval": True,
        "needs_calculation": False,
        "needs_fresh_info": False,
        "reasoning_depth": 2,
    }
    return json.dumps({**values, **overrides})


def features_for(query, settings, *, has_image=False):
    return extract(query, has_image=has_image, limits=settings.policy.rules)


async def test_a_valid_answer_is_used(client, fake, settings):
    fake.add(OPENROUTER, ok(text=labels()))
    outcome = await analyze(client, REFUND, features_for(REFUND, settings))
    assert outcome.analysis.source == "llm"
    assert outcome.analysis.intent == "private_docs"
    assert outcome.error is None
    assert len(outcome.calls) == 1
    body = fake.bodies(OPENROUTER)[0]
    assert body["model"] == "openai/gpt-oss-20b"
    assert body["response_format"] == {"type": "json_object"}
    assert body["messages"][1] == {"role": "user", "content": REFUND}


async def test_rule_cues_are_or_merged_into_the_model_labels(client, fake, settings):
    query = "Can I claim input tax credit on the GST in my Pro invoice?"
    fake.add(OPENROUTER, ok(text=labels(needs_retrieval=False, risk="medium")))
    outcome = await analyze(client, query, features_for(query, settings))
    assert outcome.analysis.needs_retrieval  # the rules saw "Pro" and "invoice"
    assert outcome.analysis.needs_calculation  # the rules saw "invoice"
    assert outcome.analysis.risk == "high"  # the higher of medium (model) and high (rules)


async def test_one_repair_then_a_valid_answer(client, fake, settings):
    fake.add(OPENROUTER, ok(text="Sure! Here it is."), ok(text=labels(intent="Private_Docs")))
    outcome = await analyze(client, REFUND, features_for(REFUND, settings))
    assert outcome.analysis.source == "llm"
    assert len(outcome.calls) == 2
    repair = fake.bodies(OPENROUTER)[1]["messages"]
    assert repair[2] == {"role": "assistant", "content": "Sure! Here it is."}
    assert "not a JSON object" in repair[3]["content"]


async def test_invalid_twice_falls_back_to_the_rules(client, fake, settings):
    fake.add(OPENROUTER, ok(text=labels(intent="billing")), ok(text=labels(reasoning_depth=9)))
    outcome = await analyze(client, REFUND, features_for(REFUND, settings))
    assert outcome.analysis.source == "rules_fallback"
    assert outcome.analysis.needs_retrieval  # the rules' own guess
    assert len(outcome.calls) == 2
    assert "invalid twice" in outcome.error
    assert "intent" in fake.bodies(OPENROUTER)[1]["messages"][3]["content"]


async def test_a_failed_call_falls_back_to_the_rules(client, fake, settings):
    fake.add(OPENROUTER, error(503), error(503))  # one retry, and the analyzer has no fallback
    outcome = await analyze(client, REFUND, features_for(REFUND, settings))
    assert outcome.analysis.source == "rules_fallback"
    assert outcome.calls == []
    assert "failed" in outcome.error


async def test_a_rejected_request_falls_back_to_the_rules(client, fake, settings):
    fake.add(OPENROUTER, error(400))
    outcome = await analyze(client, REFUND, features_for(REFUND, settings))
    assert outcome.analysis.source == "rules_fallback"


def test_parse_accepts_a_fenced_block_and_a_number_as_text():
    analysis, problem = parse("```json\n" + labels(reasoning_depth="3") + "\n```")
    assert problem == ""
    assert analysis.reasoning_depth == 3


def test_parse_names_the_bad_keys():
    analysis, problem = parse(labels(risk="extreme", reasoning_depth=0))
    assert analysis is None
    assert "reasoning_depth" in problem and "risk" in problem


def test_modality_always_comes_from_the_rules(settings):
    model, _ = parse(labels(modality="image"))
    assert merge(model, features_for(REFUND, settings)).modality == "text"
    with_image = features_for("What does this error mean?", settings, has_image=True)
    assert merge(parse(labels())[0], with_image).modality == "image"
