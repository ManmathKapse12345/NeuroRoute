"""How often the follow-up rewrite gets it right (added 2026-12-08).

Usage, from the repo root with backend/.venv active:
    python bench/followup_check.py estimate   # projected cost and spend so far (no model calls)
    python bench/followup_check.py run        # live, spends credit (about $0.01): both prompts
    python bench/followup_check.py summary    # bench/results/followup_check.json from the log
    Add --set long or --set variation for the other sets, and --prompts to run some versions only.

Why: the first rewrite prompt came back unchanged on every real follow-up in the local traces
("what is his son's name?" stayed exactly that), so the answer never knew whose son. The prompt
was rewritten the same day. This measures both versions on bench/followups.jsonl: 16
conversations written and committed before the new prompt (commit 8f6cea4), none of them a demo
question and none in the prompt's examples.

- 12 follow-ups: right when the rewritten question names what the last message pointed back to
  (every `must_contain` group has at least one of its words).
- 4 standalone questions after an unrelated exchange: right when the question is kept and nothing
  from the earlier topic is dragged in (no `must_not_contain` word).

The check is a word match, so it can be fooled (a rewrite could name the right thing and still
change the meaning); every rewrite is in the log to read. Nothing is tuned on the result: the
prompt was fixed before the run, and the numbers are reported as they come out (MEASURED).

Outputs: bench/raw/followup_check.jsonl (each conversation, prompt version and rewrite, with its
cost) and bench/results/followup_check.json (the counts).
"""

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
BACKEND = REPO / "backend"
sys.path[:0] = [p for p in (str(REPO), str(BACKEND)) if p not in sys.path]  # for app and bench

from app import conversation
from app.analyzer.prompts import REWRITE_SYSTEM
from app.providers.cache import ResponseCache
from app.providers.client import ProviderClient
from app.providers.pricing import cost_usd, price_for
from app.schemas import Turn
from app.settings import get_settings
from bench.run import openrouter_usage

# Each test set and the stem of its log and result files. "short" is the first set (16 two-message
# conversations); "long" (4-12 messages) and "variation" (follow-ups that change one detail of an
# earlier question) were added later the same day, each committed before it was run (10f5e15).
SETS = {
    "short": ("followups.jsonl", "followup_check"),
    "long": ("followups_long.jsonl", "followup_check_long"),
    "variation": ("followups_variation.jsonl", "followup_check_variation"),
    # Written after the variation set showed the second prompt failing "what about ...?", and
    # committed before the third prompt was written: the third prompt's clean test.
    "heldout": ("followups_heldout.jsonl", "followup_check_heldout"),
}
ITEMS_PATH = REPO / "bench" / "followups.jsonl"
RAW_PATH = REPO / "bench" / "raw" / "followup_check.jsonl"
RESULTS_PATH = REPO / "bench" / "results" / "followup_check.json"


def paths(name: str) -> tuple[Path, Path, Path]:
    """A set's items, its log and its result."""
    items, stem = SETS[name]
    bench = REPO / "bench"
    return bench / items, bench / "raw" / f"{stem}.jsonl", bench / "results" / f"{stem}.json"


# The first version of the prompt, as committed in 50ca36c, kept here only to measure it against.
FIRST_PROMPT = """\
You turn the last message of a customer-support conversation into one standalone question.
Use the earlier messages only to fill in what the last message leaves out: the product, plan, \
numbers, names or topic it refers to. Keep the customer's wording, intent and every detail they \
gave; add nothing they did not say or clearly mean, and do not answer the question.
If the last message already stands on its own, return it unchanged.
Output only the standalone question, on one line, with no quotes or labels."""
# The second version (1e2b89c), kept to measure against: better on pronouns and long chats, worse
# on "what about ...?" follow-ups (bench/results/followup_check_variation.json).
SECOND_PROMPT = """\
You turn the last message of a conversation into one standalone question that someone who never \
saw the conversation could understand and answer.
Replace every word in the last message that points back to the earlier messages (he, she, his, \
her, it, its, they, them, their, this, that, these, those, there, "which one", "and ...?", \
"what about ...?") with the person, product, plan, place, number or topic it refers to. Carry \
over any detail from the earlier messages that the question needs, such as the plan or the \
numbers. Keep the customer's wording, intent and every detail they gave; add nothing else, and \
do not answer the question.
Return the last message unchanged only if nothing in it points back to the earlier messages.
Output only the standalone question, on one line, with no quotes or labels.

Example 1
CONVERSATION:
Customer: Who wrote Pride and Prejudice?
Assistant: Jane Austen wrote it; it was published in 1813.
LAST MESSAGE:
where was she born?
Standalone question: Where was Jane Austen born?

Example 2
CONVERSATION:
Customer: Does Acme Cloud have preview environments?
Assistant: Yes, every pull request gets its own preview environment.
LAST MESSAGE:
do they cost extra?
Standalone question: Do Acme Cloud preview environments cost extra?"""
PROMPTS = {"first": FIRST_PROMPT, "second": SECOND_PROMPT, "third": REWRITE_SYSTEM}
# For the estimate: generous token counts per call (the prompt, the conversation and the model's
# hidden reasoning), so the projection errs high.
EST_TOKENS_IN, EST_TOKENS_OUT = 900, 400


