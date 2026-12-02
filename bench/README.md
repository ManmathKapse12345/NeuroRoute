# Benchmark data

`items.jsonl` holds the benchmark questions, one JSON object per line, shaped like the questions a
SaaS support assistant receives (blueprint section 9). Milestone 1 has the first 40 items; the
harness that runs them (`run.py`, graders, analysis) arrives in milestone 2.

| Field | Meaning |
|---|---|
| `id` | `easy-…`, `mod-…` (moderate), `cpx-…` (complex), `cpx-gsm-NNNN` (GSM8K test line NNNN) |
| `split` | `calibration` or `test`, assigned by `make_splits.py`, never by hand |
| `category` | `easy`, `moderate` or `complex` |
| `query` | the customer's question |
| `grader` | `numeric`, `exact_norm`, `key_facts` or `constraint` (all read the answer's FINAL line) |
| `gold` | the expected answer; for `constraint` items, a description of a good answer |
| `key_facts` | for `key_facts`: every fact must appear in the FINAL line |
| `aliases` | for `exact_norm`: other accepted answers |
| `constraints` | for `constraint`: `max_words`, `must_include`, `must_include_any`, `must_not_include` |
| `working` | for `numeric` items written by us: the arithmetic behind the gold answer |
| `source`, `extra_sources` | the handbook pages under `backend/data/` that answer it, or `gsm8k:test:N` |

Every gold answer must be checked by a person before the benchmark runs.

- `make_splits.py` gives each new item a split (seed 7, 40% calibration per category), keeps existing
  splits, and writes `splits.json` with a hash of `items.jsonl`.
- `import_gsm8k.py` adds GSM8K test problems (MIT licence) by a seeded draw, as an outside check on
  arithmetic.
- `backend/tests/test_dataset.py` checks the format, the splits, and that every key fact appears in
  the page it cites.

## Sources and licences

- Items other than `cpx-gsm-*` and the Acme Cloud handbook in `backend/data/corpus/` were written
  for this project with AI help (Claude Code) and describe a fictional company.
- `cpx-gsm-*` items are from GSM8K, Copyright (c) 2021 OpenAI, MIT licence:
  https://github.com/openai/grade-school-math. Drawn from `test.jsonl` (1,319 problems, sha256
  `3730d312f6e3440559ace48831e51066acaca737f6eabec99bccb9e4b3c39d14`) with seed 7.
