import { lazy, Suspense, useEffect, useMemo, useState, type ReactNode } from 'react'
import { fetchTrace, type NodeRecord, type RoundRecord, type Trace } from './api.ts'
import { Answer, Basis, ConfidenceBadge, ReceiptCard, RecordedTag, WhyPanel } from './Explain.tsx'
import { BreakItResult } from './BreakIt.tsx'
import { FullReceipt } from './Receipt.tsx'
import { StageList } from './Stages.tsx'
import { MOVE_WORDS, STATUS_WORDS, buildGraph, modelName, type StepData } from './traceGraph.ts'

// The Trace page, /trace/<id> (blueprint section 10): one answer's whole graph, and an inspector
// for any step: its model, tokens, cost, time, what it found, and the confidence signals of its
// round. Everything shown is in the trace the API saved.

const GraphReplay = lazy(() =>
  import('./GraphReplay.tsx').then((mod) => ({
    default: mod.default,
  })),
)

// The confidence model's 14 inputs (backend/app/confidence/signals.py), plain words first. The
// signal's own name and raw value are in the tooltips.
const SIGNAL_WORDS: Record<string, string> = {
  prior: 'Similar past questions went right at this model size',
  verify: 'Second-model verdict',
  verify_ran: 'Second-model check ran',
  agree: 'Matches another answer',
  agree_ran: 'Another answer to compare with',
  support: "Share of the answer's facts found in its sources",
  support_ran: 'Sources were checked',
  tool_ok: 'Calculator succeeded and matches the answer',
  tool_ran: 'Calculator used',
  format_ok: 'A clear final answer, not a refusal',
  tier_M: 'Medium model',
  tier_L: 'Large model',
  effort_high: 'Thought harder',
  depth: 'How much reasoning the question needs',
}

// A check's value is 0 when it did not run, which would read as a failed check: say "not run".
const RAN_FLAG: Record<string, string> = {
  verify: 'verify_ran',
  agree: 'agree_ran',
  support: 'support_ran',
  tool_ok: 'tool_ran',
}
const YES_NO = new Set([
  'verify_ran',
  'agree',
  'agree_ran',
  'support_ran',
  'tool_ok',
  'tool_ran',
  'format_ok',
  'tier_M',
  'tier_L',
  'effort_high',
])

/** A signal in words: signals.py scores verdicts 1 / 0.5 / 0, stores depth / 5, and flags as 0 or 1. */
function signalValue(name: string, value: number, signals: Record<string, number>): string {
  const flag = RAN_FLAG[name]
  if (flag && signals[flag] === 0) return 'not run'
  if (name === 'verify') return value === 1 ? 'correct' : value === 0 ? 'incorrect' : 'unsure'
  if (name === 'depth') return `${Math.round(value * 5)} of 5`
  if (YES_NO.has(name)) return value >= 0.5 ? 'yes' : 'no'
  return value.toFixed(2)
}

const STATUS_TEXT: Record<NodeRecord['status'], string> = {
  ok: 'Done',
  error: 'Failed',
  timeout: 'Timed out',
  skipped_budget: 'Skipped: over the budget',
}

const DECISION_WORDS: Record<NonNullable<RoundRecord['decision']>, string> = {
  accept: 'Passed the bar: answered',
  escalate: 'Below the bar: tried the next step',
  stop: 'Stopped and flagged unsure',
}

type View = { kind: 'loading' } | { kind: 'ok'; trace: Trace } | { kind: 'error'; reason: string }

export default function TracePage({ id }: { id: string }) {
  const [view, setView] = useState<View>({ kind: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    fetchTrace(id, controller.signal)
      .then((trace) => setView({ kind: 'ok', trace }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setView({ kind: 'error', reason: error instanceof Error ? error.message : 'unknown error' })
      })
    return () => controller.abort()
  }, [id])

  if (view.kind === 'loading') return <p className="text-sm text-slate-500">Loading trace {id}…</p>
  if (view.kind === 'error') {
    return (
      <div className="space-y-2 text-sm">
        <p className="text-rose-600 dark:text-rose-400">
          Could not load trace {id} ({view.reason}).
        </p>
        <p className="text-slate-600 dark:text-slate-300">
          Live traces last until the server restarts. Ask the question again in the{' '}
          <a href="/playground" className="underline underline-offset-2">
            Playground
          </a>
          .
        </p>
      </div>
    )
  }
  return <TraceView trace={view.trace} />
}

