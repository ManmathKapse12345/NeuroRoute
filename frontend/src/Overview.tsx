import { useEffect, useState } from 'react'
import { fetchExamples, type Example } from './api.ts'
import { MediumComparison } from './Checks.tsx'
import { BASELINE, BREAK_IT, CHECKS, MEDIUM, NEUROROUTE, PROOF, RESULTS } from './evidence.ts'
import { readHistory } from './history.ts'
import { inr, pct, pctRange, seconds } from './results.ts'
import { Panel, Tag } from './ui.tsx'

/**
 * The first screen: who has the problem, what NeuroRoute does, why it differs and what proves it.
 * The evidence is the frozen benchmark, built into the page (evidence.ts).
 */
export default function Overview() {
  return (
    <>
      <section aria-labelledby="hero" className="grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <div>
          <h1 id="hero" className="text-3xl leading-tight font-semibold tracking-tight text-balance sm:text-4xl">
            Your support bot pays the big model's price for every question.
          </h1>
          <p className="mt-4 max-w-xl text-slate-300">
            Priya, a backend engineer, sends every customer question to one frontier model. NeuroRoute gives
            each question the cheapest plan likely to get it right: which model, whether to search the
            handbook, calculate or double-check.
          </p>
          <p className="mt-3 max-w-xl text-slate-300">
            It scores each answer after it exists and takes a stronger step when the score is low. Every
            answer comes with a receipt.
          </p>
          <div className="mt-6 flex flex-wrap gap-3">
            <a href="/playground" className="btn-primary">
              Open the playground
            </a>
            <a href="/benchmark" className="btn-quiet">
              See the evidence
            </a>
          </div>
        </div>
        <Bill />
      </section>

      <MediumComparison />

      <Examples />

      <Panel
        id="how"
        title="What happens to each question"
        note="Five steps, in order. The route is chosen by code from the question's labels and similar past questions."
      >
        <ol className="grid gap-px overflow-hidden rounded-lg bg-slate-800 sm:grid-cols-5">
          {STEPS.map(([name, text], i) => (
            <li key={name} className="bg-slate-950 p-3">
              <p className="text-sm font-semibold">
                <span className="mr-1.5 text-accent tabular-nums">{i + 1}</span>
                {name}
              </p>
              <p className="mt-1 text-sm text-slate-400">{text}</p>
            </li>
          ))}
        </ol>
      </Panel>

      <div className="grid gap-6 lg:grid-cols-2">
        <Mix />
        <Limits />
      </div>

      <Recent />
    </>
  )
}

const STEPS: [string, string][] = [
  ['Size it up', 'How hard does it look, going by similar past questions?'],
  ['Plan', 'Pick a model size, handbook search, calculator and double-check.'],
  ['Run', 'Run those steps within caps on cost, time and model calls.'],
  ['Check', 'Score how likely the answer is to be right.'],
  ['Step up or stop', 'Low score: take a stronger step. At a cap: answer, marked unsure.'],
]

/** The comparison that carries the page: the same test questions, before and after. */
function Bill() {
  const rows = [
    { config: BASELINE, name: "Large model + handbook (Priya's pipeline today)", bar: 'bg-slate-600' },
    { config: MEDIUM, name: 'Medium model + handbook, always', bar: 'bg-slate-500' },
    { config: NEUROROUTE, name: 'NeuroRoute, balanced', bar: 'bg-accent' },
  ]
  const most = Math.max(...rows.map((r) => r.config.inr_per_1k.value ?? 0))
  const vs = NEUROROUTE.vs_baseline
  return (
    <section aria-labelledby="bill" className="panel p-4 sm:p-5">
      <h2 id="bill" className="font-semibold">
        Cost per 1,000 questions <Tag tip={RESULTS.labels.estimated}>{NEUROROUTE.inr_per_1k.label}</Tag>
      </h2>
      <p className="text-sm text-slate-400">The same {RESULTS.questions} test questions, answered by each.</p>
      <ul className="mt-4 space-y-4">
        {rows.map(({ config, name, bar }) => (
          <li key={name}>
            <div className="flex items-baseline justify-between gap-3">
              <span className="text-sm text-slate-300">{name}</span>
              <span className="text-2xl font-semibold tabular-nums">{inr(config.inr_per_1k.value)}</span>
            </div>
            <div className="mt-1.5 h-3 rounded bg-slate-800">
              <div className={`h-3 rounded ${bar}`} style={{ width: `${((config.inr_per_1k.value ?? 0) / most) * 100}%` }} />
            </div>
            <p className="mt-1.5 text-sm text-slate-300">
              Answered correctly: <strong className="tabular-nums">{pct(config.accuracy.value)}</strong>{' '}
              <Tag tip={RESULTS.labels.measured}>{config.accuracy.label}</Tag>
              <span className="text-slate-400"> likely {pctRange(config.accuracy.ci95)}</span>
            </p>
          </li>
        ))}
      </ul>
      {vs && (
        <p className="mt-4 border-t border-slate-800 pt-3 text-sm text-slate-300">
          NeuroRoute cost <strong>{pct(vs.cost_ratio.value, 0)}</strong> as much as the large model{' '}
          <Tag>{vs.cost_ratio.label}</Tag>. It was slower at the tail: 1 in 20 answers took more than{' '}
          {seconds(NEUROROUTE.latency_ms.p95.value)}, against {seconds(BASELINE.latency_ms.p95.value)}{' '}
          <Tag>{NEUROROUTE.latency_ms.p95.label}</Tag>. Against the medium model it cost more, for the same
          share correct.
        </p>
      )}
    </section>
  )
}

