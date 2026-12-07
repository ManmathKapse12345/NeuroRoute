import { useEffect, useState } from 'react'
import { fetchMetrics, fetchRecentRuns, type ActivityMetrics, type ActivityRow } from './api.ts'
import { readHistory } from './history.ts'
import { inr, pct, seconds } from './results.ts'
import { PageHeading, Panel, StatTile, Tag } from './ui.tsx'

/**
 * Activity (blueprint 10, a Should; added 7 Dec): totals over the live answers this API has saved,
 * and a feed of its newest runs. Every number is read from GET /v1/metrics and GET /v1/traces as
 * the API returned it. The feed has no question text: the page fills it in only for runs this
 * browser made, from the receipts it keeps (history.ts).
 */

const TIPS = {
  measured: 'Counted or timed from these runs.',
  estimated: "Tokens used × the provider's list price; the fixed pipeline's cost is each receipt's estimate for the same question.",
} as const

function Label({ kind }: { kind: keyof typeof TIPS }) {
  return <span className="ml-1.5 align-middle"><Tag tip={TIPS[kind]}>{kind}</Tag></span>
}

const TIERS = [
  { tier: 'S', word: 'Small', color: 'var(--tier-s)' },
  { tier: 'M', word: 'Medium', color: 'var(--tier-m)' },
  { tier: 'L', word: 'Large', color: 'var(--tier-l)' },
] as const

type View = { kind: 'loading' } | { kind: 'ok'; metrics: ActivityMetrics; runs: ActivityRow[] } | { kind: 'error'; reason: string }

export default function ActivityPage() {
  const [view, setView] = useState<View>({ kind: 'loading' })
  const [tick, setTick] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([fetchMetrics(controller.signal), fetchRecentRuns(controller.signal)])
      .then(([metrics, runs]) => setView({ kind: 'ok', metrics, runs }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setView({ kind: 'error', reason: error instanceof Error ? error.message : 'unknown error' })
      })
    return () => controller.abort()
  }, [tick])

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <PageHeading title="Activity">
          What NeuroRoute has done on this server: questions answered, what they cost against the fixed pipeline, and its newest runs.
        </PageHeading>
        <button type="button" className="btn-quiet" onClick={() => setTick((n) => n + 1)}>Refresh</button>
      </div>
      {view.kind === 'loading' && <p className="text-sm text-slate-400">Loading…</p>}
      {view.kind === 'error' && <p role="alert" className="panel text-sm text-rose-600 dark:text-rose-300">Could not load activity ({view.reason}). The API may be waking up; try Refresh.</p>}
      {view.kind === 'ok' && <Body metrics={view.metrics} runs={view.runs} />}
    </div>
  )
}

function Body({ metrics: m, runs }: { metrics: ActivityMetrics; runs: ActivityRow[] }) {
  const since = m.first_at ? new Date(m.first_at).toLocaleString() : null
  const saved = m.saved_pct
  return (
    <>
      <p className="text-sm text-slate-400">
        {since ? <>Since {since}. </> : <>No live answers yet. </>}
        The server's storage is cleared on every deploy, so these totals start again then. Recorded replays ({m.recorded_replays}), break-it runs ({m.break_it_runs}) and the large-model runs of side-by-side compares ({m.fixed_runs}) are left out of them.
      </p>

      <section aria-label="Totals" className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile label="Questions" value={m.questions.toLocaleString()} tag={<Label kind="measured" />} foot={`${m.answered} answered · ${m.handoffs} sent to a person`} />
        <StatTile
          label="Spent, against the fixed pipeline"
          value={saved === null || saved === undefined ? 'n/a' : `${pct(Math.abs(saved), 0)} ${saved >= 0 ? 'less' : 'more'}`}
          tag={<Label kind="estimated" />}
          foot={m.inr_per_1k === null || m.inr_per_1k === undefined ? 'Nothing priced yet' : `${inr(m.inr_per_1k)} vs ${inr(m.fixed_inr_per_1k)} per 1,000 questions (large model + handbook)`}
        />
        <StatTile label="Stepped up when unsure" value={m.answered ? pct(m.stepped_up / m.answered, 0) : 'n/a'} tag={<Label kind="measured" />} foot={`${m.stepped_up} of ${m.answered} answers · ${m.unsure} returned unsure`} />
        <StatTile label="Response time" value={seconds(m.latency_p50_ms)} tag={<Label kind="measured" />} foot={`typical · slowest 1 in 20: ${seconds(m.latency_p95_ms)}`} />
      </section>

      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
        <Panel id="activity-tiers" title="Final answer by model size" note={`${m.answered} answers`}>
          <TierBar mix={m.tier_mix} total={m.answered} />
          <p className="mt-4 text-sm text-slate-400">
            Contact details masked before any model call: <strong className="text-slate-200">{m.pii_masked}</strong><Label kind="measured" />
          </p>
        </Panel>
        <Panel id="activity-feed" title="Recent activity" note="Newest first. Question text shows only for runs made in this browser.">
          <Feed runs={runs} />
        </Panel>
      </div>
    </>
  )
}