function TraceView({ trace }: { trace: Trace }) {
  const graph = useMemo(() => buildGraph(trace), [trace])
  const steps = useMemo(
    () => [...graph.nodes].sort((a, b) => a.data.record.t_start_ms - b.data.record.t_start_ms),
    [graph],
  )
  const answering = trace.rounds[trace.answer_round]?.nodes.find((n) => n.type === 'generate')
  const [selectedId, setSelectedId] = useState<string | null>(answering?.id ?? steps[0]?.id ?? null)
  const selected = steps.find((s) => s.id === selectedId)?.data ?? null

  if (trace.handoff) {
    return (
      <section className="mx-auto max-w-3xl space-y-4 rounded-xl border border-amber-500/30 bg-amber-500/5 p-6">
        <a href="/playground" className="text-sm text-accent underline underline-offset-2">Back to the Playground</a>
        <h2 className="text-xl font-semibold">Stopped — contact a person</h2>
        <p className="text-sm text-slate-300">{trace.handoff_reason}. No model was called. This demo does not connect to a staffed human-transfer system.</p>
        <p className="break-words text-sm text-slate-400">Request: {trace.query}</p>
        <p className="font-mono text-xs text-slate-500">Trace {trace.id} · no model call or provider cost · {trace.pii_masked} values masked (measured from trace)</p>
      </section>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      <section aria-labelledby="trace-title" className="space-y-3">
        <p className="text-sm">
          <a href="/playground" className="underline underline-offset-2">
            Back to the Playground
          </a>
        </p>
        <h2 id="trace-title" className="text-xl font-semibold">
          One answer, step by step
        </h2>
        <p className="flex flex-wrap items-center gap-2 text-sm text-slate-600 dark:text-slate-300">
          <ConfidenceBadge trace={trace} />
          <span title={`preference: ${trace.preference}`}>{PREFERENCE_WORDS[trace.preference]}</span>
          <span>· {new Date(trace.created_at).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}</span>
          <code className="text-xs text-slate-500 dark:text-slate-400">trace {trace.id}</code>
          {trace.recorded && <RecordedTag />}
        </p>
      </section>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="space-y-3">
          <p className="flex justify-end">
            <span className="max-w-[85%] rounded-2xl border border-accent/30 bg-accent/10 px-4 py-2 break-words whitespace-pre-wrap">
              {trace.query}
            </span>
          </p>
          <div className="max-w-[85%] rounded-2xl bg-slate-100 px-4 py-2 dark:bg-slate-800">
            <Answer text={trace.answer} />
          </div>
          <BreakItResult trace={trace} />
          <FullReceipt trace={trace} open />
        </div>
        <div className="space-y-3">
          <ReceiptCard trace={trace} />
          <WhyPanel trace={trace} />
          <StageList trace={trace} />
        </div>
      </div>

      <section aria-labelledby="graph-title" className="rounded-xl border border-slate-200 dark:border-slate-800">
        <h3 id="graph-title" className="px-4 pt-3 font-semibold">
          The steps it ran
        </h3>
        <p className="px-4 text-xs text-slate-500 dark:text-slate-400">
          One column per round, run in order (execution). Each round ends in its confidence check; a
          dashed arrow is a step up the ladder (escalation). Click a step to inspect it.
        </p>
        <div className="flex h-[26rem] flex-col">
          <Suspense fallback={<p className="px-4 py-2 text-sm text-slate-500">Loading the graph…</p>}>
            <GraphReplay key={trace.id} trace={trace} selectedId={selectedId} onNodeClick={setSelectedId} />
          </Suspense>
        </div>
      </section>

      <div className="grid gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
        <nav aria-label="Steps, in the order they started" className="rounded-xl border border-slate-200 p-2 dark:border-slate-800">
          <ol className="space-y-0.5 text-sm">
            {steps.map((step) => (
              <li key={step.id}>
                <button
                  type="button"
                  aria-current={step.id === selectedId ? 'true' : undefined}
                  onClick={() => setSelectedId(step.id)}
                  className="w-full rounded-md px-2 py-1 text-left hover:bg-slate-100 aria-[current=true]:bg-slate-900 aria-[current=true]:text-white dark:hover:bg-slate-800 dark:aria-[current=true]:bg-white dark:aria-[current=true]:text-slate-900"
                >
                  <span className="block truncate">
                    {step.data.title}
                    {STATUS_WORDS[step.data.record.status]}
                  </span>
                  <span className="block text-xs opacity-70">
                    round {step.data.record.round + 1} · {(step.data.record.t_start_ms / 1000).toFixed(2)} s
                  </span>
                </button>
              </li>
            ))}
          </ol>
        </nav>
        {selected && <Inspector step={selected} round={trace.rounds[selected.record.round]} />}
      </div>
    </div>
  )
}

const PREFERENCE_WORDS: Record<Trace['preference'], string> = {
  cost: 'Lowest cost',
  balanced: 'Balanced',
  quality: 'Best quality',
}

function Row({ name, tip, children }: { name: string; tip?: string; children: ReactNode }) {
  return (
    <tr className="border-t border-slate-100 first:border-t-0 dark:border-slate-800">
      <th scope="row" className="py-1.5 pr-4 text-left align-top font-normal text-slate-500 sm:whitespace-nowrap dark:text-slate-400">
        {tip ? (
          <span title={tip} className="cursor-help">
            {name}
          </span>
        ) : (
          name
        )}
      </th>
      <td className="py-1.5 align-top">{children}</td>
    </tr>
  )
}

/** Everything the trace records about one step, then the confidence check of its round. */
function Inspector({ step, round }: { step: StepData; round: RoundRecord | undefined }) {
  const r: NodeRecord = step.record
  const took = (r.t_end_ms - r.t_start_ms) / 1000
  return (
    <section aria-labelledby="inspector-title" className="min-w-0 space-y-4 rounded-xl border border-slate-200 p-4 dark:border-slate-800">
      <div>
        <h3 id="inspector-title" className="font-semibold">
          {step.title}
          {STATUS_WORDS[r.status]}
        </h3>
        <p className="text-sm text-slate-500 dark:text-slate-400">{step.detail}</p>
      </div>
      <table className="w-full text-sm">
        <tbody className="tabular-nums">
          <Row name="Step" tip="Node id and type in the trace">
            <code className="text-xs">{r.id}</code> · {r.type}
          </Row>
          <Row name="Status">
            <span title={`status: ${r.status}`} className="cursor-help">
              {STATUS_TEXT[r.status]}
            </span>
          </Row>
          {r.error && <Row name="Error">{r.error}</Row>}
          {r.model && (
            <Row name="Model">
              {modelName(r.model)}
              <span className="text-slate-500 dark:text-slate-400"> ({r.model})</span>
              {r.fallback_from && <span className="block text-xs">fallback: {r.fallback_from} failed first</span>}
            </Row>
          )}
          <Row name="Time">
            {took.toFixed(2)} s, starting {(r.t_start_ms / 1000).toFixed(2)} s into the request
            <Basis kind="measured" />
          </Row>
          {r.model_calls > 0 && (
            <>
              <Row name="Tokens" tip="Output tokens include hidden reasoning">
                {r.tokens_in.toLocaleString()} in, {r.tokens_out.toLocaleString()} out
                {r.reasoning_tokens > 0 && ` (${r.reasoning_tokens.toLocaleString()} reasoning)`}
                {r.usage_estimated && ' (counted from text length: the provider sent no usage)'}
              </Row>
              <Row name="Model calls">
                {r.model_calls}
                {r.cached && ' (from the response cache)'}
              </Row>
              <Row name="Cost">
                ${r.cost_usd.toFixed(6)}
                <Basis kind="estimated" />
              </Row>
            </>
          )}
          {r.summary && !r.verdict && <Row name="Found">{r.summary}</Row>}
          {r.final && !(r.summary ?? '').includes(r.final) && <Row name="Final line">{r.final}</Row>}
          {r.output && <Row name="Calculator gave">{r.output}</Row>}
          {r.verdict && (
            <Row name="Verdict" tip="The verifier's JSON reply">
              {r.verdict.verdict}
              {r.verdict.supported !== null && r.verdict.supported !== undefined &&
                `; backed by the sources: ${r.verdict.supported ? 'yes' : 'no'}`}
              {r.verdict.issue && <span className="block text-slate-600 dark:text-slate-300">{r.verdict.issue}</span>}
            </Row>
          )}
          {r.chunks && r.chunks.length > 0 && (
            <Row name="Passages">
              <ul className="space-y-0.5">
                {r.chunks.map((c) => (
                  <li key={c.id}>
                    <code className="text-xs text-slate-500 dark:text-slate-400">[{c.id}]</code> {c.heading}{' '}
                    <span className="text-xs text-slate-500 dark:text-slate-400" title="Similarity to the question (measured)">
                      {c.score.toFixed(2)}
                    </span>
                  </li>
                ))}
              </ul>
            </Row>
          )}
        </tbody>
      </table>
      {round && <RoundCheck round={round} />}
    </section>
  )
}

/** The confidence check at the end of a round: the decision, p̂ against τ, and the signals. */
function RoundCheck({ round }: { round: RoundRecord }) {
  const signals = Object.entries(round.signals)
  return (
    <div className="border-t border-slate-200 pt-3 dark:border-slate-800">
      <h4 className="text-sm font-semibold">
        Round {round.plan.round + 1}
        {round.plan.move && <span className="font-normal"> · {MOVE_WORDS[round.plan.move]}</span>}
      </h4>
      <p className="text-sm text-slate-600 dark:text-slate-300">{round.plan.reason}</p>
      {round.decision && (
        <p className="mt-1 text-sm">
          {DECISION_WORDS[round.decision]}
          {round.p_correct !== null && (
            <span title="p̂ from the calibrated confidence model; τ is what this model size needs at this preference">
              {' '}
              (confidence {round.p_correct.toFixed(2)}
              {round.threshold !== null && round.threshold !== undefined && `, needs ${round.threshold.toFixed(2)}`})
            </span>
          )}
        </p>
      )}
      {signals.length > 0 && (
        <table className="mt-2 w-full text-sm">
          <caption className="text-left text-xs font-medium text-slate-500 uppercase dark:text-slate-400">
            What the confidence model read
          </caption>
          <tbody className="tabular-nums">
            {signals.map(([name, value]) => (
              <Row key={name} name={SIGNAL_WORDS[name] ?? name} tip={name}>
                <span title={`${name} = ${value}`} className="cursor-help">
                  {signalValue(name, value, round.signals)}
                </span>
              </Row>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
