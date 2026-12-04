# Raw benchmark logs

- `<run>.jsonl`: one line per question: its grade, FINAL line, tokens, cost and full trace. The
  fixed runs (`fixed_*`) cover all 150 questions; the NeuroRoute runs (`neuroroute_cost`,
  `neuroroute_balanced`, `neuroroute_quality`, 4 Dec) cover the 90 test questions and also log
  each round's grade, p̂, threshold and decision.
- `calibration_walks.jsonl`: the calibration split's walks up the whole escalation ladder, which
  the confidence model was fitted on (`bench/calibrate.py`).
- `calls.jsonl`: every model response those traces used (request, response, tokens, latency), so
  `make bench` replays every run without an API key; live calls are refused.

Every benchmark number is measured from these files by `bench/run.py` and `bench/analyze.py`.
Nothing here is edited by hand.

## Note on the tier L logs (3 Dec 2026)

`fixed_L_rag.jsonl` and `fixed_L_plain.jsonl` were rewritten from the response cache by an earlier
version of `bench/run.py replay --write`, while re-grading after the numeric grader fix. In them:

- the answers, grades, tokens and costs are the live run's, including `new_cost_usd`, which is
  what the live run spent;
- the trace ids, timestamps (`logged_at`, `created_at`), node timings and `cached` flags come from
  that replay, not from the live run.

The live run's latency for each model call is in `calls.jsonl` (`latency_ms`). `--write` now
changes only `correct` and `grade`, so this cannot happen again.

## Note on calls that got HTTP 400 (4 Dec 2026)

Sometimes Groq rejects a model's answer with HTTP 400 ("Tool choice is none, but model called a
tool"): the model emitted a tool call it wasn't offered. The benchmark grades that as the model's
failure (blueprint 16), and NeuroRoute escalates. A failed call has no response, so it is not in
`calls.jsonl`, and a replay can't call the provider. `bench/run.py replay` therefore:

- reads its refused call at such a node as the same 400 and compares the final answers as usual;
- reports, as an explained difference that is not counted, an item where the same request got a
  400 in the logged run but an answer in another run. The cache keeps only the answer, so the
  replay answers where the logged run could not. On 4 Dec this is one item:
  `neuroroute_balanced` cpx-003, whose first small-model call got the 400 there but was answered
  in `neuroroute_quality`.

The logs keep the answers the runs gave; these notes change no number.
