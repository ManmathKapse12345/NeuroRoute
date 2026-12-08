"""Settings: secrets and switches from the environment; models, prices and policy from YAML.

Why one module: every other module gets its configuration from a Settings object, so there is one
place that reads files and environment variables, and tests build Settings directly with fake keys.
Checks run at load time: a model without a price or an unknown provider stops the app at start-up,
instead of producing a wrong receipt later.
"""

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.schemas import Budget, Preference, Role, Tier

BACKEND_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = BACKEND_DIR / "config"

CacheMode = Literal["off", "read", "readwrite"]
# What a budget projection is keyed on: the answering tier (M at high effort apart) or the verifier.
ProjectionKey = Literal["S", "M", "M_high", "L", "verifier"]


class Env(BaseSettings):
    """Values that differ per machine or deployment, read from the environment and backend/.env."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    groq_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    tavily_api_key: SecretStr | None = None  # only if web search (a Should) is built
    allowed_origins: str = "http://localhost:5173"  # comma-separated list for CORS
    daily_spend_cap_usd: float = 1.0
    cache_mode: CacheMode = "readwrite"
    sqlite_path: Path = BACKEND_DIR / "data" / "neuroroute.sqlite"
    demo_force_recorded: bool = False
    log_level: str = "INFO"
    render_git_commit: str | None = None  # set by Render on deploy; shown by /health

    @field_validator(
        "groq_api_key",
        "gemini_api_key",
        "openrouter_api_key",
        "tavily_api_key",
        mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        """`KEY=` with nothing after it in .env means "not set", not an empty secret."""
        return None if isinstance(value, str) and not value.strip() else value

    def api_key(self, key_env: str) -> str | None:
        """A provider's key, looked up by the environment variable name given in tiers.yaml."""
        secret = getattr(self, key_env.lower(), None)
        return secret.get_secret_value() if secret is not None else None

    @property
    def origins(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]


