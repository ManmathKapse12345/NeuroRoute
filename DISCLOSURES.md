# Disclosures

The SNH'26 rules require participants to disclose significant third-party technologies, APIs, models,
datasets and services. This file is updated in the same commit that adds each one.

## AI assistance

- The strategy and technical blueprint (private planning documents, not in this repository) were
  drafted with Claude (claude.ai) on 1 Dec 2026 and reviewed by me. The product and pitch approach also draws on a talk by
  Syed Zohaib about winning hackathons (I supplied a transcript; no text from it is reused).
- The code is written with Claude Code (model: Claude Opus 5.5) under my direction. I review every
  change and can explain every module.
- Provider facts (model IDs, prices, rate limits, reasoning settings) were researched by Claude Code
  from each provider's official docs on 2 Dec 2026. Each source URL and date is recorded in
  `backend/config/tiers.yaml` and `backend/config/prices.yaml`.
- AI-drafted content (the fictional handbook corpus and benchmark items) is listed below. Every gold
  answer is checked by hand.
- Benchmark settings (handbook search thresholds and the answer prompt's wording) were measured and
  proposed by Claude Code on the calibration split only, and approved by me on 3 Dec 2026. Claude
  Code also runs the benchmark scripts; every number comes from the logs in `bench/raw/`.
- The confidence model (M3, 4 Dec 2026) was fitted by `bench/calibrate.py` on the calibration walks
  only; its settings (regularisation, folds, the acceptance rule) were proposed by Claude Code and
  approved by me on 3 Dec 2026. Demo questions are picked from the system's actual behaviour, never
  by tuning thresholds, rules or prompts.
- The benchmark analysis (`bench/analyze.py`) and the Benchmark page (M4, 4 Dec 2026) were written by
  Claude Code. The analysis choices (a paired bootstrap of 10,000 resamples, a shuffled control per
  preference, the τ curve drawn from the calibration questions only, the 30-second time cap) were
  approved by me on 4 Dec 2026. The page computes no numbers: it shows `results.json` as
  `bench/analyze.py` wrote it.
- Chart colours were checked for colour-blind separation and contrast with the palette validator in
  Claude Code's bundled data-visualization skill.
- The demo UI (M5, 4 Dec 2026: the Playground's switch card, badge, receipt and reasons, the Trace
  page, the recorded fallback and `scripts/record_demo.py`) was written by Claude Code from the plan
  I approved on 4 Dec 2026. Its plain-language labels were proposed by Claude Code. The example
  questions' recorded runs are real runs of the live system, never edited.
- The pre-submission audit against the brief and the blueprint (4 Dec 2026) was run by Claude Code
  at my request. The fixes I approved from it (the brief's five stage names in the README and the
  UI, removing the temporary debug endpoint, and publishing this file) were written by Claude Code,
  as was the fix for the one bug its fresh-clone run found (the benchmark replay needed API keys).
- The break-it switch (5 Dec 2026: `app/chaos.py`, `bench/break_it.py`, the Playground toggle and
  the graph's "broken on purpose" badge) was written by Claude Code from the plan I approved on
  5 Dec 2026. Claude Code ran the 90-question break-it benchmark with my approval; its result is
  reported as measured, and nothing was tuned after it.
- The decide-before-answering ablation (`bench/analyze.py --add-ablation`), the proof panel
  (`bench/proof.py`, the Benchmark page's proof section) and the prompt-injection unit test
  (5 Dec 2026) were written by Claude Code from the plan I approved on 5 Dec 2026. The ablation
  is recombined from the frozen logs with no new model calls.
- The UI redesign (5 Dec 2026: the dark theme, the Overview, Safety and Developers pages, the
  two-pane Playground, the full receipt and the break-it result view) was written by Claude Code
  (model: Claude Sonnet 5.5), using its bundled frontend-design guidance, from the approach I chose on
  5 Dec 2026. It shows the frozen results and live traces; no result or threshold changed.
- Two break-it fixes (5 Dec 2026) were written by Claude Code and approved by me: the "why" lines no
  longer name a second first model, and the button asks a refund question where the corruption
  changes the answer. The corruption rule and the measured result are unchanged.

- The Activity page and the savings estimate (7 Dec 2026: `app/metrics.py`, `app/savings.py`,
  `app/api/activity.py`, `app/api/estimate.py`, `bench/estimate_check.py` and the two pages) were
  written by Claude Code from the plan I approved on 7 Dec 2026. They add no dependency and call
  no model; the sorting check was run once and reported as it came out, with nothing tuned.

- The number check (7 Dec 2026: `app/confidence/number_check.py`, `bench/number_check.py`, the
  graph badge and the Safety panel) was written by Claude Code from the plan I approved on
  7 Dec 2026. Claude Code ran its two benchmark runs with my approval ($0.013). The rule has no
  threshold and nothing was tuned after the results; I chose to ship it switched off because it
  raised cost and lowered accuracy on the real test questions.

- The side-by-side compare (7 Dec 2026: `frontend/src/Compare.tsx`, `Trace.mode`, the Activity
  split and demo check C) was written by Claude Code from the plan I approved on 7 Dec 2026. It
  adds no dependency; it reuses the benchmark's fixed_L_rag pipeline through the existing
  `/v1/route` endpoint. Testing it locally spent about $0.01.

- Image questions (7 Dec 2026: `app/images.py`, the planner, message, budget and cache changes,
  `ImageAttach.tsx`, `scripts/make_demo_invoice.py` and demo check I) were written by Claude Code
  from the plan I approved on 7 Dec 2026. Which models take images was checked on OpenRouter's
  model listings that day. The demo invoice is made up and drawn with Pillow (a dev-only
  dependency, already installed with the backend). Testing it locally spent about $0.02.

- Web search (8 Dec 2026: `app/tools/web_search.py`, the web_search node, the planner rule, the
  WEB RESULTS message, demo check W and the inspector's web results) was written by Claude Code
  from the plan I approved on 8 Dec 2026. Tavily's API, credits and limits were checked in its docs
  that day. I created the Tavily key and put it in `backend/.env` and on Render myself.

- Spoken questions (8 Dec 2026: `app/audio.py`, the transcribe step, `AudioRecord.tsx`, the
  spoken sample, demo check V) were written by Claude Code from the plan I approved on 8 Dec 2026,
  including that the recording reaches Groq before masking. Groq's speech-to-text model, price and
  limits were checked in its docs that day. It uses the Groq key I already had.

- Live streaming (8 Dec 2026: `app/events.py`, `app/api/stream.py`, stream=true on the
  OpenAI-compatible endpoint, `liveTrace.ts`, the Playground's live graph and demo check L) was
  written by Claude Code from the plan I approved on 8 Dec 2026. It adds no dependency: FastAPI's
  StreamingResponse and the browser's fetch stream.

- The endpoint measurement (8 Dec 2026: `bench/endpoint_check.py`, its result file, the
  pitch-numbers row and `bench/analyze.py --refresh-pitch`) was written and run by Claude Code at
  my request. It makes no model calls and adds no dependency (it uses the OpenAI SDK and FastAPI's
  TestClient, already installed). The result is reported as it came out; nothing frozen changed.

- Google Stitch (AI interface design, 8 Dec 2026): I designed screen mock-ups there (project
  "NeuroRoute: technical blueprint v3"). Claude Code fetched them through the Composio connector
  and built them into the UI: the design system's colours and type (`frontend/src/index.css`), the
  top navigation bar and page tags (`App.tsx`), the chat-and-graph Playground, the Benchmark &
  Proof layout and its "Claims and test evidence" table (`frontend/src/benchmark/EvidenceTable.tsx`). The mock-ups'
  example data (questions, trace ids, confidence scores, costs, an API address) was not used: the
  pages show only the API's answers and numbers read from `bench/results/` files.

- The image and web search checks (8 Dec 2026: `bench/image_check.py`, `bench/images/`,
  `bench/image_items.jsonl`, `bench/web_check.py`, `bench/web_items.jsonl`) were written and run by
  Claude Code at my request. The invoices are made up and drawn with Pillow (already a dev
  dependency); the questions were committed before each run. The image set grew from 8 to 16 after
  a one-picture pilot showed the cost; the first 8 did not change. Spend: about $0.075 for images
  and about $0.02 for web search (Tavily on its free plan). Results reported as they came out.

- The streaming and compare measurement (8 Dec 2026: `bench/stream_check.py` and its result file)
  was written and run by Claude Code at my request. It makes no model calls and adds no
  dependency. One rule was corrected before the result was kept: calculator steps are reported
  only when they end, by design, so they are not required to send a start event.

- The second follow-up rewrite prompt, the "couldn't tell what ... refers to" label and the
  follow-up check (8 Dec 2026: `app/analyzer/prompts.py`, `app/conversation.py`, the Playground
  line, `bench/followups.jsonl`, `bench/followup_check.py`) were written by Claude Code from the
  plan I approved on 8 Dec 2026, after "what is his son's name?" came back unchanged. The 16
  conversations were written and committed before the prompt changed. Claude Code ran the check
  with my approval (about $0.002, plus about $0.003 of local tries on my own conversations). The
  result is reported as it came out: the two prompts scored the same on it.

- The third follow-up rewrite prompt and three more follow-up sets (8 Dec 2026:
  `bench/followups_long.jsonl`, `bench/followups_variation.jsonl`, `bench/followups_heldout.jsonl`)
  were written by Claude Code at my request. The long and variation sets were committed before they
  were run; the variation results showed the second prompt failing "what about ...?" follow-ups,
  the held-out set was then written and committed, and only then the third prompt. The held-out
  set is its clean test; two of its conversations share a topic (preview environments) with one
  of the prompt's examples, though not the question. The demo follow-up was picked again from
  behaviour ("How do I ask for it?", 6 of 6 local tries). Spend for these runs: about $0.03.

- A judge-style review of the project (5 Dec 2026) was run by Claude Code at my request. The two
  fixes I approved from it were written by Claude Code: the added comparisons in `results.json`
  (`bench/analyze.py --add-checks`, no new model calls), the medium-model and second-model sections
  in the UI, the corrected claims in the proof panel and README, and the badge wording ("accepted",
  "checked by a second model"). It also added the break-it row to `pitch_numbers.md`, copied by
  script from `break_it.json`. No result, prompt or threshold changed.
- The follow-up frontend audit fixes (6 Dec 2026) were written by Codex from my approved plan:
  the Overview and Playground now use the API's configured examples, URL and button submissions run
  the selected question, the receipt uses the `/trace/<id>` route, and the execution graph has a
  sized container on desktop and mobile. The break-it badge now reflects whether the corrupted answer
  was returned, and its explanation states the measured 0 of 90 result. No backend behavior,
  benchmark result, prompt or threshold changed.
- The Stitch-inspired workspace redesign (6 Dec 2026) was implemented by Codex from my approved
  plan in the existing React and Tailwind app: all pages now share the workspace sidebar and project
  header, and the page hierarchy and blue-accented palette were refined. It uses the existing API,
  trace history and benchmark results; no standalone HTML, CDN dependency, benchmark result,
  threshold or backend behavior was added or changed.
- The Stitch light-mode direction (6 Dec 2026) was applied by Codex to the existing theme tokens and
  page components: cool-gray canvas, white cards, deep-blue actions, and readable graph and chart
  surfaces. The saved theme is applied before the first paint. The existing dark palette, data, API,
  benchmark results and dependencies remain unchanged.
- The navigation and logo refinement (6 Dec 2026) was implemented by Codex from the Stitch layout:
  the header control now opens and collapses the left navigation at desktop and mobile sizes, and a
  shared route-mark SVG replaces the previous letter-like favicon and app mark. No product behavior,
  benchmark data or dependency changed.
- The Stealth-inspired restyle (7 Dec 2026) was implemented by Claude Code (model: Claude Opus 5.5)
  from my approved plan. Design reference: the Dribbble shot "AI Agent Observability Platform UI
  Design" by Yuri Gokoryan (https://dribbble.com/shots/27408472-AI-Agent-Observability-Platform-UI-Design),
  used for layout ideas only: neutral near-black surfaces, a grouped sidebar with a workspace card,
  a row of headline tiles and thin share bars. No artwork, name, logo or numbers from it were copied.
  The tiles, the tier split and the per-step cost bars read existing values from results.json and
  each trace; no benchmark result, threshold, API or dependency changed.
- The first-impression changes (7 Dec 2026) were implemented by Claude Code (model: Claude Opus 5.5)
  from my approved plan: a headline strip on the Playground read from the bundled results.json, a
  recorded run of the billing example shown before the first question (labelled, no model call,
  not saved to history), a sticky graph on the Trace page and shorter Benchmark captions. No
  benchmark result, threshold, prompt, API or dependency changed.
- The U4 refusal and masking path (6 Dec 2026) was implemented by Codex from my approved plan:
  visible regexes mask email addresses and phone-like values before routing and trace storage, while
  recognized high-risk and account-takeover requests stop before provider calls. The UI and docs
  state that detection is heuristic and no staffed human-transfer system is connected. No dependency,
  benchmark output, prompt or threshold changed.
- The U5 held-out judge question (6 Dec 2026) was implemented by Codex from my approved plan:
  a deterministic export copies only the frozen test split into the backend deployment bundle;
  the API selects a question not used by the configured demo, runs it through NeuroRoute, applies
  the existing benchmark rubric to the actual final answer, and returns only a verdict and trace
  ID. The Playground shows that verdict beside the trace. The grader was moved into the backend
  and the benchmark module re-exports it; frozen benchmark items, prompts, thresholds and results
  did not change. Unit tests use mocked provider replies; no paid API call or new dependency was
  used.

## APIs and models

| Name | Used for | Link |
|---|---|---|
| Groq | Runs tier S, tier M and the input analyzer (gpt-oss), reached through OpenRouter since 3 Dec; the Groq API directly is their backup and tier L's live-demo fallback | https://console.groq.com |
| OpenAI gpt-oss-20b and gpt-oss-120b (open weights, Apache 2.0) | Tier S and the analyzer (20b), which also rewrites a follow-up as a standalone question (added 8 Dec); tier M (120b) | https://openai.com/index/introducing-gpt-oss/ |
| OpenRouter API | One account for tier L, the Groq-hosted gpt-oss calls (pinned to Groq's servers) and the verifier's backup; its key-usage endpoint gives the measured spend that the benchmark's $6 cap checks | https://openrouter.ai |
| OpenAI GPT-6.2 Sol, via OpenRouter | Tier L: the frontier model in the fixed baseline | https://openrouter.ai/openai/gpt-6.2-sol |
| Google Gemini API: Gemini 3.8 Flash | Double-checks answers (the verifier); the same model is also reached through OpenRouter when Google's API is overloaded or rate-limited, in the live app and, since 3 Dec (approved by me), in benchmark runs. Each trace records which route answered | https://ai.google.dev/gemini-api/docs |
| BAAI bge-small-en-v1.5 (MIT), as Qdrant's quantized ONNX export, run locally | Embeds questions and handbook chunks for handbook search and for the similar-question estimate of the starting model size (M3); no API calls | https://huggingface.co/BAAI/bge-small-en-v1.5 |
| Groq speech-to-text: Whisper large-v3-turbo (OpenAI's open-weights model, served by Groq; added 8 Dec) | Turns a spoken question into text; the recording is sent as it is, before any masking | https://console.groq.com/docs/speech-to-text |
| Windows speech synthesis (System.Speech, built into Windows) | Spoke the Playground's sample question into `frontend/public/demo/spoken-question.wav` (scripts/make_demo_audio.py); no API call | https://learn.microsoft.com/dotnet/api/system.speech.synthesis |
| Tavily Search API (free Researcher plan, added 8 Dec) | Web search for a question that needs fresh information and isn't about Acme Cloud; the masked question is sent, three results come back | https://docs.tavily.com |
| European Central Bank euro reference rates | USD to INR rate for "₹ per 1,000 questions" | https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml |

## Datasets and content

| Name | Licence | Used for |
|---|---|---|
| Acme Cloud handbook, `backend/data/corpus/` (40 pages: 35 support pages, plus a blog post, careers page, customer story, press release and event page so search meets realistic noise) | Written for this project; a fictional company. AI-drafted by Claude Code on 2-3 Dec 2026, to be checked by me | Handbook search and the benchmark's source pages |
| Benchmark items, `bench/items.jsonl` (150: 135 written for this project plus 15 from GSM8K; 60 calibration, 90 test) | AI-drafted by Claude Code on 2-3 Dec 2026; gold answers approved by me on 3 Dec 2026 | The benchmark |
| GSM8K, OpenAI (15 test problems, seeded draw) | MIT, Copyright (c) 2021 OpenAI | An outside check on arithmetic in the benchmark |

## Notable libraries

| Name | Licence | Used for |
|---|---|---|
| FastAPI | MIT | The HTTP API |
| Uvicorn | BSD-3-Clause | ASGI server that runs the API |
| Pydantic and pydantic-settings | MIT | Data contracts, validation, settings from the environment |
| OpenAI Python SDK | Apache-2.0 | One client for Groq, OpenRouter and Gemini through their OpenAI-compatible APIs |
| HTTPX | BSD-3-Clause | HTTP transport under the SDK; mock transport in tests |
| PyYAML | MIT | Reading the config files |
| fastembed (Qdrant) | Apache-2.0 | Runs the embedding model on the CPU |
| ONNX Runtime | MIT | The inference engine under fastembed |
| NumPy | BSD-3-Clause | Vector maths for search |
| slowapi, with limits, Deprecated, wrapt and packaging | MIT; MIT; MIT; BSD-2-Clause; Apache-2.0 or BSD-2-Clause | Per-visitor rate limit on the public answer endpoints |
| pytest and pytest-asyncio | MIT; Apache-2.0 | Tests |
| Ruff | MIT | Lint and formatting |
| scikit-learn, with SciPy, joblib, threadpoolctl, narwhals and cloudpickle (development only) | BSD-3-Clause; BSD-3-Clause; BSD-3-Clause; BSD-3-Clause; MIT; BSD-3-Clause | Fitting and scoring the confidence model in `bench/calibrate.py` (logistic regression, grouped cross-validation, AUROC). The API never imports it |
| React | MIT | The web UI |
| Vite and @vitejs/plugin-react | MIT | UI dev server and build |
| Tailwind CSS | MIT | UI styling |
| TypeScript | Apache-2.0 | Type checking for the UI |
| Recharts, with Redux Toolkit, immer and d3 modules (bundled as victory-vendor) | MIT; MIT; MIT; ISC | The Benchmark page's charts |
| react-is | MIT | Required by Recharts |
| React Flow (@xyflow/react), with zustand and d3-zoom | MIT; MIT; ISC | The step-by-step graph replay of an answer |
| dagre (@dagrejs/dagre, with @dagrejs/graphlib) | MIT | Lays out the replay graph |
| openapi-typescript, run through npx with TypeScript 5.9 (not an installed dependency) | MIT; Apache-2.0 | Generates the UI's API types from FastAPI's OpenAPI schema (`npm run api-types`) |
| react-markdown 10.1.0, with the unified, remark and rehype packages it pulls in (81 packages: 80 MIT, 1 ISC) | MIT; ISC | Shows answers as Markdown in the Playground and the Trace page; raw HTML in an answer is dropped, never rendered |
| Geist typeface, via @fontsource-variable/geist 5.3.0 (added 5 Dec) | OFL-1.1 | The UI's font until 8 Dec; still installed, no longer loaded |
| Archivo, Lato and Source Code Pro typefaces, from Google Fonts (added 8 Dec) | OFL-1.1 | The UI's fonts since the Stitch design; each visitor's browser fetches them from fonts.googleapis.com |