def load_items(name: str = "short") -> list[dict[str, Any]]:
    return [json.loads(x) for x in paths(name)[0].read_text("utf-8").splitlines() if x]


def load_rows(name: str) -> list[dict[str, Any]]:
    raw = paths(name)[1]
    if not raw.exists():
        return []
    return [json.loads(x) for x in raw.read_text("utf-8").splitlines() if x]


def messages_for(item: dict[str, Any], system: str) -> list[dict[str, str]]:
    """The rewrite request the API would send (app/conversation.py), with this system prompt."""
    turns = [Turn(**t) for t in item["history"]]
    built = conversation.prompt(item["last"], turns)
    return [{"role": "system", "content": system}, built[1]]


def judge(item: dict[str, Any], rewrite: str | None) -> bool:
    """Right or wrong by the item's word lists (module docstring)."""
    if rewrite is None:
        return False
    text = rewrite.casefold()
    found_all = all(any(w in text for w in group) for group in item["must_contain"])
    return found_all and not any(w in text for w in item["must_not_contain"])


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for version in [v for v in PROMPTS if any(r["prompt"] == v for r in rows)]:
        mine = [r for r in rows if r["prompt"] == version]
        block = {}
        for kind in ("follow_up", "standalone"):
            group = [r for r in mine if r["kind"] == kind]
            block[kind] = {"right": sum(r["right"] for r in group), "n": len(group)}
        block["cost_usd"] = round(sum(r["cost_usd"] for r in mine), 6)
        out[version] = block
    return out


async def run(name: str, versions: list[str]) -> int:
    """Run the set with these prompt versions; rows of other versions in its log are kept."""
    settings = get_settings()
    items = load_items(name)
    cache = ResponseCache(settings.env.sqlite_path, "readwrite")
    client = ProviderClient(settings, cache)
    rows = []
    try:
        for item in items:
            for version in versions:
                system = PROMPTS[version]
                result = await client.complete("analyzer", messages_for(item, system))
                rewrite = conversation.clean(result.text)
                rows.append(
                    {
                        "id": item["id"],
                        "kind": item["kind"],
                        "prompt": version,
                        "last": item["last"],
                        "rewrite": rewrite,
                        "right": judge(item, rewrite),
                        "model": result.model,
                        "cost_usd": result.cost_usd,
                        "cached": result.cached,
                    }
                )
                mark = "right" if rows[-1]["right"] else "WRONG"
                print(f"  {item['id']:12} {version:6} {mark:5}  {item['last']!r} -> {rewrite!r}")
    finally:
        await client.aclose()
        cache.close()
    kept = [r for r in load_rows(name) if r["prompt"] not in versions]
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept + rows)
    paths(name)[1].write_text(text, encoding="utf-8", newline="\n")
    return summary(name)


def summary(name: str = "short") -> int:
    items_path, raw_path, results_path = paths(name)
    rows = load_rows(name)
    result = {
        "added": "2026-12-08",
        "label": "MEASURED",
        "what": (
            f"The follow-up rewrite on bench/{items_path.name} ({len(load_items(name))} "
            "conversations, committed before they were run): follow-ups whose rewrite names what "
            "they pointed back to, and standalone questions kept without the earlier topic. A "
            f"word-match check; every rewrite is in bench/raw/{raw_path.name}."
        ),
        "model": sorted({r["model"] for r in rows}),
        "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "by_prompt": summarise(rows),
    }
    text = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    results_path.write_text(text, encoding="utf-8", newline="\n")
    for version, b in result["by_prompt"].items():
        f, s = b["follow_up"], b["standalone"]
        print(
            f"{version} prompt: follow-ups resolved {f['right']}/{f['n']}, standalone kept "
            f"{s['right']}/{s['n']} (${b['cost_usd']:.4f})"
        )
    print(f"Wrote {results_path.relative_to(REPO)} (MEASURED, added 2026-12-08)")
    return 0


async def estimate(name: str, versions: list[str]) -> int:
    settings = get_settings()
    spec = settings.tiers.roles["analyzer"]
    price = price_for(settings.prices, f"groq/{spec.model}")  # Groq's list price, via OpenRouter
    calls = len(load_items(name)) * len(versions)
    usd = calls * cost_usd(price, EST_TOKENS_IN, EST_TOKENS_OUT)
    spent = await openrouter_usage(settings)
    cap = settings.policy.benchmark.spend_cap_usd
    print(f"{calls} small-model calls, about ${usd:.4f} (estimated, high side)")
    print(f"Spent so far on OpenRouter: ${spent:.4f} (measured by OpenRouter); cap ${cap:.2f}")
    print("Within the cap." if spent + usd <= cap else "WOULD PASS THE CAP: do not run.")
    return 0 if spent + usd <= cap else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Follow-up rewrite check (added 8 Dec)")
    parser.add_argument("command", choices=["estimate", "run", "summary"])
    parser.add_argument("--set", default="short", choices=list(SETS), help="which test set")
    parser.add_argument(
        "--prompts", nargs="+", choices=list(PROMPTS), default=list(PROMPTS), help="which versions"
    )
    args = parser.parse_args()
    if args.command == "summary":
        return summary(args.set)
    if args.command == "estimate":
        return asyncio.run(estimate(args.set, args.prompts))
    return asyncio.run(run(args.set, args.prompts))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    sys.exit(main())