class _Config(BaseModel):
    """Base for config read from YAML: read-only, and unknown keys are errors (catches typos)."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ProviderConfig(_Config):
    base_url: str
    key_env: str
    token_limit_param: Literal["max_tokens", "max_completion_tokens"] = "max_tokens"
    docs: str


class ModelSpec(_Config):
    """One model on one provider, with the parameters it is called with."""

    provider: str
    model: str
    params: dict[str, Any] = Field(default_factory=dict)  # standard chat-completion parameters
    extra_body: dict[str, Any] = Field(default_factory=dict)  # provider-specific request fields
    live_only: bool = False  # a fallback the benchmark must never use

    @property
    def key(self) -> str:
        """The "provider/model" key used in prices.yaml and recorded in traces."""
        return f"{self.provider}/{self.model}"


class RoleConfig(ModelSpec):
    timeout_s: float = Field(gt=0)
    fallback: ModelSpec | None = None


class TiersConfig(_Config):
    providers: dict[str, ProviderConfig]
    roles: dict[Role, RoleConfig]
    rate_limits: dict[str, dict[str, Any]] = Field(default_factory=dict)


class ModelPrice(_Config):
    input: float = Field(ge=0)  # USD per 1M input tokens
    output: float = Field(ge=0)  # USD per 1M output tokens, reasoning included
    source: str
    checked: date
    note: str = ""


class ToolPrice(_Config):
    usd_per_request: float = Field(ge=0)
    source: str
    checked: date
    note: str = ""


class AudioPrice(_Config):
    """Speech-to-text, billed by the length of the recording (added 2026-12-08)."""

    usd_per_hour: float = Field(ge=0)
    min_billed_s: float = Field(ge=0)  # a shorter recording is billed as this long
    source: str
    checked: date
    note: str = ""


class UsdInr(_Config):
    rate: float = Field(gt=0)
    method: str
    source: str
    checked: date


class PricesConfig(_Config):
    usd_inr: UsdInr
    tools: dict[str, ToolPrice] = Field(default_factory=dict)  # added 2026-12-08: web search
    audio: dict[str, AudioPrice] = Field(default_factory=dict)  # added 2026-12-08: speech
    models: dict[str, ModelPrice]


class KnnPolicy(_Config):
    k: int = Field(ge=1)
    temperature: float = Field(gt=0)
    min_sim: float


class RetrievalPolicy(_Config):
    top_k: int = Field(ge=1)
    gate_sim: float
    weak_gate_sim: float
    max_context_tokens: int = Field(ge=1)


class EffortPolicy(_Config):
    m_high_from_depth: int = Field(ge=1, le=5)


class RetryPolicy(_Config):
    base_wait_s: float = Field(ge=0)
    jitter_s: float = Field(ge=0)
    max_wait_s: float = Field(ge=0)


class UsageEstimatePolicy(_Config):
    chars_per_token: float = Field(gt=0)


class CalculatorPolicy(_Config):
    max_chars: int = Field(ge=1)
    max_exponent: float = Field(ge=0)
    max_abs_result: float = Field(gt=0)
    max_calls: int = Field(ge=1)  # tool calls per generate node


class ChunkingPolicy(_Config):
    window_tokens: int = Field(ge=50)
    overlap_tokens: int = Field(ge=0)


class ApiPolicy(_Config):
    rate_limit: str  # slowapi syntax, e.g. "10/minute"


class ImagesPolicy(_Config):
    max_bytes: int = Field(ge=1)  # the largest picture accepted (blueprint 13: 2 MB)
    tokens_estimate: int = Field(ge=0)  # assumed prompt tokens per picture, for budgets only


class AudioPolicy(_Config):
    """Spoken questions (added 2026-12-08, app/audio.py)."""

    enabled: bool
    model: str  # a Groq speech-to-text model id
    language: str  # ISO-639-1; Groq says naming it improves accuracy and speed
    max_bytes: int = Field(ge=1)  # the largest recording accepted
    max_seconds: int = Field(ge=1)  # the Playground stops recording here
    timeout_s: float = Field(gt=0)


class StreamingPolicy(_Config):
    """The streaming endpoints (added 2026-12-08, app/api/stream.py)."""

    keepalive_s: float = Field(gt=0)  # a comment line after this long without an event


class ActivityPolicy(_Config):
    window: int = Field(ge=1)  # traces the Activity totals cover, newest first
    feed: int = Field(ge=1)  # rows in the Activity feed


class SavingsPolicy(_Config):
    max_questions: int = Field(ge=1)  # past questions per savings estimate
    max_per_day: int = Field(ge=1)  # the largest "questions a day" the form accepts


class NodeTimeouts(_Config):
    retrieve: float = Field(gt=0)
    generate: float = Field(gt=0)
    analyze: float = Field(gt=0)
    finalize: float = Field(gt=0)
    verify: float = Field(gt=0)
    sample: float = Field(gt=0)
    web_search: float = Field(gt=0)
    rewrite: float = Field(gt=0)  # added 2026-12-08: a follow-up's rewrite (app/conversation.py)


class ConversationPolicy(_Config):
    """Follow-up questions (added 2026-12-08, app/conversation.py)."""

    enabled: bool
    max_turns: int = Field(ge=1)  # the newest earlier messages read
    max_chars: int = Field(ge=1)  # and at most this many characters of them


class WebSearchPolicy(_Config):
    """Web search (added 2026-12-08, app/tools/web_search.py)."""

    enabled: bool
    search_depth: Literal["basic", "advanced"]
    max_results: int = Field(ge=1, le=20)
    max_chars_per_result: int = Field(ge=50)
    timeout_s: float = Field(gt=0)


class NumberCheckPolicy(_Config):
    """The number check (added 2026-12-07, app/confidence/number_check.py)."""

    enabled: bool


class SignalsPolicy(_Config):
    """Thresholds the confidence signals use (blueprint 6.10)."""

    agree_tolerance: float = Field(gt=0)  # relative: numbers this close agree
    agree_min_f1: float = Field(gt=0, le=1)  # word overlap at which two texts agree
    min_term_chars: int = Field(ge=1)  # FINAL-line words at least this long are key terms
    max_final_chars: int = Field(ge=1)  # a longer FINAL line is not a short answer
    weak_support: float = Field(ge=0, le=1)  # below this, a "why" line says the handbook didn't
    refusal_patterns: list[str]  # regular expressions; a FINAL line matching one is a refusal


class CalibrationPolicy(_Config):
    """How bench/calibrate.py fits and scores the confidence model (blueprint 6.10)."""

    C: float = Field(gt=0)  # inverse regularisation strength, scikit-learn's name for it
    folds: int = Field(ge=2)
    seed: int
    ece_bins: int = Field(ge=2)
    min_accepted_rows: int = Field(ge=1)  # τ needs at least this many accepted rows
    never_accept: float = Field(gt=1)  # τ when no threshold qualifies
    bootstrap: int = Field(ge=100)  # resamples for the AUROC interval
    min_auroc: float = Field(gt=0.5, le=1)  # below this, the learned gate is not used
    walk_budget: Budget  # caps for one calibration walk: roomy, so the walk reaches the top


class ProjectionPolicy(_Config):
    """Priors for budget projections, used where data/confidence.json has no measured median."""

    tokens_out: dict[ProjectionKey, int]  # per call, hidden reasoning included
    latency_ms: dict[ProjectionKey, float]  # per call
    verifier_tokens_in: int = Field(ge=1)  # a check's prompt, before its answer exists


class RulesPolicy(_Config):
    chitchat_max_words: int = Field(ge=1)
    short_max_words: int = Field(ge=1)
    fresh_from_year: int  # a year from this one on is a fresh-information cue


class BenchmarkPolicy(_Config):
    spend_cap_usd: float = Field(gt=0)  # total paid spend, all calls on our OpenRouter key
    concurrency: int = Field(ge=1)  # items in flight at once
    routed_concurrency: int = Field(ge=1)  # NeuroRoute run questions in flight at once
    usage_refresh_items: int = Field(ge=1)  # re-read OpenRouter's usage after this many items
    prior_calls_per_item: dict[Literal["rag", "plain"], float]
    prior_tokens_in: dict[Literal["rag", "plain"], int]  # per model call
    prior_tokens_out: dict[Tier, int]  # per model call, hidden reasoning included


class AnalysisPolicy(_Config):
    """How bench/analyze.py turns the raw logs into results.json (blueprint 9 and 17)."""

    bootstrap: int = Field(ge=1000)  # paired resamples of the test questions for every interval
    seed: int  # for the bootstrap and the shuffled control
    tau_shifts: list[float]  # the τ curve: every τ shifted by each of these
    usd_inr_basis: str  # how the rupee figures are labelled, from prices.yaml's rate
    days_per_month: int = Field(ge=28, le=31)  # for the projection


class PolicyConfig(_Config):
    budget: Budget
    knn: KnnPolicy
    start_tier: dict[Preference, float]
    retrieval: RetrievalPolicy
    effort: EffortPolicy
    risk_floor: dict[Literal["high"], Tier]
    delta: dict[Preference, float]
    provider_retry: RetryPolicy
    usage_estimate: UsageEstimatePolicy
    calculator: CalculatorPolicy
    chunking: ChunkingPolicy
    api: ApiPolicy
    images: ImagesPolicy
    web_search: WebSearchPolicy
    audio: AudioPolicy
    streaming: StreamingPolicy
    activity: ActivityPolicy
    savings: SavingsPolicy
    conversation: ConversationPolicy
    node_timeout_s: NodeTimeouts
    rules: RulesPolicy
    benchmark: BenchmarkPolicy
    signals: SignalsPolicy
    number_check: NumberCheckPolicy
    calibration: CalibrationPolicy
    projection: ProjectionPolicy
    analysis: AnalysisPolicy


class Settings(_Config):
    env: Env
    tiers: TiersConfig
    prices: PricesConfig
    policy: PolicyConfig

    @model_validator(mode="after")
    def _check_consistency(self) -> Settings:
        """Every role exists, uses a known provider, and every model it may call has a price."""
        problems = [f"missing role {r!r}" for r in get_args(Role) if r not in self.tiers.roles]
        for role, cfg in self.tiers.roles.items():
            for spec in (cfg, cfg.fallback):
                if spec is None:
                    continue
                if spec.provider not in self.tiers.providers:
                    problems.append(f"{role}: unknown provider {spec.provider!r} in tiers.yaml")
                if spec.key not in self.prices.models:
                    problems.append(f"{role}: no price for {spec.key!r} in prices.yaml")
        if problems:
            raise ValueError("; ".join(problems))
        return self


def _read_yaml(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_settings(env: Env | None = None, config_dir: Path = CONFIG_DIR) -> Settings:
    """Build Settings from an Env (default: the real environment) and the three YAML files."""
    return Settings(
        env=env if env is not None else Env(),
        tiers=TiersConfig.model_validate(_read_yaml(config_dir / "tiers.yaml")),
        prices=PricesConfig.model_validate(_read_yaml(config_dir / "prices.yaml")),
        policy=PolicyConfig.model_validate(_read_yaml(config_dir / "policy.yaml")),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """The app's settings, loaded once per process. Config is read-only after loading."""
    return load_settings()
