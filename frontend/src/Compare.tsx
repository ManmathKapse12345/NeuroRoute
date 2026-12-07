import type { Trace } from './api.ts'
import { Answer, Basis } from './Explain.tsx'
import { pct, seconds } from './results.ts'
import { Panel } from './ui.tsx'

/**
 * Side by side (added 7 Dec): the same question answered by NeuroRoute and by the large model +
 * handbook on every question, which is Priya's pipeline today. Both columns are read from the two
 * saved traces as the API returned them; nothing here is computed beyond one ratio. Live answers are
 * not graded, so the card never says which answer is right: the reader judges.
 */

export type FixedView =
  | { kind: 'off' }
  | { kind: 'loading' }
  | { kind: 'ok'; trace: Trace }
  | { kind: 'error'; reason: string }

const TIER_WORDS: Record<string, string> = { S: 'Small model', M: 'Medium model', L: 'Large model' }

function usd(value: number): string {
  return `$${value.toFixed(5)}`
}

export function CompareCard({ mine, fixed }: { mine: Trace | null; fixed: FixedView }) {
  if (fixed.kind === 'off') return null
  const other = fixed.kind === 'ok' ? fixed.trace : null
  const both = mine && other && !mine.handoff && !other.handoff
  const saved = both && other.totals.cost_usd > 0 ? 1 - mine.totals.cost_usd / other.totals.cost_usd : null
  return (
    <Panel id="compare" title="Side by side with today's pipeline" note="The same question, asked both ways. You judge which answer is right: live answers aren't graded.">
      {both && saved !== null && (
        <p className="mb-4 text-sm text-slate-300">
          On this question NeuroRoute cost <strong className="text-slate-100">{pct(Math.abs(saved), 0)} {saved >= 0 ? 'less' : 'more'}</strong> <Basis kind="estimated" />
          {' '}and took {seconds(mine.totals.latency_ms)} against {seconds(other.totals.latency_ms)} <Basis kind="measured" />.
          {' '}One question says little on its own; the benchmark has the 90-question comparison.
        </p>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        <Column title="NeuroRoute" trace={mine} loading={!mine} />
        <Column
          title="Large model + handbook (today)"
          trace={other}
          loading={fixed.kind === 'loading'}
          error={fixed.kind === 'error' ? fixed.reason : null}
        />
      </div>
      {both && mine.receipt && (
        <p className="mt-4 text-xs text-slate-400">
          NeuroRoute's receipt estimated the large model + handbook at {usd(mine.receipt.fixed_cost_usd)} for this question; asked for real, it cost {usd(other.totals.cost_usd)}. <Basis kind="estimated" />
        </p>
      )}
      {mine?.recorded && other && (
        <p className="mt-2 text-xs text-slate-400">NeuroRoute's side is this example's recorded run; the other side ran now.</p>
      )}
    </Panel>
  )
}

function Column({ title, trace, loading, error = null }: { title: string; trace: Trace | null; loading: boolean; error?: string | null }) {
  const cached = trace ? trace.rounds.some((r) => r.nodes.some((n) => n.cached)) : false
  return (
    <section aria-label={title} className="flex min-w-0 flex-col rounded-xl border border-slate-800 p-4">
      <h3 className="text-sm font-semibold text-slate-100">{title}</h3>
      {error ? (
        <p role="alert" className="mt-2 text-sm text-rose-600 dark:text-rose-300">Could not ask it ({error}).</p>
      ) : loading || !trace ? (
        <p className="mt-2 text-sm text-slate-400">Asking…</p>
      ) : (
        <>
          <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs text-slate-400 2xl:grid-cols-4">
            <div><dt>Answered by</dt><dd className="text-slate-200">{trace.handoff ? 'A person' : TIER_WORDS[trace.rounds[trace.answer_round ?? 0]?.plan.tier ?? ''] ?? 'n/a'}</dd></div>
            <div><dt>Cost</dt><dd className="tabular-nums text-slate-200">{usd(trace.totals.cost_usd)} <Basis kind="estimated" /></dd></div>
            <div><dt>Time</dt><dd className="tabular-nums text-slate-200">{seconds(trace.totals.latency_ms)} <Basis kind="measured" /></dd></div>
            <div><dt>Model calls</dt><dd className="tabular-nums text-slate-200">{trace.totals.model_calls}</dd></div>
          </dl>
          {cached && <p className="mt-2 text-xs text-slate-500">Asked before, so answered from the cache: cost and time are the first run's.</p>}
          <div className="mt-3 max-h-80 overflow-y-auto text-sm"><Answer text={trace.answer} /></div>
          <a href={`/trace/${encodeURIComponent(trace.id)}`} className="mt-3 text-xs text-accent underline underline-offset-4">See how it ran</a>
        </>
      )}
    </section>
  )
}
