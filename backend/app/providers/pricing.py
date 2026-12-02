"""Pricing: token counts to dollars and rupees, the same way for every provider (blueprint 6.1).

Why a separate module: receipts, traces, the budget guard and the benchmark all need the same
arithmetic, so it lives in one small place that tests check against hand calculations.
"""

import math

from app.settings import ModelPrice, PricesConfig


class UnknownPriceError(KeyError):
    """A model has no entry in prices.yaml. We never guess: a silent $0 would corrupt receipts."""


def price_for(prices: PricesConfig, key: str) -> ModelPrice:
    """The price entry for a "provider/model" key."""
    try:
        return prices.models[key]
    except KeyError:
        raise UnknownPriceError(f"no price for {key!r} in config/prices.yaml") from None


def cost_usd(price: ModelPrice, tokens_in: int, tokens_out: int) -> float:
    """USD for one call. Prices are per 1M tokens; reasoning tokens are part of tokens_out."""
    return (tokens_in * price.input + tokens_out * price.output) / 1_000_000


def estimate_tokens(text: str, chars_per_token: float) -> int:
    """A rough token count, for when a provider omits usage (about 4 characters per token)."""
    return math.ceil(len(text) / chars_per_token) if text else 0


def inr_per_1k(cost_usd_per_question: float, usd_inr: float) -> float:
    """Rupees per 1,000 questions like this one: cost x 1,000 x the USD to INR rate."""
    return cost_usd_per_question * 1000 * usd_inr
