"""Image questions, measured (added 2026-12-08).

Usage, from the repo root with backend/.venv active:
    python bench/image_check.py make               # draw the invoices, write the items (no calls)
    python bench/image_check.py run --limit 1      # live, spends credit: a one-picture pilot
    python bench/image_check.py run                # live: every picture not yet logged
    python bench/image_check.py summary            # bench/results/image_check.json from the log

Image questions were "built, not yet measured": the benchmark has no pictures. This draws 16
made-up Acme Cloud invoices with Pillow (seeded, so they are the same on every machine), each with
a question whose answer is printed on the invoice: the total due, the GST, the taxable amount or
the number of extra users. The arithmetic is done here, once, so every gold answer is exact. Each
question goes through NeuroRoute (balanced) with its picture, the large model answers and the
second model checks, and the FINAL line is graded with the benchmark's numeric grader.

What it does not show: real photos or scans (these are clean renders), handwriting, other
documents, or questions that need the handbook as well as the picture. Pictures are never cached
(app/images.py), so every run is paid and the log, not a replay, is the record.

Spending: before the run, OpenRouter's usage figure is read; the run stops before a question that
could take this check past --budget (default $0.10) or total spend past the $6 cap.

Outputs (added=2026-12-08): bench/images/invoice-*.png, bench/image_items.jsonl,
bench/raw/image_check.jsonl (each answer, grade, cost and trace) and bench/results/image_check.json
(accuracy with a Wilson 95% interval and cost, MEASURED).
"""

import argparse
import asyncio
import base64
import json
import random
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parent.parent
BACKEND = REPO / "backend"
sys.path[:0] = [p for p in (str(REPO), str(BACKEND)) if p not in sys.path]  # for app and bench

from PIL import Image, ImageDraw

from app import pipeline
from app.providers.pricing import inr_per_1k
from app.schemas import RouteRequest
from app.settings import get_settings
from bench.break_it import wilson
from bench.graders import grade
from bench.run import build_services, openrouter_usage, with_judges
from scripts.make_demo_invoice import font, rupees

IMAGE_DIR = REPO / "bench" / "images"
ITEMS_PATH = REPO / "bench" / "image_items.jsonl"
RAW_PATH = REPO / "bench" / "raw" / "image_check.jsonl"
RESULTS_PATH = REPO / "bench" / "results" / "image_check.json"
SEED = 20261208
N_IMAGES = 16  # 8 at first; raised to 16 after the one-picture pilot showed the cost
PLANS = (("Starter", 1499), ("Pro", 4999), ("Business", 14999))
QUESTIONS = {
    "total": "What is the total due on this invoice, in rupees?",
    "gst": "How much GST is charged on this invoice, in rupees?",
    "taxable": "What is the taxable amount on this invoice, in rupees?",
    "users": "How many extra users are billed on this invoice?",
}


def draw(n: int, rng: random.Random) -> tuple[Path, dict[str, float]]:
    """One made-up invoice and its numbers."""
    plan, price = rng.choice(PLANS)
    users, user_price = rng.randint(1, 9), rng.choice((299, 399, 499))
    credit = rng.choice((0, 0, 250, 500, 750))
    taxable = price + users * user_price - credit
    gst = round(taxable * 0.18, 2)
    total = round(taxable + gst, 2)
    lines = [
        (f"{plan} plan, monthly (1 Nov to 30 Nov 2026)", rupees(price)),
        (f"Extra users: {users} × {rupees(user_price)}", rupees(users * user_price)),
    ]
    if credit:
        lines.append(("Service credit (October uptime)", f"−{rupees(credit)}"))
    lines += [("Taxable amount", rupees(taxable)), ("GST 18% (CGST 9% + SGST 9%)", rupees(gst))]

    image = Image.new("RGB", (900, 640), "white")
    pen = ImageDraw.Draw(image)
    pen.rectangle((0, 0, 900, 90), fill="#0f2a44")
    pen.text((40, 24), "Acme Cloud", font=font(34, bold=True), fill="white")
    pen.text((640, 34), "TAX INVOICE", font=font(22, bold=True), fill="#9cc7ee")
    issued = f"Invoice ACME-2026-11-{700 + n:04d} · issued 1 Dec 2026"
    pen.text((40, 115), issued, font=font(18), fill="#334")
    pen.text((40, 145), "Billed to: Example Labs Pvt Ltd, Bengaluru", font=font(18), fill="#334")
    y = 210
    for label, amount in lines:
        bold = label == "Taxable amount"
        pen.text((40, y), label, font=font(20, bold=bold), fill="#111")
        width = pen.textlength(amount, font=font(20, bold=bold))
        pen.text((860 - width, y), amount, font=font(20, bold=bold), fill="#111")
        y += 46
    pen.line((40, y, 860, y), fill="#0f2a44", width=3)
    big = font(28, bold=True)
    pen.text((40, y + 18), "Total due", font=big, fill="#0f2a44")
    width = pen.textlength(rupees(total), font=big)
    pen.text((860 - width, y + 18), rupees(total), font=big, fill="#0f2a44")
    pen.text((40, 590), "Illustrative invoice for a NeuroRoute check. Not a real company.",
             font=font(14), fill="#889")  # fmt: skip
    path = IMAGE_DIR / f"invoice-{n:02d}.png"
    image.save(path, optimize=True)
    return path, {"total": total, "gst": gst, "taxable": taxable, "users": users}


