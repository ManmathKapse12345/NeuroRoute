"""Provider smoke test: one live call per role, printed as a table (blueprint section 15).

Run from backend/:
    python -m app.providers.smoke            # analyzer (JSON mode), S, M, L, verifier (JSON
                                             # schema, parsed as a verdict): 1 call each
    python -m app.providers.smoke --tools    # also one calculator round trip on S, M and L

It spends real credit (well under $0.01 in total) and bypasses the response cache, so every row is
a live call. A row that fails shows the error instead of numbers, and the exit code is then 1.

The --tools check uses a stand-in `calculate` tool with a fixed result for a fixed question, to
prove that each tier can call a tool and use the result before the real calculator lands in M2
(blueprint section 16 lists open tool-calling bugs on Groq).
"""

import argparse
import asyncio
import json
import sys
from typing import Any

from app.executor.nodes.verify import VERDICT_FORMAT, build_verify_messages, parse_verdict
from app.providers.cache import ResponseCache
from app.providers.client import LLMResult, ProviderClient, ProviderError
from app.schemas import Role
from app.settings import load_settings

ANSWER_MESSAGES = [
    {
        "role": "system",
        "content": "You are a support assistant. Be brief. End with exactly one line: "
        "FINAL: <short answer>",
    },
    {"role": "user", "content": "In one sentence, what is a refund window?"},
]

# The verify node's own request (blueprint 6.9), so the smoke test proves its JSON schema works.
VERIFIER_MESSAGES = build_verify_messages(
    "What is 12 x 7?", None, None, ["calculate(12 * 7) = 84"], "12 x 7 is 84.\nFINAL: 84"
)

CALCULATE_TOOL = {
    "type": "function",
    "function": {
        "name": "calculate",
        "description": "Evaluate an arithmetic expression and return the number.",
        "parameters": {
            "type": "object",
            "properties": {
                "expression": {"type": "string", "description": "for example (4999 - 1999) * 0.5"}
            },
            "required": ["expression"],
        },
    },
}
TOOL_MESSAGES = [
    {
        "role": "system",
        "content": "You are a support assistant. Use the calculate tool for arithmetic.",
    },
    {"role": "user", "content": "What is 1999 multiplied by 12? Answer with the number."},
]
TOOL_RESULT = "23988"  # 1999 x 12; fixed because the question is fixed

ANALYZER_MESSAGES = [
    {
        "role": "system",
        "content": "Classify the request for a routing system. Output only JSON with keys: "
        "intent, needs_retrieval.",
    },
    {"role": "user", "content": "How long do I have to ask for a refund on an annual plan?"},
]
JSON_MODE = {"type": "json_object"}

# Each role's smoke call: its messages, and the JSON output it asks for: JSON mode for the
# analyzer, the verdict's JSON schema for the verifier (the verify node's exact request).
ROLE_CALLS: dict[Role, tuple[list[dict[str, Any]], dict[str, Any] | None]] = {
    "analyzer": (ANALYZER_MESSAGES, JSON_MODE),
    "S": (ANSWER_MESSAGES, None),
    "M": (ANSWER_MESSAGES, None),
    "L": (ANSWER_MESSAGES, None),
    "verifier": (VERIFIER_MESSAGES, VERDICT_FORMAT),
}


def _is_json_object(text: str) -> bool:
    try:
        return isinstance(json.loads(text), dict)
    except ValueError:
        return False


def _row(result: LLMResult) -> list[str]:
    notes = []
    if result.upstream:
        notes.append(f"served by {result.upstream}")
    if result.fallback_from:
        notes.append(f"fallback for {result.fallback_from}")
    if result.usage_estimated:
        notes.append("usage estimated")
    if result.empty_due_to_length:
        notes.append("EMPTY: reasoning used the whole max_tokens")
    if result.provider_cost_usd is not None:
        notes.append(f"provider says ${result.provider_cost_usd:.6f}")
    return [
        result.role,
        result.key,
        str(result.tokens_in),
        f"{result.tokens_out} ({result.reasoning_tokens})",
        f"{result.cost_usd:.6f}",
        f"{result.latency_ms:,.0f}",
        "; ".join(notes) or f"finish={result.finish_reason}",
    ]


