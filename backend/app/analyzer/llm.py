"""The analyzer model (blueprint 6.2): a small model labels requests the rules aren't sure about.

How it works:
1. Ask the analyzer role (gpt-oss-20b on Groq, tiers.yaml) for JSON, using JSON mode. Strict
   schema mode is avoided on purpose: it is unreliable for gpt-oss on Groq (blueprint 16).
2. Validate the answer with the Analysis model. If it isn't valid, send one repair message that
   says what was wrong, and validate again.
3. If both answers are invalid, or the call fails, use the rules' guess, labelled
   "rules_fallback". A request never fails because the analyzer did.
4. OR-merge the rule cues into the model's labels: a flag either side raised stays raised, and
   risk takes the higher of the two (approved 3 Dec). Modality always comes from the rules,
   because only they know whether an image was attached.

Every model call is returned, so the trace shows its tokens, cost and latency.
"""

import json
from dataclasses import dataclass

import openai
from pydantic import ValidationError

from app.analyzer.prompts import ANALYZER_REPAIR, ANALYZER_SYSTEM
from app.analyzer.rules import RuleFeatures, fallback
from app.providers.client import LLMResult, ProviderClient, ProviderError
from app.schemas import Analysis

JSON_MODE = {"type": "json_object"}
_RISK_ORDER = ("low", "medium", "high")
_LOWERCASE_KEYS = ("intent", "risk", "modality")


@dataclass(frozen=True)
class AnalyzerOutcome:
    analysis: Analysis
    calls: list[LLMResult]  # every model call made, in order
    error: str | None = None  # why the rules' guess was used instead, if it was


async def analyze(
    client: ProviderClient, query: str, features: RuleFeatures, *, benchmark: bool = False
) -> AnalyzerOutcome:
    """Label `query` with the analyzer model; fall back to the rules' guess if that fails."""
    messages = [
        {"role": "system", "content": ANALYZER_SYSTEM},
        {"role": "user", "content": query},
    ]
    calls: list[LLMResult] = []
    problem = ""
    for _ in range(2):  # the first answer, then at most one repair
        try:
            result = await client.complete(
                "analyzer", messages, response_format=JSON_MODE, benchmark=benchmark
            )
        except (ProviderError, openai.APIError) as e:
            return AnalyzerOutcome(fallback(features), calls, f"analyzer call failed: {e}")
        calls.append(result)
        analysis, problem = parse(result.text)
        if analysis is not None:
            return AnalyzerOutcome(merge(analysis, features), calls)
        messages = [
            *messages,
            {"role": "assistant", "content": result.text},
            {"role": "user", "content": ANALYZER_REPAIR.format(problem=problem)},
        ]
    return AnalyzerOutcome(fallback(features), calls, f"analyzer answer invalid twice: {problem}")


def parse(text: str) -> tuple[Analysis | None, str]:
    """The model's JSON as an Analysis, or None and a short description of what was wrong."""
    text = text.strip()
    if text.startswith("```"):  # a fenced block, despite JSON mode
        text = text.strip("`").removeprefix("json").strip()
    try:
        data = json.loads(text)
    except ValueError:
        return None, "it was not a JSON object"
    if not isinstance(data, dict):
        return None, "it was not a JSON object"
    for key in _LOWERCASE_KEYS:
        if isinstance(data.get(key), str):
            data[key] = data[key].strip().lower()
    data.setdefault("domain", "general")
    data.setdefault("modality", "text")
    try:
        return Analysis.model_validate({**data, "source": "llm"}), ""
    except ValidationError as e:
        fields = sorted({".".join(str(p) for p in err["loc"]) for err in e.errors()})
        return None, f"these keys were missing or had values not allowed: {', '.join(fields)}"


def merge(model: Analysis, features: RuleFeatures) -> Analysis:
    """The model's labels with the rule cues OR-merged in (see the module docstring)."""
    rules = features.analysis
    return model.model_copy(
        update={
            "needs_retrieval": model.needs_retrieval or rules.needs_retrieval,
            "needs_calculation": model.needs_calculation or rules.needs_calculation,
            "needs_fresh_info": model.needs_fresh_info or rules.needs_fresh_info,
            "risk": max(model.risk, rules.risk, key=_RISK_ORDER.index),
            "modality": rules.modality,
        }
    )
