import { useEffect, useState } from 'react'
import { fetchProof, type Proof } from '../api.ts'

/**
 * The proof panel (blueprint 18, U3): every test question NeuroRoute (balanced) got wrong, each
 * claim with the test behind it, and what we don't promise. Everything comes from GET /v1/proof,
 * which serves bench/results/proof.json as bench/proof.py wrote it; the panel computes nothing.
 */

type View = { kind: 'loading' } | { kind: 'ok'; proof: Proof } | { kind: 'error'; reason: string }

const STATUS_STYLE: Record<string, string> = {
  PASS: 'bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200',
  MISS: 'bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-200',
  MEASURED: ' bg-slate-800 text-slate-200',
}

const NOT_PROMISED = [
  'That every answer is right: it was wrong on some test questions (listed above), and "accepted" means its score passed the bar, not that it is right.',
  'That a broken small model gets caught: the break-it run measured how often it was, and at the balanced preference it was not.',
  'That a model obeys an instruction hidden in a handbook page: only how the page is passed to the model is tested.',
  'That your traffic costs what the benchmark cost: 90 test questions, at list prices, may differ from real questions.',
  'That the speed holds under load: questions ran one at a time.',
]

const LEGEND: [string, string][] = [
  ['measured', 'counted from the raw logs of a benchmark run'],
  ['derived', 'recombined from answers already logged; no new model calls'],
  ['estimated', 'tokens × published list price'],
  ['projected', 'an estimate scaled to an assumed traffic mix'],
  ['PASS / MISS', 'the claim met or missed a test set before the result was known'],
  ['MEASURED', 'no target was set in advance, so the result is shown as it is'],
]

export default function ProofPanel() {
  const [view, setView] = useState<View>({ kind: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    fetchProof(controller.signal)
      .then((proof) => setView({ kind: 'ok', proof }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setView({ kind: 'error', reason: error instanceof Error ? error.message : 'unknown error' })
      })
    return () => controller.abort()
  }, [])

  return (
    <section aria-labelledby="proof-heading" className="panel">
      <p className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">Benchmark evidence</p>
      <h2 id="proof-heading" className="card-title mt-1">Where answers missed</h2>
      {view.kind === 'loading' && <p className="mt-2 text-sm text-slate-400">Loading…</p>}
      {view.kind === 'error' && (
        <p className="mt-2 text-sm text-rose-600 dark:text-rose-400">Could not load the proof file ({view.reason}).</p>
      )}
      {view.kind === 'ok' && <ProofBody proof={view.proof} />}
    </section>
  )
}

const SIZE_WORD: Record<string, string> = { S: 'Small', M: 'Medium', L: 'Large' }

/**
 * Spells out a logged route such as "S- M- Mh-" (tier letter, h for high effort, + right or
 * - wrong) in plain words, so the page leads with everyday language. Unknown tokens are shown
 * as logged rather than guessed at.
 */
export function routeWords(route: string): string {
  return route
    .trim()
    .split(/\s+/)
    .map((step) => {
      const match = /^([SML])(h?)([+-])$/.exec(step)
      if (!match) return step
      const [, tier, high, mark] = match
      return `${SIZE_WORD[tier]}${high ? ', high effort' : ''} (${mark === '+' ? 'right' : 'wrong'})`
    })
    .join(' → ')
}

/** Each miss as a block that reads at any width. */
export function WrongList({ wrong }: { wrong: Proof['wrong'] }) {
  return (
    <ul className="mt-2 divide-y divide-slate-800">
      {wrong.map((w) => (
        <li key={w.id} className="py-3 text-sm">
          <p>
            <span className="text-slate-400">{w.id}</span> {w.question}
          </p>
          <dl className="mt-1.5 grid gap-x-4 gap-y-1 sm:grid-cols-2">
            <div>
              <dt className="text-xs text-slate-400">Checked answer</dt>
              <dd className="break-words">{w.checked_answer}</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-400">Our answer</dt>
              <dd className="break-words">{w.our_answer ?? <em>no final answer</em>}</dd>
            </div>
          </dl>
          <p className="mt-1.5 text-xs text-slate-400">
            <abbr title={`Each model answer in order, as logged: ${w.route}`}>Steps</abbr>:{' '}
            {routeWords(w.route)}.{' '}
            <abbr title="p̂: the confidence score of the answer NeuroRoute returned">Score</abbr>:{' '}
            {w.confidence === null ? 'n/a' : w.confidence.toFixed(2)}
            {w.flagged_unsure && <span className="ml-1 text-amber-300">marked unsure</span>}
          </p>
          <details className="mt-1 text-xs text-slate-400">
            <summary className="cursor-pointer">What it saw</summary>
            <p className="mt-1 break-words">
              {Object.entries(w.signals)
                .map(([name, value]) => `${name} ${value.toFixed(2)}`)
                .join(', ')}
            </p>
          </details>
        </li>
      ))}
    </ul>
  )
}

function ProofBody({ proof }: { proof: Proof }) {
  return (
    <div className="mt-3 flex flex-col gap-3 text-sm">
      <div>
        <p className="text-slate-300">Wrong on <strong>{proof.wrong.length} of {proof.questions}</strong> balanced test questions <span className="text-xs uppercase text-slate-500">(measured)</span>.</p>
        <details className="mt-3 rounded-lg border px-3 border-slate-800">
          <summary className="cursor-pointer py-3 font-medium">Review the {proof.wrong.length} missed answers</summary>
          <WrongList wrong={proof.wrong} />
        </details>
      </div>
      <details className="rounded-lg border px-3 border-slate-800">
        <summary className="cursor-pointer py-3 font-medium">Claims, safeguards, and limitations</summary>
        <div className="space-y-5 pb-4">
          <div>
            <h3 className="font-semibold">What each claim rests on</h3>
            <ul className="mt-2 flex flex-col gap-2">
              {proof.claims.map((c) => <li key={c.name} className="flex gap-3">
                <span className={`h-fit shrink-0 rounded px-1.5 py-0.5 text-[11px] font-semibold ${STATUS_STYLE[c.status] ?? ''}`}>{c.status}</span>
                <span><span className="font-medium">{c.name}:</span> {c.value} <span className="text-xs uppercase ">({c.label})</span><br /><span className="text-xs text-slate-500 text-slate-400" title={c.key}>Test: {c.test}</span></span>
              </li>)}
            </ul>
          </div>
          <div>
            <h3 className="font-semibold">What we don't promise</h3>
            <ul className="mt-2 list-disc pl-5 text-slate-300">{NOT_PROMISED.map((line) => <li key={line}>{line}</li>)}</ul>
          </div>
          <footer className="border-t pt-3 text-xs border-slate-800 text-slate-400">
            <p>Labels: {LEGEND.map(([name, meaning], i) => <span key={name}>{i > 0 && ' · '}<span className="font-medium">{name}</span>: {meaning}</span>)}</p>
            <p className="mt-1">From <code>bench/results/proof.json</code> (bench/proof.py, commit {proof.commit}, added {proof.added}).</p>
          </footer>
        </div>
      </details>
    </div>
  )
}
