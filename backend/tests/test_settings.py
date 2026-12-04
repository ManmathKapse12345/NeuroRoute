"""Config consistency: real YAML loads, every model has a dated price, bad config fails."""

import shutil

import pytest
import yaml

from app.settings import CONFIG_DIR, load_settings
from tests.conftest import make_env


def test_real_config_loads(settings):
    roles = settings.tiers.roles
    assert set(roles) == {"analyzer", "S", "M", "L", "verifier"}
    assert roles["S"].key == "openrouter/openai/gpt-oss-20b"  # Groq-hosted, via OpenRouter
    assert roles["M"].key == "openrouter/openai/gpt-oss-120b"
    assert roles["S"].fallback is not None and roles["S"].fallback.key == "groq/openai/gpt-oss-20b"
    assert roles["L"].key == "openrouter/openai/gpt-6.2-sol"
    assert roles["verifier"].key == "gemini/gemini-3.8-flash"
    assert roles["L"].fallback is not None and roles["L"].fallback.live_only


def test_verifier_falls_back_to_the_same_model(settings):
    """The double-check survives a Gemini outage, in the benchmark too (approved 3 Dec, M3)."""
    fallback = settings.tiers.roles["verifier"].fallback
    assert fallback is not None and not fallback.live_only
    assert fallback.key == "openrouter/google/gemini-3.8-flash"
    price = settings.prices.models[fallback.key]
    assert fallback.extra_body["provider"]["max_price"] == {
        "prompt": price.input,
        "completion": price.output,
    }


def test_every_model_a_role_can_call_has_a_sourced_price(settings):
    for cfg in settings.tiers.roles.values():
        for spec in (cfg, cfg.fallback):
            if spec is None:
                continue
            price = settings.prices.models[spec.key]
            assert price.source.startswith("https://")
            assert price.checked.year == 2026


def test_tier_l_is_at_least_five_times_m(settings):
    """Blueprint section 3: L's blended price (3 parts input to 1 output) is at least 5x M's."""

    def blended(key: str) -> float:
        price = settings.prices.models[key]
        return (3 * price.input + price.output) / 4

    roles = settings.tiers.roles
    ratio = blended(roles["L"].key) / blended(roles["M"].key)
    assert ratio >= 5


def test_policy_values_are_typed(settings):
    assert settings.policy.budget.max_cost_usd == 0.02
    assert settings.policy.knn.k == 7
    assert settings.policy.start_tier["balanced"] == 0.75
    assert settings.policy.risk_floor["high"] == "M"


def _config_copy(tmp_path):
    target = tmp_path / "config"
    shutil.copytree(CONFIG_DIR, target)
    return target


def test_a_model_without_a_price_is_rejected(tmp_path):
    config = _config_copy(tmp_path)
    prices = yaml.safe_load((config / "prices.yaml").read_text(encoding="utf-8"))
    del prices["models"]["openrouter/openai/gpt-6.2-sol"]
    (config / "prices.yaml").write_text(yaml.safe_dump(prices), encoding="utf-8")
    with pytest.raises(ValueError, match="no price for 'openrouter/openai/gpt-6.2-sol'"):
        load_settings(env=make_env(tmp_path), config_dir=config)


def test_an_unknown_provider_is_rejected(tmp_path):
    config = _config_copy(tmp_path)
    tiers = yaml.safe_load((config / "tiers.yaml").read_text(encoding="utf-8"))
    tiers["roles"]["S"]["provider"] = "nowhere"
    (config / "tiers.yaml").write_text(yaml.safe_dump(tiers), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown provider 'nowhere'"):
        load_settings(env=make_env(tmp_path), config_dir=config)


def test_a_typo_in_config_is_rejected(tmp_path):
    config = _config_copy(tmp_path)
    policy = yaml.safe_load((config / "policy.yaml").read_text(encoding="utf-8"))
    policy["budget"]["max_cost_usdd"] = 1
    (config / "policy.yaml").write_text(yaml.safe_dump(policy), encoding="utf-8")
    with pytest.raises(ValueError):
        load_settings(env=make_env(tmp_path), config_dir=config)


def test_blank_secrets_count_as_unset(tmp_path):
    env = make_env(tmp_path, groq_api_key="", tavily_api_key="  ")
    assert env.api_key("GROQ_API_KEY") is None
    assert env.api_key("TAVILY_API_KEY") is None
    assert env.api_key("GEMINI_API_KEY") == "test-gemini"


def test_allowed_origins_is_a_comma_separated_list(tmp_path):
    env = make_env(tmp_path, allowed_origins="https://a.vercel.app, http://localhost:5173")
    assert env.origins == ["https://a.vercel.app", "http://localhost:5173"]
