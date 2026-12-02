# NeuroRoute

A budget-aware inference planner, built for SNH'26 (AI track, problem statement **SNH-AI-02**).
For each question it picks the cheapest plan likely to get it right: which model size, whether to
search the company handbook, whether to use a calculator, and whether to double-check the answer.
It escalates only when it is unsure, and shows a receipt for every answer.

> **Status, 3 Dec 2026 (milestone 2 of 6): the end-to-end slice.**
> - **Built, not yet measured:** the OpenAI-compatible endpoint (`/v1/chat/completions`), a
>   question analyzer, handbook search over 40 pages, a calculator tool, the planner and executor,
>   `/v1/route` with a full trace at `/v1/traces/{id}`, and a bare Playground: a support chat on the
>   left, the raw trace of each answer on the right.
> - **Done:** the benchmark's four fixed baseline runs (small, medium and large model with the
>   handbook, and the large model without it), logged in [`bench/raw/`](bench/raw/). This README
>   shows no benchmark numbers until the report that compares NeuroRoute with them exists.
> - **Next:** escalating when unsure and double-checking answers (M3), the benchmark report (M4),
>   the receipt and graph view (M5).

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
```

## Models

| Role | Model | Provider |
|---|---|---|
| Small (S) | gpt-oss-20b, low reasoning effort | Groq, reached through OpenRouter (Groq direct as backup) |
| Medium (M) | gpt-oss-120b, medium or high effort | Groq, reached through OpenRouter (Groq direct as backup) |
| Large (L) | GPT-6.2 Sol, low effort | OpenRouter |
| Double-check | Gemini 3.8 Flash, low effort | Google Gemini API; the same model through OpenRouter if Google's API is overloaded (live app only, never in the benchmark) |

Prices, with their sources and the date each was checked, are in
[`backend/config/prices.yaml`](backend/config/prices.yaml). Model settings, fallbacks and published
rate limits are in [`backend/config/tiers.yaml`](backend/config/tiers.yaml).

## Repository layout

```
backend/    FastAPI app (app/), config (config/), handbook corpus and recorded traces (data/), tests
bench/      benchmark items, splits, graders, the runner (run.py) and raw logs (raw/)
frontend/   Vite + React + TypeScript + Tailwind UI: the Playground
scripts/    demo_check.py: checks each demo moment against a running API
examples/   switch_demo.py: the one-line OpenAI SDK switch
```