function TierBar({ mix, total }: { mix: ActivityMetrics['tier_mix']; total: number }) {
  return (
    <>
      <div className="flex h-2 overflow-hidden rounded-full bg-slate-800" aria-hidden="true">
        {TIERS.map(({ tier, color }) => <span key={tier} style={{ width: total ? `${((mix[tier] ?? 0) / total) * 100}%` : 0, background: color }} />)}
      </div>
      <ul className="mt-3 space-y-1.5 text-sm">
        {TIERS.map(({ tier, word, color }) => <li key={tier} className="flex items-center gap-2">
          <span aria-hidden="true" className="size-2 rounded-full" style={{ background: color }} />{word}
          <span className="ml-auto tabular-nums text-slate-400">{mix[tier] ?? 0} · {total ? pct((mix[tier] ?? 0) / total, 0) : 'n/a'}</span>
        </li>)}
      </ul>
      <p className="mt-2"><Label kind="measured" /></p>
    </>
  )
}

const KIND_WORDS: Record<ActivityRow['kind'], string> = {
  answer: 'Answered',
  handoff: 'Sent to a person',
  recorded: 'Recorded replay',
  break_it: 'Break-it run',
  fixed: "Compare: today's pipeline",
}

function Feed({ runs }: { runs: ActivityRow[] }) {
  const mine = new Map(readHistory().map((entry) => [entry.id, entry.question]))
  if (runs.length === 0) return <p className="text-sm text-slate-400">No runs yet. Ask a question in the Playground and it appears here.</p>
  return (
    <ul className="divide-y divide-slate-800">
      {runs.map((run) => {
        const status = run.kind !== 'answer' ? KIND_WORDS[run.kind] : run.low_confidence ? 'Returned unsure' : run.escalations ? 'Stepped up' : 'Sure'
        const question = mine.get(run.id)
        return (
          <li key={run.id} className="grid gap-x-4 gap-y-1 py-2.5 text-sm sm:grid-cols-[minmax(0,1fr)_auto]">
            <div className="min-w-0">
              <a href={`/trace/${encodeURIComponent(run.id)}`} className="block truncate font-medium hover:text-accent">
                {question ?? <span className="text-slate-400">Question hidden (not asked in this browser)</span>}
              </a>
              <p className="mt-0.5 text-xs text-slate-500">
                {new Date(run.created_at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })} · {run.preference} · {run.tier ? `${TIERS.find((t) => t.tier === run.tier)?.word} model` : 'no model'} · {status}
              </p>
            </div>
            <p className="text-xs tabular-nums text-slate-400 sm:text-right">
              ${run.cost_usd.toFixed(5)} · {seconds(run.latency_ms)}
            </p>
          </li>
        )
      })}
    </ul>
  )
}