def _print_table(headers: list[str], rows: list[list[str]]) -> None:
    widths = [
        max(len(str(cell)) for cell in column) for column in zip(headers, *rows, strict=False)
    ]
    for line in [headers, ["-" * w for w in widths], *rows]:
        print("  ".join(str(cell).ljust(width) for cell, width in zip(line, widths, strict=False)))


async def _answers(client: ProviderClient) -> tuple[list[list[str]], float, bool]:
    rows, total, failed = [], 0.0, False
    for role, (messages, response_format) in ROLE_CALLS.items():
        try:
            result = await client.complete(role, messages, response_format=response_format)
        except ProviderError as e:
            rows.append([role, "-", "-", "-", "-", "-", f"FAILED: {e}"])
            failed = True
            continue
        row = _row(result)
        if role == "verifier":
            verdict = parse_verdict(result.text)
            row[-1] += f"; verdict {verdict.verdict}" if verdict else "; NOT A VERDICT"
            failed = failed or verdict is None
        elif response_format is not None:
            json_ok = _is_json_object(result.text)
            row[-1] += "; JSON ok" if json_ok else "; NOT JSON"
            failed = failed or not json_ok
        rows.append(row)
        total += result.cost_usd
        failed = failed or result.empty_due_to_length
    return rows, total, failed


async def _tool_round_trip(client: ProviderClient, role: Role) -> tuple[list[str], float, bool]:
    """Ask for a tool call, send back the fixed result, check that the answer uses it."""
    try:
        first = await client.complete(role, TOOL_MESSAGES, tools=[CALCULATE_TOOL])
        call = next((t for t in first.tool_calls if t.name == "calculate"), None)
        if call is None:
            reply = first.text[:60].replace("\n", " ")
            return (
                [role, first.key, "no tool call", "-", f"{first.cost_usd:.6f}", reply],
                (first.cost_usd),
                False,
            )
        expression = json.loads(call.arguments or "{}").get("expression", "?")
        follow_up = [
            *TOOL_MESSAGES,
            first.message,
            {"role": "tool", "tool_call_id": call.id, "content": TOOL_RESULT},
        ]
        second = await client.complete(role, follow_up, tools=[CALCULATE_TOOL])
    except (ProviderError, json.JSONDecodeError) as e:
        return [role, "-", "FAILED", "-", "-", str(e)[:120]], 0.0, False
    used = TOOL_RESULT in second.text.replace(",", "")
    cost = first.cost_usd + second.cost_usd
    answer = second.text.strip().replace("\n", " ")[:60]
    return (
        [
            role,
            first.key,
            f"calculate({expression})",
            "yes" if used else "NO",
            f"{cost:.6f}",
            answer,
        ],
        cost,
        used,
    )


async def main(with_tools: bool) -> int:
    settings = load_settings()
    cache = ResponseCache(settings.env.sqlite_path, "off")  # live calls only
    client = ProviderClient(settings, cache)
    try:
        rows, total, failed = await _answers(client)
        print("\nOne call per role (tokens out includes reasoning, shown in brackets)\n")
        _print_table(
            ["role", "model", "in", "out (reasoning)", "cost USD", "latency ms", "notes"], rows
        )
        if with_tools:
            tool_rows = []
            for role in ("S", "M", "L"):
                row, cost, ok = await _tool_round_trip(client, role)
                tool_rows.append(row)
                total += cost
                failed = failed or not ok
            print("\nCalculator round trip: tool call, fixed result sent back, answer checked\n")
            _print_table(
                ["role", "model", "tool call", "answer uses result", "cost USD", "answer"],
                tool_rows,
            )
        print(f"\nTotal spent: ${total:.6f} (estimated from list prices in config/prices.yaml)")
    finally:
        await client.aclose()
        cache.close()
    return 1 if failed else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tools", action="store_true", help="also test a calculator round trip")
    sys.exit(asyncio.run(main(parser.parse_args().tools)))
