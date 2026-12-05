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
  MEASURED: 'bg-slate-200 text-slate-800 dark:bg-slate-800 dark:text-slate-200',
}

const NOT_PROMISED = [
  'That every answer is right: it was wrong on some test questions (listed above), and "sure" means likely right, not guaranteed.',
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
    <section aria-labelledby="proof-heading" className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
      <h2 id="proof-heading" className="text-lg font-semibold">
        Proof: where it fails, and what each claim rests on
      </h2>
      {view.kind === 'loading' && <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">Loading…</p>}
      {view.kind === 'error' && (
        <p className="mt-2 text-sm text-rose-600 dark:text-rose-400">Could not load the proof file ({view.reason}).</p>
      )}
      {view.kind === 'ok' && <ProofBody proof={view.proof} />}
    </section>
  )
}

function ProofBody({ proof }: { proof: Proof }) {
  return (
    <div className="mt-3 flex flex-col gap-6 text-sm">
      <div>
        <h3 className="font-semibold">
          Wrong on {proof.wrong.length} of {proof.questions}{' '}
          <span className="font-normal text-slate-500 dark:text-slate-400">(balanced, test questions, measured)</span>
        </h3>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-slate-500 dark:text-slate-400">
              <tr>
                <th className="py-1 pr-3 font-medium">Question</th>
                <th className="py-1 pr-3 font-medium">Checked answer</th>
                <th className="py-1 pr-3 font-medium">Our answer</th>
                <th className="py-1 pr-3 font-medium">
                  <abbr title="Each step: S small, M medium, L large model, h high effort; + right, - wrong">Route</abbr>
                </th>
                <th className="py-1 pr-3 font-medium">
                  <abbr title="p̂: how sure NeuroRoute was in the answer it returned">How sure</abbr>
                </th>
                <th className="py-1 font-medium">What it saw</th>
              </tr>
            </thead>
            <tbody>
              {proof.wrong.map((w) => (
                <tr key={w.id} className="border-t border-slate-200 align-top dark:border-slate-800">
                  <td className="py-1.5 pr-3">
                    <span className="text-slate-500 dark:text-slate-400">{w.id}</span> {w.question}
                  </td>
                  <td className="py-1.5 pr-3">{w.checked_answer}</td>
                  <td className="py-1.5 pr-3">{w.our_answer ?? <em>no final answer</em>}</td>
                  <td className="py-1.5 pr-3 font-mono whitespace-nowrap">{w.route}</td>
                  <td className="py-1.5 pr-3 whitespace-nowrap">
                    {w.confidence === null ? '–' : w.confidence.toFixed(2)}
                    {w.flagged_unsure && <span className="ml-1 text-amber-700 dark:text-amber-400">marked unsure</span>}
                  </td>
                  <td className="py-1.5 text-slate-600 dark:text-slate-300">
                    {Object.entries(w.signals)
                      .map(([name, value]) => `${name} ${value.toFixed(2)}`)
                      .join(' · ')}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div>
        <h3 className="font-semibold">What we claim, and the test behind it</h3>
        <ul className="mt-2 flex flex-col gap-2">
          {proof.claims.map((c) => (
            <li key={c.name} className="flex gap-3">
              <span
                className={`h-fit shrink-0 rounded px-1.5 py-0.5 text-[11px] font-semibold ${STATUS_STYLE[c.status] ?? ''}`}
              >
                {c.status}
              </span>
              <span>
                <span className="font-medium">{c.name}:</span> {c.value}{' '}
                <span className="text-xs text-slate-500 uppercase dark:text-slate-400">({c.label})</span>
                <br />
                <span className="text-xs text-slate-500 dark:text-slate-400" title={c.key}>
                  Test: {c.test}
                </span>
              </span>
            </li>
          ))}
        </ul>
      </div>

      <div>
        <h3 className="font-semibold">What we don't promise</h3>
        <ul className="mt-2 list-disc pl-5 text-slate-700 dark:text-slate-300">
          {NOT_PROMISED.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </div>

      <footer className="border-t border-slate-200 pt-3 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
        <p>
          Labels:{' '}
          {LEGEND.map(([name, meaning], i) => (
            <span key={name}>
              {i > 0 && ' · '}
              <span className="font-medium">{name}</span>: {meaning}
            </span>
          ))}
        </p>
        <p className="mt-1">
          From <code>bench/results/proof.json</code> (bench/proof.py, commit {proof.commit}, added {proof.added}).
        </p>
      </footer>
    </div>
  )
}
