# NeuroRoute

A budget-aware inference planner, built for SNH'26 (AI track, problem statement **SNH-AI-02**).
For each question it picks the cheapest plan likely to get it right: which model size, whether to
search the company handbook, whether to use a calculator, and whether to double-check the answer.
It escalates only when it is unsure, and shows a receipt for every answer.

> **Status, 4 Dec 2026 (milestone 4 of 6): measured and frozen.**
> - **Built and measured:** right-sized answers with a safety net. NeuroRoute starts each question
>   at the model size that worked for the most similar calibration questions, scores its confidence
>   in every answer, and escalates (handbook, calculator, bigger model, more reasoning, the large
>   model) only when that score is low, within the request's budget. It ran on the 90 test
>   questions at three preferences against four fixed setups, a shuffled control and an oracle. The
>   results are frozen: see [Results](#results-frozen-4-dec-2026) and the UI's Benchmark page.
> - **Built, not yet measured:** the OpenAI-compatible endpoint (`/v1/chat/completions`),
>   `/v1/route` with a full trace at `/v1/traces/{id}`, and the Playground, which replays each
>   answer's steps as a graph.
> - **Next:** the receipt and confidence badge beside every answer, the trace page and recorded
>   fallback replays (M5), then the submission (M6).

## Live

- UI: https://neuroroute-shn.vercel.app (Vercel)
- API: https://neuroroute-api-aru4.onrender.com/health (Render free instance: after about 15 minutes
  idle, the first request takes up to a minute while it wakes up)

## Results (frozen 4 Dec 2026)

The 90 test questions, from [`bench/results/pitch_numbers.md`](bench/results/pitch_numbers.md),
which `bench/analyze.py` generates from the raw logs. Frozen at 02:44 IST on 4 Dec 2026 from commit
`cab5678`, dataset sha256 `d62d49f03f51`. Ranges are 95% bootstrap intervals.

