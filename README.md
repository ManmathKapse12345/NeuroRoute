# NeuroRoute

A budget-aware inference planner, built for SNH'26 (AI track, problem statement **SNH-AI-02**).
For each question it picks the cheapest plan likely to get it right: which model size, whether to
search the company handbook, whether to use a calculator, and whether to double-check the answer.
It escalates when its confidence score is below a bar, and shows a receipt for every answer.

> **Status, 7 Dec 2026 (milestone 6 of 6, submission): NeuroRoute for SNH'26, problem statement SNH-AI-02.**
> - **Built and measured:** right-sized answers with a safety net. NeuroRoute starts each question
>   at the model size that worked for the most similar calibration questions, scores its confidence
>   in every answer, and escalates (handbook, calculator, bigger model, more reasoning, the large
>   model) only when that score is low, within the request's budget. It ran on the 90 test
>   questions at three preferences against four fixed setups, a shuffled control and an oracle. The
>   results are frozen: see [Results](#results-frozen-4-dec-2026) and the UI's Benchmark page.
> - **Built and measured (added 8 Dec):** the one-line switch. All 90 test questions at all three
>   preferences, sent with the official OpenAI Python SDK to `/v1/chat/completions` and answered
>   from the logged model responses (no model calls), came back the same as the benchmark's own
>   code path on 270 of 270: same final answer, answering model, step-ups and cost, with the SDK's
>   message, token usage and headers matching the trace. 249 of 270 were right, as in the frozen
>   logs (`bench/results/endpoint_check.json`, measured). See [Use it from an app](#use-it-from-an-app).
> - **Built, not yet measured:** `/v1/route` with a full trace at `/v1/traces/{id}`, and the UI around them (see
>   [The UI](#the-ui)), plus recorded runs of the example questions that replay when the live
>   service can't answer. The Playground also offers one question from the held-out test split;
>   it runs through the live API and returns a single rubric verdict linked to its trace. This is
>   an individual check, not an aggregate accuracy estimate. Added 7 Dec: an Activity page
  (`GET /v1/metrics`, `GET /v1/traces`) with totals over the server's own live answers, and a
  savings estimate (`POST /v1/estimate`) that sorts pasted questions by their most similar
  benchmark questions and prices a month both ways from the frozen costs, labelled projected.
  The sorting itself is measured: it put 76 of 90 test questions in their real category
  (`bench/results/estimate_check.json`).
>   Also added 7 Dec, **built and measured, then switched off:** a number check that steps up
>   when an answer's figure appears in no source (see [Limitations](#limitations)).
>   Also added 7 Dec, **built and measured (8 Dec):** a side-by-side compare in the Playground that
>   asks the same question of the large model + handbook too (`POST /v1/route` with
>   `mode: "fixed_L_rag"`) and shows both answers, costs (estimated) and times (measured). It is
>   one question at a time, ungraded; the 90-question comparison stays the benchmark's. Measured
>   on 8 Dec from the cache (no model calls): on the 90 test questions it gave the frozen
>   large-model + handbook run's answer, model and cost 90 of 90 times (83 of 90 right, as in the
>   log; `bench/results/stream_check.json`, measured).
>   Also added 7 Dec, **built and measured (8 Dec):** image questions. One PNG, JPEG or WebP picture
>   (up to 2 MB) goes with a question; only the large model reads pictures, so it answers, and the
>   second-model check sees the picture too. The benchmark has no image questions, and the
>   confidence model was fitted on text only, so image answers are labelled as such. Measured on
>   16 made-up invoices drawn by `bench/image_check.py`, each with one numeric question (total,
>   GST, taxable amount or extra users): 16 of 16 right (Wilson 95% 81% to 100%), about $0.0047 a
>   question (estimated), none stepped up (`bench/results/image_check.json`, measured). These are
>   clean renders, not photos or scans, and no question needs the handbook as well.
>   Added 8 Dec, **built and measured (when it fires, not accuracy):** web search. A question that needs fresh information
>   and is not about Acme Cloud (for example "What is the latest stable version of Python?") is
>   searched on Tavily beside the handbook search; the answer sees three results and can cite them
>   as [w1]-[w3], with the links in the graph's web step. No benchmark question searches. On 20
>   questions written beforehand (`bench/results/web_check.json`, measured): it searched for 8 of
>   12 that needed fresh information (it missed "most recent", "newest", and "today's price",
>   where "price" reads as an Acme Cloud word) and held back on 8 of 8 that didn't; 5 of the 8
>   answers that searched cite a result as [wN] (two more cite in the wrong format). Whether the
>   answers are true is not checked.
>   Added 8 Dec, **built, not yet measured:** spoken questions. In the Playground, the microphone button ("Ask out loud")
>   records up to 30 seconds (or "Try a sample: a spoken question"); Whisper on Groq turns it into text, and
>   the transcript then goes through every step a typed question does. The transcript is shown
>   above the answer, and the graph starts with "Listened to the question". `POST /v1/route` takes
>   `audio_b64`; the OpenAI-compatible endpoint takes typed questions only.
>   Added 8 Dec, **built and measured:** live streaming. The Playground asks through
>   `POST /v1/route/stream` (server-sent events), so the graph is drawn while the question is
>   answered: each step appears as it starts and turns done as it ends, under a "LIVE" tag, and the
>   finished trace can be replayed as before. `stream=true` on the OpenAI-compatible endpoint now
>   works too. The answer itself arrives whole, not word by word. Measured from the cache on the
>   90 test questions at all three preferences (no model calls): the live graph gave the same
>   answer, model, step-ups and cost as the benchmark pipeline and streamed every step of the saved
>   trace 270 of 270 times, and `stream=true` read with the OpenAI SDK matched 270 of 270, text and
>   usage included (`bench/results/stream_check.json`, measured).
>   Added 8 Dec, **built, not yet measured:** follow-up questions. A request with earlier messages
>   (`history` on `/v1/route`, or the earlier user and assistant messages on the OpenAI-compatible
>   endpoint) first has its last message rewritten by the small model as a standalone question
>   (after a refund question, "How do I ask for it?" should come back as a refund question;
>   `make demo-check` asks exactly that), which then goes
>   through every step a single question does. The graph starts with "Read the conversation", the
>   answer shows "Read as ...", and the receipt's large-model + handbook estimate prices the whole
>   conversation, as Priya's app sends it today (estimated). A request without earlier messages
>   takes exactly the old path, so the frozen results are unchanged. **Measured** the same day on
>   four sets of conversations, each committed before it was run (`bench/results/followup_check*.json`,
>   a word-match check). The rewrite prompt is in its third version: the first often left "his" or
>   "it" unresolved, and the second fixed that and long chats but broke "what about ...?"
>   follow-ups. On a held-out set written before the third version, it named what 12 of 12
>   follow-ups pointed back to and kept 2 of 2 standalone questions (first version 10 of 12 and
>   1 of 2, second 9 of 12 and 2 of 2). On the earlier sets it resolved 11 of 12 short follow-ups,
>   8 of 9 in chats of 4 to 12 messages, and 10 of 10 "what about ...?" follow-ups (that set was
>   seen while writing it, so it is not a clean test). When the rewrite comes back unchanged but
>   still says "his", "it" or "and ...", the graph and the answer say it couldn't tell what that
>   refers to.
> - **Next:** a check that catches wrong numbers without stopping right answers (the break-it
>   test caught 0 of 90 corrupted answers; the number check caught 45 but cost more on real
>   questions), and measuring the endpoint and the UI on real traffic.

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
| Medium model + handbook for every question | 92.2% (86.7% to 97.8%) | ₹39.76 | 1.6 s |
| NeuroRoute, balanced | 92.2% (86.7% to 97.8%) | ₹54.71 | 6.0 s |
| Large model alone (the brief's fixed pipeline) | 47.8% (37.8% to 57.8%) | ₹51.78 | 2.7 s |

- **A fixed medium model does as well on this benchmark, for less.** NeuroRoute (balanced) scored
  0.0 points different from it (−4.4 to +4.4, derived) and cost 1.38 times as much (0.96 to 1.89,
  estimated); the medium model is also faster at the tail. Routing pays on the easy questions (₹15.8
  per 1,000 against ₹27.5; 30 of 30 right against 29) and costs more on the moderate ones (₹38.5
  against ₹27.4; 28 against 29) and the complex ones (₹109.8 against ₹64.4; 25 each). Costs
  estimated, accuracy measured.
- **Against the large model: the same measured accuracy, about a third of the cost.** Question by question, NeuroRoute (balanced) scored
  0.0 points different from the large model with the handbook (−4.4 to +4.4, measured) and cost
  0.30 times as much (0.22 to 0.39, estimated at list prices).
- **Slower at the tail.** Its slowest 1 in 20 answers took 6.0 s against 4.6 s (measured).
- **The decisions matter, not only the mix of models.** It scored 6.7 points above a shuffled
  control, which deals the same mix of models to the questions at random (1.1 to 13.3, measured).
- **What the second round added.** On NeuroRoute's own answers (balanced), 79 of 90 first answers
  were right and 83 final ones: 6 questions got a second round, which fixed 4 and broke none, a
  gain of 4.4 points (1.1 to 8.9, derived from the logs on 5 Dec; `checks.own_trace` in
  `results.json`). The 6 include 2 that repeated a step to use the calculator, which the 4.4%
  escalation rate below does not count.
- **The second model rarely catches a wrong answer.** Where it checked every test answer (best
  quality), it flagged 1 of 11 wrong ones and passed 9, and flagged 3 of 83 right ones. On the
  calibration walks it flagged 6 of 60 wrong answers and passed 51 (derived,
  `checks.verifier`).
- **Against a different first plan.** Deciding the model once before answering, with no check and
  no escalation, scored 85.6% (77.8% to 92.2%) at ₹44.45 per 1,000 questions and a P95 of 3.4 s;
  NeuroRoute, balanced, scored 6.7 points more (1.1 to 13.3, paired). This is not the effect of
  checking and escalating alone: that side uses the fixed runs' answers, with search and the
  calculator always on, 77 of 90 right against NeuroRoute's own 79 first answers. Derived on 5 Dec
  from the frozen logs (`ablations` in `results.json`).
- **Most questions don't need the large model.** A smaller model answered 93.3% of the test
  questions correctly (the oracle, measured). NeuroRoute, balanced, moved up to a bigger step on
  4.4% of them (measured).
- **Its confidence tells right from wrong.** AUROC 0.925 (0.860 to 0.979) on the test rounds, held
  out; 0.779 (0.636 to 0.995) cross-validated on the calibration split (both measured).

Latency runs on a virtual clock: each model call counts at its first live latency. Cost counts every
call at list price, cached or not, so actual spend was lower. Every other setup (the small and
medium models with the handbook, the other two preferences, the shuffled controls and the oracle)
is on the Benchmark page and in [`bench/results/results.json`](bench/results/results.json).

## How it works

Each request goes through the five stages the SNH-AI-02 brief names: complexity estimator →
model/tool graph generation → execution → confidence check → escalation or termination. Code is
in `backend/app/`; the Playground and the Trace page show the same five stages for every answer.

```
question
 1. Complexity estimator
    analyze    keyword rules label it (topic, risk, whether it needs the handbook or arithmetic),
               and ask the small model when they aren't sure; if that call fails, the rules'
               guess stands                                                          analyzer/
    estimate   the 7 most similar calibration questions, the closest counting most, give each
               model size a chance of getting it right; the smallest size that clears the
               preference's bar goes first, else the large model                     estimator/knn.py
 2. Model/tool graph generation
    plan       fixed rules choose the model size and effort, handbook search, the calculator and
               the double-check, and compile them into a graph of typed steps        planner/compiler.py
 3. Execution
    run        an asyncio executor runs the graph layer by layer, checking the budget before every
               step: [search] -> answer [-> calculator] -> [double-check]           executor/
 4. Confidence check
    score      a calibrated model turns 14 signals from the round into a confidence  confidence/
 5. Escalation or termination
      score ≥ bar -> stop: the answer, with a receipt and plain-language reasons     planner/reasons.py
      score < bar -> escalate: the next ladder step (search the handbook, add the calculator, the
                     medium model, more thought, the large model, ask again) and back to stage 3,
                     within the request's cost, time, model-call and escalation caps; at a cap,
                     stop with the most confident answer, marked unsure              planner/ladder.py,
                                                                                     planner/budget.py
```

The route is chosen by code, not by a model: the analyzer's labels and the question's embedding are
its only model inputs, and the estimate, plan, ladder and thresholds are rules and numbers in
`backend/config/policy.yaml`. Every step records its model, tokens, cost, time and status in the
trace, which is stored in SQLite (`store.py`) and served at `/v1/traces/{id}`. Model responses are
cached in SQLite too (`providers/cache.py`); the benchmark replays its logged calls through that
cache.

## The UI

| Page | What it shows |
|---|---|
| Playground (`/`) | Opens with the headline from the frozen results (accuracy and ₹ per 1,000 questions against the large model + handbook, and the medium-model comparison where routing doesn't pay) and, until you ask something, the billing example's recorded run, marked "Recorded run" (no model call). Ask support questions and inspect the answer, execution graph, step inspector, confidence badge and receipt. The break-it control is in Configuration; its result appears below the panes. “Try a question we didn't choose” runs one held-out test question and shows the rubric verdict beside its actual trace. “Compare with today's pipeline” also asks the large model + handbook and shows both answers side by side, with each one's cost (estimated), time (measured) and model calls; live answers aren't graded, so you judge which is right. It costs one more large-model call and is off during break-it. |
| Benchmark (`/benchmark`) | The benchmark and the proof panel with every wrong answer, then "Claims and test evidence": each check run after the freeze (one-line switch, streaming, compare, follow-ups, images, web search, savings sorting), read from copies of its `bench/results/` file |
| Activity (`/activity`) | Totals over this server's live answers (questions, cost against the fixed pipeline, how often it stepped up, response time) and its newest runs. Recorded replays, break-it runs and the large-model half of side-by-side compares are left out of the totals. The run list has no question text; the page shows it only for runs made in this browser. The server's storage is cleared on each deploy. |
| Your savings (`/savings`) | Paste past questions and a daily volume; see a month with NeuroRoute (balanced) against the large model + handbook, labelled projected, beside how often the sorting is right (measured). No model is called and nothing is stored. Questions unlike anything tested are counted and left out. |
| Traces (`/traces`) | Recent answer receipts saved in this browser, with links to each full trace |
| Safety (`/safety`) | How often a second model checks and it steps up, what that fixed and missed, the break-it result, confidence against accuracy, every miss, and the rule-based refusal path |
| Developers (`/developers`) | Python, JavaScript and curl examples, response headers, limits |
| Receipt (`/trace/<id>`) | One answer, step by step |

The graph is replayed from the trace after the answer arrives; nothing is streamed. The Safety page
and break-it switch read copies of the frozen files in `frontend/src/data/`, so they show
while the free API instance wakes up. If a file in `backend/data/` changes, copy it there too
(`backend/tests/test_frontend_evidence.py` fails until the copies match).
The look follows my Google Stitch design (8 Dec, credited in DISCLOSURES.md): a top navigation
bar with each page's tag (for example "Frozen 4 Dec · n=90") and, on the Playground, the preference
switch; large page titles;
the earlier near-black and grey surfaces with blue accents and the blue tier ramp (the Stitch teal
palette was tried and reverted on 8 Dec), and Archivo, Lato and Source Code Pro type. The Playground opens with the one-line switch, then
the support chat (question box at the bottom) beside the live graph, step inspector and receipt; the
Benchmark page opens with today's pipeline beside NeuroRoute, then the charts, the proof panel and
"Claims and test evidence". The Benchmark page opens with headline tiles read from the frozen results, and each receipt
shows where its cost went, step by step, from the trace's own cost estimates.
The header menu button opens or collapses the left navigation on desktop and opens it as a drawer on
mobile. The route-mark logo is shared with the browser favicon.
Use the Light/Dark control in the top bar to switch themes; the choice is remembered in this browser.
Playground buttons load the examples returned by `/v1/examples`; the API reads
them from `backend/config/examples.yaml`, and each link uses an ID from that list.
The held-out check uses `GET /v1/examples/random` followed by
`POST /v1/examples/{id}/grade`. Its answer and rubric stay on the server; the UI receives only the
question, correct/incorrect verdict and trace ID. The source is the frozen test split in
`bench/items.jsonl`; regenerate the backend-only copy with `python bench/export_heldout.py` after
changing the source dataset. The verdict is useful for inspecting one example, not for estimating
overall system accuracy.

## Use it from an app

Change the OpenAI client's `base_url`; the `model` name picks how careful NeuroRoute is:

```python
from openai import OpenAI

client = OpenAI(base_url="https://neuroroute-api-aru4.onrender.com/v1", api_key="demo")
reply = client.chat.completions.create(
    model="neuroroute-balanced",  # or neuroroute-cost, neuroroute-quality
    messages=[{"role": "user", "content": "Can I get a refund 20 days after upgrading to Pro?"}],
)
```

The reply is a standard chat completion. NeuroRoute's own numbers come back in headers:
`X-NeuroRoute-Trace` (the trace id), `X-NeuroRoute-Tier` (the model size that wrote the answer),
`X-NeuroRoute-Cost-USD` (estimated at list prices), `X-NeuroRoute-Recorded: true` for a recorded run,
`X-NeuroRoute-Handoff: true` when a request is stopped before any model call, and
`X-NeuroRoute-PII-Masked` with the count of email/phone-like values replaced. Earlier user and
assistant messages (added 8 Dec) are read only to turn a follow-up into a standalone question
(`X-NeuroRoute-Rewritten: true`); messages of other roles are not used
(`X-NeuroRoute-Note: single-turn`). Email addresses and phone-like values are masked in the
question, system notes and earlier messages before routing and trace storage. This is a limited regex heuristic, not a
complete privacy filter. High-risk topics and recognized account-takeover requests get a fixed
refusal asking the customer to contact a qualified person; the demo does not connect to a staffed
human-transfer system. One picture may go in the last user message as an `image_url` part with a
`data:` URL (PNG, JPEG or WebP, up to 2 MB); a web link is refused, so the server never fetches an
address someone else chose. With `stream=true` the reply is OpenAI's chunk stream ending in
`[DONE]`: comment lines while the steps run, then the whole answer as one chunk (a step up to a
bigger model can replace an answer already written, so it is not sent word by word), and the
trace id is the chunks' id. Client-supplied tools get a 400 in OpenAI's error format. The public demo takes any API key and is protected by a limit of 10 requests a minute per
IP, 4,000 characters per question and a daily spending cap.

**Measured (added 8 Dec):** `python bench/endpoint_check.py` sends the 90 test questions at each
preference through this endpoint with the official OpenAI Python SDK, in-process, with every outgoing
request refused and model answers read from `bench/raw/calls.jsonl` (no key, no spend, about two
minutes). It asks `pipeline.route()` the same question from the same cache and compares. Result:
270 of 270 the same (Wilson 95% lower bound 98.6%), and 249 of 270 right, as in the benchmark logs.
Against the frozen logs themselves 267 of 270 match; the other 3 differ the same way when the
pipeline is replayed without the endpoint (the logged runs got a model error that the cache doesn't
keep), so they are replay differences, not the endpoint's. Conditions: single-turn questions, web
search off, the rate limit off and the spend cap raised for the one local client. Streaming,
pictures and multi-turn requests are not part of this check.

## Example questions and recorded runs

The Playground's example buttons come from [`backend/config/examples.yaml`](backend/config/examples.yaml)
through `GET /v1/examples`: a general question, a refund question answered from the handbook, and a
billing calculation. `scripts/record_demo.py` records a real run of each example at each preference
into `backend/data/recorded/`:

```bash
python scripts/record_demo.py --base-url http://localhost:8000   # live; start the API with
                                                                 # CACHE_MODE=off for fresh runs
```

The API replays a recording, marked "Recorded run" in the UI and `X-NeuroRoute-Recorded: true` in
the headers, only for the exact example question at that preference, and only when the live run
can't answer: the daily spending cap is reached, or the live run produced no answer. Setting
`DEMO_FORCE_RECORDED=1` always replays them, to rehearse the fallback. Any other question gets a
live answer or an honest error.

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
npm run dev                            # http://localhost:5173; pages are listed under The UI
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
python bench/analyze.py --add-ablation                     # 5 Dec: recheck every frozen number, then add
                                                           # the decide-before-answering ablation
python bench/analyze.py --add-checks                       # 5 Dec: the same recheck, then add the medium-model,
                                                           # own-answer and second-model comparisons
python bench/break_it.py estimate                          # break-it run: cache misses (no calls)
python bench/break_it.py run                               # live, spends credit: break-it over the 90 test questions
python bench/proof.py                                      # the proof panel's data (no model calls)
python bench/number_check.py trial                         # 7 Dec: number check on the calibration walks (no model calls)
python bench/number_check.py estimate                      # its two runs: cache misses and projected spend (no calls)
python bench/number_check.py run break_it                  # live, spends credit: break-it with the check on (also: run balanced)
python bench/estimate_check.py                             # 7 Dec: how well the savings estimate sorts the 90 test questions (no model calls)
python bench/image_check.py run                            # 8 Dec: live, spends credit (~$0.005 a picture): 16 made-up invoices
python bench/web_check.py run                              # 8 Dec: live, spends credit (~$0.02): when web search fires, on 20 questions
python bench/stream_check.py                               # 8 Dec: live graph, stream=true and the compare on the 90 test questions (no model calls)
python bench/endpoint_check.py                             # 8 Dec: the 90 test questions through /v1/chat/completions with the OpenAI SDK (no model calls)
python bench/analyze.py --refresh-pitch                    # 8 Dec: rewrite pitch_numbers.md from the committed results.json (untouched)
python bench/followup_check.py estimate                    # 8 Dec: the follow-up rewrite check's projected cost (no calls)
python bench/followup_check.py run --set heldout           # live, spends credit (under $0.01 a set): the rewrite prompts on a follow-up set (short, long, variation, heldout)
python scripts/make_demo_invoice.py                        # 7 Dec: redraws the made-up demo invoice (Pillow, dev only)
```

`bench/analyze.py` writes [`bench/results/results.json`](bench/results/results.json), its
byte-identical copy `backend/data/results.json` (the API is deployed from `backend/` alone, and
`GET /v1/benchmark` serves this copy) and [`pitch_numbers.md`](bench/results/pitch_numbers.md). The
The Benchmark page shows `results.json` as written and computes no numbers itself. A plain
`python bench/analyze.py` rewrites these files without the two 5 Dec additions and the freeze
stamp; run the two `--add-` commands again, or restore the committed files with git.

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

## Limitations

- **Follow-ups are rewritten, not remembered.** With earlier messages, the small model first
  rewrites the last one as a standalone question, and only that question is answered; the answer
  model never sees the conversation. The rewrite is measured on 50 short conversations
  written for it (MEASURED, a word-match check that can pass a rewrite whose meaning changed;
  every rewrite is in `bench/raw/followup_check*.jsonl`), not on real traffic. Answers to
  rewritten questions are not graded, the benchmark is single-turn, and the confidence model never
  saw a rewritten question (UNVERIFIED). The rewrite is shown ("Read as ...") so a wrong one can be spotted. Only the newest
  12 earlier messages, about 6 questions and answers, are read, and the oldest are dropped until
  the rest fit in 8,000 characters (`conversation` in `policy.yaml`; raised from 6 and 4,000 on
  8 Dec). Chats of up to 12 messages are in the measured sets; longer ones are UNVERIFIED. Your app or the
  Playground sends the conversation with each request; earlier messages are never stored. In
  English.
- **Streaming sends steps, not words.** The live graph shows each step as it starts and ends; the
  answer arrives whole when the request is done. A proxy that buffers events would make the graph
  appear all at once at the end (keep-alive lines every 10 s, and `X-Accel-Buffering: no`, are
  there to prevent it).
- **Web search is narrow, and its answers are not graded.** It runs only for fresh information that
  isn't about Acme Cloud, and a word rule decides that: it missed 4 of 12 fresh questions in the
  check above. None of the 150 benchmark questions searches, and no web answer is graded. The
  question goes to Tavily after email addresses and phone numbers are masked; results are not
  cached. Receipts price a search at Tavily's pay-as-you-go $0.008 (estimated) although the free
  plan bills nothing, and the confidence model never saw answers written from web results, so
  those answers are labelled. It needs `TAVILY_API_KEY`; without it the feature is off.
- **Spoken questions reach Groq before masking.** A recording can't be masked, only its
  transcript, so a spoken email address or phone number reaches Groq's speech-to-text. The
  transcript is masked before any other model sees it, and the recording is never cached or saved.
  A spoken request that needs a person is handed off after the transcription, so for audio "no
  model call" means "only the transcription". Transcription accuracy is not measured (the benchmark
  is typed), and receipts price it at Groq's list $0.04 an hour of audio, at least 10 s a request
  (estimated), although the free tier bills nothing. It needs `GROQ_API_KEY`.
- **Pictures are sent as they are.** Masking reads text only, so an email address or phone number
  inside an attached image reaches the large model and the second-model check unmasked. Image calls
  are never cached and the picture is not saved in the trace. Image questions are not in the
  benchmark, the confidence model was fitted on text questions, and each picture's size in tokens is
  assumed (1,500, `policy.yaml` images.tokens_estimate) when a budget is projected; the real call is
  priced from the provider's usage figures.
- **A small benchmark.** 150 questions about one made-up company's handbook, so the intervals are
  wide (for example −4.4 to +4.4 points for the headline accuracy difference). The start estimate
  and the confidence model learn from the 60 calibration questions only.
- **Slower at the tail.** Escalation adds calls: P95 6.0 s against 4.6 s for the large model with the
  handbook (measured, virtual clock).
- **Costs are estimates** at the providers' list prices, counted from each call's token usage.
- **The demo server forgets.** The Render instance has no persistent disk, so traces (and their
  `/trace/<id>` links) and the response cache last only until the next deploy or restart. Until
  then, the same question at the same preference gets the same answer again, from the cache.
- **Handbook search can miss a page.** Search takes the 5 closest passages, so for the demo's
  billing question it misses the price list with Starter's price and there is no amount to give. A
  live run escalates and is marked unsure, or answers with the proration formula, as the recorded
  runs do; the second model can accept an answer that gives no amount.
- **The safety net can miss.** Two cases seen in live checks outside the benchmark (5 Dec): the
  large model's final line was a question asking for the missing Starter price, and it was
  accepted; and an answer to "this month's total" left out the subscription and the GST on extra users,
  yet the second model called it correct and it was accepted. "Accepted" means the score passed the
  bar for that model (which can be low, so the badge shows both), not that the answer is right. All
  7 wrong balanced answers on the test split were accepted, and it marked none unsure; handing a
  question to a person is not built.
- **Break-it test: the balanced safety net caught none of the corrupted answers** (MEASURED,
  5 Dec, `bench/results/break_it.json` from `python bench/break_it.py run`). With the break-it
  switch on, every test question starts on the small model and its answer is corrupted (a number
  ×1.25, or another question's answer swapped in) before the checks run. At the balanced
  preference 0 of 90 were caught (Wilson 95% interval 0 to 4.1%), in every category. Balanced
  doesn't double-check small-model answers, and the confidence signals (format, handbook support,
  the similar-question prior) don't see a wrong number or a swapped answer that looks normal. In
  the one question that was double-checked, the checker found the problem and the answer was still
  accepted (0.79 against a bar of 0.73): the learned model gives the double-check little weight.
  Nothing was tuned after this run. The switch is in the Playground's Configuration panel and is
  the `X-NeuroRoute-Chaos: break-small` header. Its button asks "How many
  days do annual-plan customers have to request a refund?", one of the 90 test questions, picked on
  5 Dec because corrupting it changes the number of days. On the refund example question the
  changed number was the customer's own "20 days", which left the advice right.
- **Number check: it caught broken answers but only stopped right ones on real questions, so it
  is off** (MEASURED, 7 Dec, `bench/results/number_check.json` from `python bench/number_check.py`).
  Built after the break-it result: when an answer used the handbook or the calculator, every
  number in it must appear in the question, the handbook pages or a calculator result, or a
  bigger step runs. It has no threshold to tune. With it on, break-it caught 45 of 90 corrupted
  answers (easy 4/30, moderate 22/30, complex 19/30; 0 of 90 without it). On the 90 real test
  questions at balanced it fired 13 times, every time on an answer the frozen run got right
  (sums the model worked out without the calculator); two of those became wrong after stepping
  up, so accuracy went from 92.2% to 90.0% and the cost from ₹54.71 to ₹90.21 per 1,000
  questions. On the calibration walks it flagged 23 of 204 right answers and 2 of 22 wrong ones.
  So the live service ships with it off (`policy.yaml` `number_check.enabled: false`), and the
  headline numbers are the system without it. The Safety page shows all three results.
- **The recorded fallback covers only the three example questions;** any other question needs the
  live service.
- **Answers render basic Markdown** (lists, bold, code, links) but not tables.

## Disclosures

Every third-party API, model, dataset and notable library, and how AI assistance was used, is
listed in [DISCLOSURES.md](DISCLOSURES.md), as the SNH'26 rules require.

## Repository layout

```
backend/    FastAPI app (app/), config (config/: tiers, prices, policy and the demo's example
            questions), the handbook corpus, its index, the kNN index, the confidence model and
            the recorded demo runs (data/), tests
bench/      benchmark items, splits, graders, the runner (run.py), calibration (calibrate.py,
            oracle.py), analysis (analyze.py), held-out exporter (export_heldout.py), raw logs
            (raw/) and frozen results (results/)
frontend/   Vite + React + TypeScript + Tailwind UI: Overview, Playground, Benchmark, Safety,
            Developers and the receipt page (/trace/<id>)
scripts/    demo_check.py: checks each demo moment against a running API; record_demo.py: records
            the example questions' runs
examples/   switch_demo.py: the one-line OpenAI SDK switch
```
