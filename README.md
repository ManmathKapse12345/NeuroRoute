# NeuroRoute

A budget-aware inference planner, built for SNH'26 (AI track, problem statement **SNH-AI-02**).
For each question it picks the cheapest plan likely to get it right: which model size, whether to
search the company handbook, whether to use a calculator, and whether to double-check the answer.
It escalates only when it is unsure, and shows a receipt for every answer.

> **Status, 2 Dec 2026 (milestone 1 of 6): the foundation.** Built, not yet measured: a model client
> with a response cache, retries and fallbacks; configuration with checked model IDs and prices; a
> health endpoint; a status page. **Next:** the planner, the OpenAI-compatible endpoint and the
> benchmark. No benchmark numbers exist yet, so this README shows none.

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

# UI (second terminal, from the repo root)
cd frontend
npm install
npm run dev                            # http://localhost:5173
```

The `Makefile` wraps these (`make test`, `make lint`, `make smoke`, `make api`, `make ui`,
`make demo-check BASE_URL=...`). On Windows without GNU make, `mingw32-make` runs the same targets.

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
bench/      benchmark items and splits; the harness arrives in milestone 2
frontend/   Vite + React + TypeScript + Tailwind UI
scripts/    demo_check.py: checks each demo moment against a running API
examples/   the two-line OpenAI SDK switch (milestone 2)
```
