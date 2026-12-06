import Markdown from 'react-markdown'
import type { Trace } from './api.ts'
import { STOP_WORDS, modelName } from './traceGraph.ts'

/**
 * What the engineer view shows beside every answer (blueprint 6.12 and 10): the confidence badge,
 * the receipt and the "why" panel. Everything comes from the trace the API returned: the badge
 * from its confidence and double-check, the receipt from its cost and the fixed pipeline's
 * estimate, the reasons from templates the API filled with the trace's own values.
 */

/** An answer as Markdown. Raw HTML in it is dropped, never rendered (blueprint 10 and 13). */
export function Answer({ text }: { text: string }) {
  return (
    <div className="answer">
      <Markdown skipHtml>{text}</Markdown>
    </div>
  )
}

/** A number's basis, with what it means on hover (CLAUDE.md: every number is labelled). */
const BASIS_TIPS = {
  estimated: "Tokens used × the provider's list price. Not a bill: cached calls are priced as if live.",
  measured: 'Timed on this request.',
  assumed: 'Approximate from the config.',
} as const

export function Basis({ kind }: { kind: keyof typeof BASIS_TIPS }) {
  return (
    <span
      title={BASIS_TIPS[kind]}
      className="ml-1.5 inline-block cursor-help rounded-full border border-slate-300 px-1.5 align-middle text-[10px] leading-4 font-normal tracking-wide text-slate-500 uppercase dark:border-slate-700 dark:text-slate-400"
    >
      {kind}
    </span>
  )
}

export type Confidence = { kind: 'sure' | 'double-checked' | 'unsure'; tip: string }

/** "Accepted", "checked by a second model" or "unsure", and the numbers behind it. "Accepted"
 * means the score passed the bar, which for some models is low, so the badge shows both. */
export function confidenceOf(trace: Trace): Confidence {
  const round = trace.rounds[trace.answer_round]
  const p = trace.confidence
  const tau = round?.threshold
  const score =
    p === null
      ? 'no confidence score'
      : `confidence ${p.toFixed(2)}${tau === null || tau === undefined ? '' : `, needs ${tau.toFixed(2)}`}`
  if (trace.low_confidence) {
    // The stop reason is on the last round; the answer may come from an earlier, surer one.
    const reason = trace.rounds[trace.rounds.length - 1]?.stop_reason
    const stop = reason ? `Stopped at the ${STOP_WORDS[reason]}. ` : ''
    return { kind: 'unsure', tip: `${stop}Not confident enough (p̂ below τ): ${score}.` }
  }
  const check = round?.nodes.find((n) => n.type === 'verify' && n.status === 'ok' && n.verdict)
  if (check?.verdict?.verdict === 'correct') {
    const by = modelName(check.model)
    return {
      kind: 'double-checked',
      tip: `A model from another family (the verifier, ${by}) checked it: correct. Calibrated ${score}.`,
    }
  }
  return { kind: 'sure', tip: `Calibrated ${score} (p̂ at or above τ).` }
}

const BADGE = {
  sure: { text: 'Accepted', box: 'border-emerald-600/40 text-emerald-800 dark:text-emerald-300' },
  'double-checked': {
    text: 'Checked by a second model',
    box: 'border-emerald-600/40 bg-emerald-50 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300',
  },
  unsure: {
    text: 'Unsure',
    box: 'border-amber-500/60 bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-200',
  },
} as const

export function ConfidenceBadge({ trace }: { trace: Trace }) {
  const confidence = confidenceOf(trace)
  const view = BADGE[confidence.kind]
  const bar = trace.rounds[trace.answer_round]?.threshold
  const score =
    trace.confidence === null || bar === null || bar === undefined
      ? ''
      : `: scored ${Math.round(trace.confidence * 100)}%, bar ${Math.round(bar * 100)}%`
  return (
    <span
      title={confidence.tip}
      className={`inline-flex cursor-help items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-sm font-medium ${view.box}`}
    >
      <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true" className="shrink-0">
        {confidence.kind === 'unsure' ? (
          <path d="M8 1.5 15 14H1L8 1.5Zm0 4.5v4m0 2v.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
        ) : confidence.kind === 'double-checked' ? (
          <path d="m2.5 8.5 3 3 8-8M2.5 4.5l1.5 1.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        ) : (
          <path d="m3 8.5 3 3 7-7" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        )}
      </svg>
      {view.text}
      {score}
    </span>
  )
}

/** "Recorded run": the answer is an example's earlier real run, replayed (blueprint 17, moment 7). */
export function RecordedTag({ when }: { when?: string }) {
  const date = when ? new Date(when).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : null
  return (
    <span
      title={
        'A real earlier run of this example question, replayed because the live service could not ' +
        'answer just now (or the demo is rehearsing its fallback).'
      }
      className="inline-flex cursor-help items-center rounded-full border border-slate-400 border-dashed px-2 py-0.5 text-xs text-slate-600 dark:border-slate-500 dark:text-slate-300"
    >
      Recorded run{date ? `, ${date}` : ''}
    </span>
  )
}

function usd(value: number): string {
  return `$${value.toFixed(value < 0.01 ? 5 : 4)}`
}

