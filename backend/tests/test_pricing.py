"""Cost calculation: list prices from prices.yaml, reasoning billed as output, estimates flagged."""

import pytest

from app.providers.pricing import UnknownPriceError, cost_usd, inr_per_1k, price_for
from tests.conftest import GEMINI, MESSAGES, OPENROUTER, ok


def test_cost_matches_a_hand_calculation(settings):
    price = price_for(settings.prices, "groq/openai/gpt-oss-120b")  # $0.33 in, $0.71 out per 1M
    # 1,200 x 0.33 + 300 x 0.71 = 396 + 213 = 609 millionths of a dollar
    assert cost_usd(price, tokens_in=1200, tokens_out=300) == pytest.approx(0.000609)


def test_tier_l_cost(settings):
    price = price_for(settings.prices, "openrouter/openai/gpt-6.2-sol")  # $2 in, $10 out per 1M
    assert cost_usd(price, tokens_in=1800, tokens_out=500) == pytest.approx(0.0086)


def test_unknown_model_raises_instead_of_costing_zero(settings):
    with pytest.raises(UnknownPriceError):
        price_for(settings.prices, "groq/not-a-model")


def test_rupees_per_thousand_questions(settings):
    assert settings.prices.usd_inr.rate == 92.50
    assert inr_per_1k(0.0005, settings.prices.usd_inr.rate) == pytest.approx(46.25)


async def test_reasoning_tokens_are_billed_as_output(client, fake):
    # completion_tokens already includes the 250 reasoning tokens (OpenAI convention)
    fake.add(OPENROUTER, ok(prompt_tokens=100, completion_tokens=300, reasoning_tokens=250))
    result = await client.complete("M", MESSAGES)
    assert result.tokens_out == 300
    assert result.reasoning_tokens == 250
    assert result.cost_usd == pytest.approx((100 * 0.33 + 300 * 0.71) / 1e6)


async def test_hidden_thinking_in_total_tokens_is_billed(client, fake):
    # A provider that counts thinking in total_tokens but not in completion_tokens
    fake.add(GEMINI, ok(prompt_tokens=100, completion_tokens=50, total_tokens=500))
    result = await client.complete("verifier", MESSAGES)
    assert result.tokens_out == 400  # 50 visible + 350 hidden thinking
    assert result.reasoning_tokens == 350
    assert result.cost_usd == pytest.approx((100 * 0.75 + 400 * 3.75) / 1e6)


async def test_missing_usage_is_estimated_and_flagged(client, fake):
    text = "x" * 400  # 400 characters, about 100 tokens
    fake.add(OPENROUTER, ok(text=text, prompt_tokens=None))
    result = await client.complete("S", MESSAGES)
    assert result.usage_estimated
    assert result.tokens_out == 100
    assert result.tokens_in > 0
    assert result.cost_usd > 0


async def test_provider_reported_cost_is_kept_for_checks(client, fake):
    fake.add(OPENROUTER, ok(cost=0.00123))
    result = await client.complete("L", MESSAGES)
    assert result.provider_cost_usd == pytest.approx(0.00123)


async def test_empty_answer_at_the_token_cap_is_flagged(client, fake):
    fake.add(OPENROUTER, ok(text="", completion_tokens=2000, finish_reason="length"))
    result = await client.complete("S", MESSAGES)
    assert result.empty_due_to_length
    assert result.cost_usd > 0  # the reasoning was still paid for