def make() -> int:
    """Draw the invoices and write one question per invoice, rotating the four kinds."""
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)
    kinds = list(QUESTIONS)
    rows = []
    for n in range(1, N_IMAGES + 1):
        path, numbers = draw(n, rng)
        kind = kinds[(n - 1) % len(kinds)]
        gold = numbers[kind]
        rows.append(
            {
                "id": f"img-{n:02d}",
                "category": "image",
                "query": QUESTIONS[kind],
                "image": path.relative_to(REPO).as_posix(),
                "grader": "numeric",
                "gold": f"{gold:g}" if kind == "users" else f"{gold:.2f}",
                "kind": kind,
            }
        )
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    ITEMS_PATH.write_text(text, encoding="utf-8", newline="\n")
    print(f"Wrote {len(rows)} invoices to {IMAGE_DIR.relative_to(REPO)} and {ITEMS_PATH.name}")
    return 0


def load(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text("utf-8").splitlines() if x]


async def run(limit: int | None, budget_usd: float) -> int:
    settings = get_settings()
    items = load(ITEMS_PATH)
    done = {r["id"] for r in load(RAW_PATH)}
    todo = [i for i in items if i["id"] not in done][:limit]
    spent_before = await openrouter_usage(settings)
    cap = settings.policy.benchmark.spend_cap_usd
    logged = load(RAW_PATH)
    spent_here = sum(r["cost_usd"] for r in logged)
    per_item = max((r["cost_usd"] for r in logged), default=0.03)  # a guess until the pilot
    print(f"{len(todo)} picture(s) to run; ${spent_here:.4f} of ${budget_usd:.2f} used so far; "
          f"OpenRouter spend ${spent_before:.4f} of ${cap:.2f}")  # fmt: skip
    services, cache = build_services(settings, "readwrite", None)
    services = with_judges(services)
    try:
        for item in todo:
            if spent_here + per_item > budget_usd or spent_before + per_item > cap:
                print(f"STOPPED before {item['id']}: the next picture could pass the budget.")
                break
            data = base64.b64encode((REPO / item["image"]).read_bytes()).decode()
            request = RouteRequest(query=item["query"], image_b64=f"data:image/png;base64,{data}")
            trace = await pipeline.route(request, services, benchmark=True)
            answer = trace.rounds[trace.answer_round]
            verdict = grade(item, answer.final)
            verify = [n for r in trace.rounds for n in r.nodes if n.type == "verify"]
            record = {
                "id": item["id"],
                "kind": item["kind"],
                "gold": item["gold"],
                "final": answer.final,
                "correct": verdict.correct,
                "grade": verdict.reason,
                "tier": trace.answer_tier,
                "escalations": trace.escalations,
                "low_confidence": trace.low_confidence,
                "verifier": verify[-1].summary if verify else None,
                "cost_usd": trace.totals.cost_usd,
                "latency_ms": trace.totals.latency_ms,
                "logged_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "trace": trace.model_dump(mode="json"),
            }
            with RAW_PATH.open("a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            spent_here += record["cost_usd"]
            spent_before += record["cost_usd"]
            per_item = max(per_item, record["cost_usd"])
            mark = "right" if verdict.correct else "WRONG"
            print(f"  {item['id']} {mark}: gold {item['gold']}, FINAL {answer.final!r} "
                  f"(${record['cost_usd']:.4f}, {record['latency_ms'] / 1000:.1f} s)")  # fmt: skip
    finally:
        await services.client.aclose()
        cache.close()
    return summary()


def summary() -> int:
    settings = get_settings()
    rows = load(RAW_PATH)
    if not rows:
        print("Nothing logged yet.")
        return 1
    n, right = len(rows), sum(r["correct"] for r in rows)
    cost = sum(r["cost_usd"] for r in rows) / n
    result = {
        "added": "2026-12-08",
        "label": "MEASURED",
        "what": (
            "Made-up Acme Cloud invoices drawn by bench/image_check.py, one numeric question each "
            "(total, GST, taxable amount or extra users), through NeuroRoute at the balanced "
            "preference with the picture, graded with the benchmark's numeric grader. Clean "
            "renders, not photos or scans; no question needs the handbook too."
        ),
        "n": n,
        "of_items": len(load(ITEMS_PATH)),
        "correct": right,
        "accuracy": round(right / n, 4),
        "wilson_95": wilson(right, n),
        "by_kind": {
            k: {
                "correct": sum(r["correct"] for r in rows if r["kind"] == k),
                "n": sum(r["kind"] == k for r in rows),
            }
            for k in QUESTIONS
        },  # fmt: skip
        "escalated": sum(r["escalations"] > 0 for r in rows),
        "low_confidence": sum(r["low_confidence"] for r in rows),
        "cost_usd_mean": round(cost, 6),
        "inr_per_1k": round(inr_per_1k(cost, settings.prices.usd_inr.rate), 2),
        "cost_label": "ESTIMATED (list prices)",
        "measured_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    text = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    RESULTS_PATH.write_text(text, encoding="utf-8", newline="\n")
    print(f"Images: {right}/{n} right (Wilson 95% {result['wilson_95']}); "
          f"${cost:.4f} a question (estimated); escalated {result['escalated']}")  # fmt: skip
    print(f"Wrote {RESULTS_PATH.relative_to(REPO)} (MEASURED, added 2026-12-08)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Image questions check (added 8 Dec)")
    parser.add_argument("command", choices=["make", "run", "summary"])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--budget", type=float, default=0.10, help="USD for this check in all")
    args = parser.parse_args()
    if args.command == "make":
        return make()
    if args.command == "summary":
        return summary()
    return asyncio.run(run(args.limit, args.budget))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    sys.exit(main())
