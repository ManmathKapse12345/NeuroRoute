# NeuroRoute

A budget-aware inference planner, built for SNH'26 (AI track, problem statement **SNH-AI-02**).
For each question it picks the cheapest plan likely to get it right: which model size, whether to
search the company handbook, whether to use a calculator, and whether to double-check the answer.
It escalates only when it is unsure, and shows a receipt for every answer.

> **Status, 4 Dec 2026 (milestone 3 of 6): escalating when unsure.**
> - **Built, not yet measured:** the OpenAI-compatible endpoint (`/v1/chat/completions`), a
>   question analyzer, handbook search over 40 pages, a calculator tool, `/v1/route` with a full
>   trace at `/v1/traces/{id}`, and a bare Playground. New in M3: a start-tier estimate from the most
>   similar calibration questions, a double-check by a second model, a confidence score for every
>   answer, and an escalation ladder (handbook, calculator, bigger model, more reasoning, the large
>   model) bounded by the request's budget.
> - **Done:** the four fixed baseline runs and the calibration walks (every calibration question
>   up the whole ladder), logged in [`bench/raw/`](bench/raw/). The confidence model is fitted on the
>   calibration split only and frozen in `backend/data/confidence.json`. This README shows no
>   benchmark numbers until the report that compares NeuroRoute with the baselines exists.
> - **Next:** the benchmark report on the 90 test questions (M4), the receipt and graph view (M5).

## Live

- UI: https://neuroroute-shn.vercel.app (Vercel)
- API: https://neuroroute-api-aru4.onrender.com/health (Render free instance: after about 15 minutes
  idle, the first request takes up to a minute while it wakes up)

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
npm run dev                            # http://localhost:5173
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
```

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
            oracle.py) and raw logs (raw/)
frontend/   Vite + React + TypeScript + Tailwind UI: the Playground
scripts/    demo_check.py: checks each demo moment against a running API
examples/   switch_demo.py: the one-line OpenAI SDK switch
```