| Setup | Answered correctly (measured) | ₹ per 1,000 questions (estimated) | Slowest 1 in 20, P95 (measured, virtual clock) |
|---|---|---|---|
| Large model + handbook (Priya's pipeline today) | 92.2% (86.7% to 97.8%) | ₹183.42 | 4.6 s |
| NeuroRoute, balanced | 92.2% (86.7% to 97.8%) | ₹54.71 | 6.0 s |
| Large model alone (the brief's fixed pipeline) | 47.8% (37.8% to 57.8%) | ₹51.78 | 2.7 s |

- **Same accuracy, about a third of the cost.** Question by question, NeuroRoute (balanced) scored
  0.0 points different from the large model with the handbook (−4.4 to +4.4, measured) and cost
  0.30 times as much (0.22 to 0.39, estimated at list prices).
- **Slower at the tail.** Its slowest 1 in 20 answers took 6.0 s against 4.6 s (measured).
- **The decisions matter, not only the mix of models.** It scored 6.7 points above a shuffled
  control, which deals the same mix of models to the questions at random (1.1 to 13.3, measured).
- **Most questions don't need the large model.** A smaller model answered 93.3% of the test
  questions correctly (the oracle, measured). NeuroRoute, balanced, moved up to a bigger step on
  4.4% of them (measured).
- **Its confidence tells right from wrong.** AUROC 0.925 (0.860 to 0.979) on the test rounds, held
  out; 0.779 (0.636 to 0.995) cross-validated on the calibration split (both measured).

Latency runs on a virtual clock: each model call counts at its first live latency. Cost counts every
call at list price, cached or not, so actual spend was lower. Every other setup (the small and
medium models with the handbook, the other two preferences, the shuffled controls and the oracle)
is on the Benchmark page and in [`bench/results/results.json`](bench/results/results.json).

## Quick start

Requirements: Python 3.14 and Node 24.

```bash
# API (from the repo root)
cd backend
py -3.14 -m venv .venv                 # macOS/Linux: python3.14 -m venv .venv
.venv\Scripts\activate                 # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
copy ..\.env.example .env              # macOS/Linux: cp ../.env.example .env, then add your keys
pytest -q                              # no network: every provider is mocked
python -m app.providers.smoke --tools  # one live call per model role; spends well under $0.01
uvicorn app.main:app --reload          # http://localhost:8000/health

# The one-line switch (another terminal, venv active, from the repo root): an OpenAI SDK app
# pointed at NeuroRoute by changing only base_url. Live; well under $0.01.
python examples/switch_demo.py http://localhost:8000

# UI (second terminal, from the repo root)
cd frontend
npm install
npm run dev                            # http://localhost:5173; the Benchmark page is at /benchmark
npm run api-types                      # with the API running: regenerate src/api-types.ts from its
                                       # OpenAPI schema (openapi-typescript via npx, TypeScript 5.9)
```

The `Makefile` wraps these (`make test`, `make lint`, `make smoke`, `make api`, `make ui`,
`make demo-check BASE_URL=...`). On Windows without GNU make, `mingw32-make` runs the same targets.

## Benchmark

150 questions in [`bench/items.jsonl`](bench/items.jsonl): 60 for calibration (every setting is
chosen on these) and 90 for test. Each answer and model call is logged in [`bench/raw/`](bench/raw/),
so a fresh clone can replay every run without an API key.

```bash
make bench-estimate                                        # projected cost; no model calls
make bench CACHE_MODE=readwrite RUN=fixed_S_rag LIMIT=10   # live, spends credit: a 10-question
                                                           # pilot; rerun to continue; stops at the
                                                           # spend cap or on a provider failure
make bench                                                 # replay everything from bench/raw
python bench/run.py summary                                # progress and accuracy so far
python bench/calibrate.py estimate                         # what the calibration walks have left to spend
python bench/calibrate.py walk                             # live, spends credit; rerun to continue
python bench/calibrate.py fit --dry-run                    # fit and score the confidence model; writes nothing
python bench/analyze.py                                    # results.json and pitch_numbers.md from bench/raw
python bench/analyze.py --freeze                           # the same on a clean tree, stamped with the commit
                                                           # and the hashes of the logs
python bench/analyze.py --project --per-day N --mix E:M:C  # projected monthly cost for your own traffic
                                                           # (easy:moderate:complex shares; no default mix)
```

`bench/analyze.py` writes [`bench/results/results.json`](bench/results/results.json), its
byte-identical copy `backend/data/results.json` (the API is deployed from `backend/` alone, and
`GET /v1/benchmark` serves this copy) and [`pitch_numbers.md`](bench/results/pitch_numbers.md). The
Benchmark page shows `results.json` as written and computes no numbers itself.

The confidence model is a logistic regression over 14 signals read from each answer's trace (the
double-check's verdict, agreement with the previous answer, whether the cited handbook text backs
the answer, the calculator result, the answer's format and the plan). It is fitted and scored with
5-fold cross-validation grouped by question on the calibration walks; each tier's acceptance
threshold is the lowest score at which accepted answers are at least about as accurate as the large
model with the handbook. Scores are in `bench/results/calibration.json`.

## Models

| Role | Model | Provider |
|---|---|---|
| Small (S) | gpt-oss-20b, low reasoning effort | Groq, reached through OpenRouter (Groq direct as backup) |
| Medium (M) | gpt-oss-120b, medium or high effort | Groq, reached through OpenRouter (Groq direct as backup) |
| Large (L) | GPT-6.2 Sol, low effort | OpenRouter |
| Double-check | Gemini 3.8 Flash, low effort | Google Gemini API; the same model through OpenRouter if Google's API is overloaded or rate-limited |

Prices, with their sources and the date each was checked, are in
[`backend/config/prices.yaml`](backend/config/prices.yaml). Model settings, fallbacks and published
rate limits are in [`backend/config/tiers.yaml`](backend/config/tiers.yaml).

## Repository layout

```
backend/    FastAPI app (app/), config (config/), handbook corpus and recorded traces (data/), tests
bench/      benchmark items, splits, graders, the runner (run.py), calibration (calibrate.py,
            oracle.py), the analysis (analyze.py), raw logs (raw/) and frozen results (results/)
frontend/   Vite + React + TypeScript + Tailwind UI: the Playground, with each answer's steps
            replayed as a graph, and the Benchmark page
scripts/    demo_check.py: checks each demo moment against a running API
examples/   switch_demo.py: the one-line OpenAI SDK switch
```