function inr(value: number): string {
  return `₹${value.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

/** The receipt: this answer's cost beside what Priya's current pipeline would have paid. */
export function ReceiptCard({ trace }: { trace: Trace }) {
  const receipt = trace.receipt
  if (!receipt) return null
  const saved = receipt.saved_pct
  return (
    <section aria-labelledby={`receipt-${trace.id}`} className="receipt-card overflow-hidden rounded-xl border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-950/45">
      <div className="flex items-center justify-between gap-3">
        <h3 id={`receipt-${trace.id}`} className="text-sm font-semibold tracking-tight">Your receipt</h3>
        <span className="rounded-full border border-slate-300 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-slate-500 dark:border-slate-700 dark:text-slate-400">Per request</span>
      </div>
      <table className="mt-2 w-full text-sm">
        <thead className="sr-only">
          <tr>
            <th scope="col">Setup</th>
            <th scope="col">This answer</th>
            <th scope="col">Per 1,000 questions like this</th>
          </tr>
        </thead>
        <tbody className="tabular-nums">
          <tr className="border-b border-slate-200/80 dark:border-slate-800/80">
            <th scope="row" className="py-1 pr-3 text-left font-normal text-slate-600 dark:text-slate-300">
              NeuroRoute
            </th>
            <td className="py-2 pr-3 text-right text-base font-semibold tracking-tight text-accent">{usd(receipt.cost_usd)}</td>
            <td className="py-2 text-right font-medium">
              {inr(receipt.inr_per_1k)}
              <span className="text-slate-500 dark:text-slate-400"> per 1,000</span>
            </td>
          </tr>
          <tr>
            <th scope="row" className="py-1 pr-3 text-left font-normal text-slate-600 dark:text-slate-300">
              <span title="Fixed pipeline (Fixed-L+RAG): one big-model call with the same handbook passages, at its median answer length">
                Large model + handbook
              </span>
              <span className="block text-xs text-slate-500 dark:text-slate-400">Priya's pipeline today</span>
            </th>
            <td className="py-2 pr-3 text-right align-top">{usd(receipt.fixed_cost_usd)}</td>
            <td className="py-2 text-right align-top">
              {inr(receipt.fixed_inr_per_1k)}
              <span className="text-slate-500 dark:text-slate-400"> per 1,000</span>
            </td>
          </tr>
        </tbody>
      </table>
      <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
        <span className="rounded-full border border-emerald-600/25 bg-emerald-50 px-2.5 py-1 dark:bg-emerald-950/50">
          {saved >= 0 ? (
            <>
              Saved <strong className="tabular-nums">{saved.toFixed(0)}%</strong>
            </>
          ) : (
            <>
              Cost <strong className="tabular-nums">{Math.abs(saved).toFixed(0)}%</strong> more
            </>
          )}
          <Basis kind={receipt.basis === 'measured' ? 'measured' : 'estimated'} />
        </span>
        <span className="text-slate-600 dark:text-slate-300">
          Took <span className="tabular-nums">{(trace.totals.latency_ms / 1000).toFixed(1)} s</span>
          <Basis kind="measured" />
        </span>
      </p>
    </section>
  )
}

/** Chunk ids cited in square brackets: [c17] or [c3, c9]. */
function citedIds(text: string): Set<string> {
  const ids = new Set<string>()
  for (const group of text.matchAll(/\[([^\]]*)\]/g)) {
    for (const id of group[1].matchAll(/\bc\d+\b/g)) ids.add(id[0])
  }
  return ids
}

/** Why NeuroRoute did what it did: the API's plain-language reasons, and the handbook passages the
 * answer cites. */
export function WhyPanel({ trace }: { trace: Trace }) {
  const reasons = trace.receipt?.reasons ?? []
  const chunks = new Map(
    trace.rounds.flatMap((r) => r.nodes.flatMap((n) => (n.chunks ?? []).map((c) => [c.id, c] as const))),
  )
  const cited = [...citedIds(trace.answer)].filter((id) => chunks.has(id))
  if (reasons.length === 0 && cited.length === 0) return null
  return (
    <section aria-labelledby={`why-${trace.id}`} className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
      <h3 id={`why-${trace.id}`} className="text-sm font-semibold">
        Why
      </h3>
      <ul className="mt-1.5 space-y-1 text-sm text-slate-700 dark:text-slate-200">
        {reasons.map((reason) => (
          <li key={reason} className="flex gap-2">
            <span aria-hidden="true" className="text-slate-400">
              •
            </span>
            {reason}
          </li>
        ))}
      </ul>
      {cited.length > 0 && (
        <>
          <h4 className="mt-3 text-xs font-medium text-slate-500 uppercase dark:text-slate-400">Handbook passages cited</h4>
          <ul className="mt-1 space-y-0.5 text-sm">
            {cited.map((id) => {
              const chunk = chunks.get(id)!
              return (
                <li key={id} title={`Similarity to the question: ${chunk.score.toFixed(2)} (measured)`}>
                  <code className="text-xs text-slate-500 dark:text-slate-400">[{id}]</code> {chunk.heading}
                </li>
              )
            })}
          </ul>
        </>
      )}
    </section>
  )
}