function Examples() {
  const [examples, setExamples] = useState<Example[]>([])
  useEffect(() => {
    const controller = new AbortController()
    fetchExamples(controller.signal)
      .then(setExamples)
      .catch(() => setExamples([])) // the playground has its own retry
    return () => controller.abort()
  }, [])
  if (examples.length === 0) return null
  return (
    <Panel id="try" title="Try a question">
      <ul className="grid gap-3 md:grid-cols-3">
        {examples.map((e) => (
          <li key={e.id}>
            <a href={`/playground?example=${e.id}`} className="block h-full rounded-lg border border-slate-800 bg-slate-950 p-3 hover:border-accent">
              <span className="text-sm font-semibold text-accent">{e.label}</span>
              <span className="mt-1 block text-sm text-slate-300">{e.question}</span>
            </a>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

function Mix() {
  const tiers = [
    ['S', 'Small model', 'var(--tier-s)'],
    ['M', 'Medium model', 'var(--tier-m)'],
    ['L', 'Large model', 'var(--tier-l)'],
  ] as const
  const rates = [
    ['Searched the handbook', NEUROROUTE.rates.retrieval],
    ['Used a tool', NEUROROUTE.rates.tool],
    ['Checked by a second model', NEUROROUTE.rates.verify],
    ['Stepped up to a bigger step', NEUROROUTE.rates.escalation],
  ] as const
  return (
    <Panel id="mix" title="Who answered, and how" note={`NeuroRoute, balanced, on the ${RESULTS.questions} test questions.`}>
      <div className="flex h-4 gap-0.5 overflow-hidden rounded" aria-hidden="true">
        {tiers.map(([t, , colour]) => (
          <div key={t} style={{ width: `${(NEUROROUTE.tier_mix[t].value ?? 0) * 100}%`, background: colour }} />
        ))}
      </div>
      <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm">
        {tiers.map(([t, name, colour]) => (
          <li key={t} className="flex items-center gap-1.5">
            <span aria-hidden="true" className="h-2.5 w-2.5 rounded-sm" style={{ background: colour }} />
            {name} <strong className="tabular-nums">{pct(NEUROROUTE.tier_mix[t].value)}</strong>
          </li>
        ))}
      </ul>
      <dl className="mt-4 text-sm">
        {rates.map(([name, n]) => (
          <div key={name} className="flex justify-between gap-3 border-t border-slate-800 py-1.5">
            <dt className="text-slate-300">{name}</dt>
            <dd className="tabular-nums">
              {pct(n.value)} <Tag>{n.label}</Tag>
            </dd>
          </div>
        ))}
      </dl>
    </Panel>
  )
}

function Limits() {
  return (
    <Panel id="limits" title="Where it falls short">
      <ul className="space-y-3 text-sm text-slate-300">
        <li>
          <strong className="text-slate-100">
            Wrong on {PROOF.wrong.length} of {PROOF.questions} test questions
          </strong>{' '}
          <Tag>measured</Tag> with the balanced setting.
        </li>
        <li>
          <strong className="text-amber-300">
            Broken small model: {BREAK_IT.overall.caught} of {BREAK_IT.overall.n} corrupted answers caught
          </strong>{' '}
          <Tag>measured</Tag> with the balanced setting, which doesn't double-check small-model answers.
        </li>
        <li>
          The second model flagged {CHECKS.verifier.quality_test.wrong_flagged} of{' '}
          {CHECKS.verifier.quality_test.wrong} wrong answers when it checked every one{' '}
          <Tag>{CHECKS.label}</Tag>
        </li>
        <li>A small benchmark: one made-up company's handbook, so the ranges are wide.</li>
      </ul>
      <a href="/safety" className="btn-quiet mt-4">
        See every miss
      </a>
    </Panel>
  )
}

function Recent() {
  const [entries] = useState(readHistory)
  return (
    <Panel id="recent" title="Your recent answers" note="Kept in this browser only. Receipts on the demo server last until it restarts.">
      <RecentList entries={entries} />
    </Panel>
  )
}

export function RecentList({ entries }: { entries: ReturnType<typeof readHistory> }) {
  if (entries.length === 0) {
    return (
      <p className="text-sm text-slate-400">
        No answers yet.{' '}
        <a href="/playground" className="text-accent underline underline-offset-2">
          Ask one in the playground
        </a>
        .
      </p>
    )
  }
  return (
    <ul className="divide-y divide-slate-800">
      {entries.slice(0, 6).map((e) => (
        <li key={e.id}>
          <a href={`/trace/${e.id}`} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-2 text-sm hover:text-accent">
            <span className="min-w-0 flex-1 basis-56 truncate">{e.question}</span>
            <span className="flex items-center gap-3 text-slate-400 tabular-nums">
              {e.sabotaged && <span className="text-rose-300">break-it</span>}
              {e.recorded && <span>recorded</span>}
              <span className={e.unsure ? 'text-amber-300' : 'text-emerald-300'}>{e.unsure ? 'unsure' : 'accepted'}</span>
              <span title="Estimated at list prices">${e.costUsd.toFixed(5)}</span>
            </span>
          </a>
        </li>
      ))}
    </ul>
  )
}
