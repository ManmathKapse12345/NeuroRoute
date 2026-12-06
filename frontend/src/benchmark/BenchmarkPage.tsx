import { useEffect, useState, type ReactNode } from 'react'
import { fetchBenchmark } from '../api.ts'
import {
  inr,
  inrRange,
  istTime,
  pct,
  pctRange,
  points,
  SCHEMA,
  seconds,
  shortCommit,
  type BenchmarkResults,
  type Config,
  type Num,
} from '../results.ts'
import CostAccuracyChart from './CostAccuracyChart.tsx'
import ProofPanel from './ProofPanel.tsx'
import { MediumComparison, SafetyNetEvidence } from '../Checks.tsx'
import { PageHeading } from '../ui.tsx'
import { ChartCard, LabelTag, LabelsContext, Term } from './parts.tsx'
import ReliabilityChart from './ReliabilityChart.tsx'
import TauCurveChart from './TauCurveChart.tsx'

/**
 * The Benchmark page (blueprint 10 and 17, demo moment 6). Everything on it comes from GET
 * /v1/benchmark, which serves the committed results.json; the page formats those numbers and
 * computes none. Order: the before/after card first, then the cost-accuracy scatter, the τ
 * curve and the reliability diagram, then how the numbers were made.
 */

type View = { kind: 'loading' } | { kind: 'ok'; results: BenchmarkResults } | { kind: 'error'; reason: string }

const WAKE_HINT_AFTER_MS = 4_000

export default function BenchmarkPage() {
  const [view, setView] = useState<View>({ kind: 'loading' })
  const [slow, setSlow] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    const timer = setTimeout(() => setSlow(true), WAKE_HINT_AFTER_MS)
    fetchBenchmark(controller.signal)
      .then((results) =>
        setView(
          results.schema === SCHEMA
            ? { kind: 'ok', results }
            : { kind: 'error', reason: `the API serves results format ${results.schema}, this page reads format ${SCHEMA}: deploy the API and the UI from the same commit` },
        ),
      )
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setView({ kind: 'error', reason: error instanceof Error ? error.message : 'unknown error' })
      })
      .finally(() => clearTimeout(timer))
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [])

  if (view.kind === 'loading') {
    return (
      <div className="space-y-5">
        <PageHeading title="Benchmark evidence" subtitle="Compare NeuroRoute with fixed model setups on the same held-out questions." />
        <p className="text-sm text-slate-500 dark:text-slate-400">
          {slow ? 'Loading the results… (the free server may be waking up, which can take up to a minute)' : 'Loading the results…'}
        </p>
      </div>
    )
  }
  if (view.kind === 'error') {
    return (
      <div className="space-y-5">
        <PageHeading title="Benchmark evidence" subtitle="Compare NeuroRoute with fixed model setups on the same held-out questions." />
        <p className="text-sm text-rose-600 dark:text-rose-400">Could not load the benchmark results ({view.reason}).</p>
      </div>
    )
  }

  const { results } = view
  const base = results.configs[results.headline.baseline]
  const neuroroute = results.configs[results.headline.neuroroute]
  return (
    <LabelsContext.Provider value={results.labels}>
      <div className="flex flex-col gap-6">
        <PageHeading
          title="Evidence from the benchmark"
          subtitle="A reproducible comparison of answer quality, cost, and reliability on the same held-out questions."
        />
        {results.partial && (
          <p className="rounded-lg border border-amber-400 px-4 py-2 text-sm">
            Partial results: not every test question has been run yet. These are not the final numbers.
          </p>
        )}
        <BeforeAfter base={base} after={neuroroute} questions={results.questions} />

        <MediumComparison />
        <SafetyNetEvidence />

        <div className="grid items-start gap-4 xl:grid-cols-2">
        <ChartCard
          id="scatter-heading"
          title="Cost and accuracy of every setup"
          caption={
            <>
              Each point is one setup answering the same {results.questions} test questions; the whiskers show
              the likely range (<Term tip="95% interval from a paired bootstrap">95%</Term>). A shuffled control
              gives the questions NeuroRoute's mix of models at random: NeuroRoute, balanced, scored{' '}
              <strong>{points(results.neuroroute_vs_shuffled.value)}</strong> against its shuffled control
              {rangeText(results.neuroroute_vs_shuffled)}
              <LabelTag label={results.neuroroute_vs_shuffled.label} />. The oracle picks, for each question, the
              cheapest single model that got it right: a small or medium model was right on{' '}
              <strong>{pct(results.cheaper_tier_right.value)}</strong> of them
              <LabelTag label={results.cheaper_tier_right.label} />.
            </>
          }
        >
          <CostAccuracyChart results={results} />
        </ChartCard>

        <ChartCard
          id="tau-heading"
          title="A stricter or looser confidence bar (calibration questions)"
          caption={
            <>
              Not the test questions: this replays NeuroRoute on the separate calibration questions, with every
              confidence threshold (<Term tip="τ: the confidence an answer needs before NeuroRoute accepts it">τ</Term>)
              moved up or down by the same amount. A higher bar sends more questions to bigger steps; the ringed
              points are the thresholds the test runs used.
            </>
          }
        >
          <TauCurveChart results={results} />
        </ChartCard>

        <ChartCard
          id="reliability-heading"
          title="When NeuroRoute gives a high score, is it right?"
          caption={
            <>
              Each answer gets a confidence (<Term tip="p̂: the logistic model's estimate of P(correct)">p̂</Term>)
              from 14 signals. Points on the diagonal kept their promise; points below it scored too high.
            </>
          }
        >
          <ReliabilityChart results={results} />
        </ChartCard>
        </div>

        <ProofPanel />

        <Method results={results} />
      </div>
    </LabelsContext.Provider>
  )
}

function rangeText(n: Num): string {
  return n.ci95 ? ` (likely ${points(n.ci95[0])} to ${points(n.ci95[1])})` : ''
}

type Row = { what: ReactNode; get: (c: Config) => Num; show: (n: Num) => ReactNode }

const ROWS: Row[] = [
  {
    what: 'Answered correctly',
    get: (c) => c.accuracy,
    show: (n) => (
      <>
        {pct(n.value)} {n.ci95 && <Small>likely {pctRange(n.ci95)}</Small>}
      </>
    ),
  },
  {
    what: 'Cost per 1,000 questions',
    get: (c) => c.inr_per_1k,
    show: (n) => (
      <>
        {inr(n.value)} {n.ci95 && <Small>likely {inrRange(n.ci95)}</Small>}
      </>
    ),
  },
  {
    what: <Term tip="Median latency on the virtual clock: each model call at its first live speed">Typical answer took</Term>,
    get: (c) => c.latency_ms.p50,
    show: (n) => seconds(n.value),
  },
  {
    what: <Term tip="P95 latency on the virtual clock: 95% of answers were faster">Slowest 1 in 20 took</Term>,
    get: (c) => c.latency_ms.p95,
    show: (n) => seconds(n.value),
  },
]

function Small({ children }: { children: ReactNode }) {
  return <span className="block text-xs font-normal text-slate-500 dark:text-slate-400">{children}</span>
}

function BeforeAfter({ base, after, questions }: { base: Config; after: Config; questions: number }) {
  const vs = after.vs_baseline
  return (
    <section aria-labelledby="card-heading" className="rounded-xl border-2 border-slate-900 p-4 dark:border-slate-100">
      <h2 id="card-heading" className="text-lg font-semibold">
        Before and after, on the same {questions} test questions
      </h2>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full table-fixed text-sm break-words">
          <thead>
            <tr className="text-left align-bottom">
              <th className="w-[34%] py-2 pr-2 font-normal text-slate-500 sm:w-1/3 dark:text-slate-400" />
              <th className="py-2 pr-2">
                <span className="block text-xs font-normal text-slate-500 uppercase dark:text-slate-400">Before</span>
                {base.name}
              </th>
              <th className="py-2">
                <span className="block text-xs font-normal text-slate-500 uppercase dark:text-slate-400">After</span>
                {after.name}
              </th>
            </tr>
          </thead>
          <tbody>
            {ROWS.map((row, i) => {
              const before = row.get(base)
              const now = row.get(after)
              return (
                <tr key={i} className="border-t border-slate-200 align-top dark:border-slate-800">
                  <th scope="row" className="py-2 pr-3 text-left font-normal text-slate-600 dark:text-slate-300">
                    {row.what}
                    <LabelTag label={now.label} />
                  </th>
                  <td className="py-2 pr-2 text-base font-semibold sm:text-xl">{row.show(before)}</td>
                  <td className="py-2 text-base font-semibold sm:text-xl">{row.show(now)}</td>
                </tr>
              )
            })}
            <tr className="border-t border-slate-200 dark:border-slate-800">
              <th scope="row" className="py-2 pr-3 text-left font-normal text-slate-600 dark:text-slate-300">
                Test questions
              </th>
              <td className="py-2 pr-3">{base.n}</td>
              <td className="py-2">{after.n}</td>
            </tr>
          </tbody>
        </table>
      </div>
      {vs && (
        <p className="mt-3 text-sm text-slate-700 dark:text-slate-200">
          Question by question (<Term tip="Paired: both setups answered the same questions, and the bootstrap resamples them together">paired</Term>):
          accuracy changed by <strong>{points(vs.accuracy_diff.value)}</strong>
          {rangeText(vs.accuracy_diff)}
          <LabelTag label={vs.accuracy_diff.label} />, and NeuroRoute cost <strong>{pct(vs.cost_ratio.value)}</strong> of
          what the setup before it cost
          {vs.cost_ratio.ci95 && ` (likely ${pctRange(vs.cost_ratio.ci95)})`}
          <LabelTag label={vs.cost_ratio.label} />.
        </p>
      )}
    </section>
  )
}

function Method({ results }: { results: BenchmarkResults }) {
  const { frozen, generated, bootstrap } = results
  const calibrationQuestions = results.calibration.cross_validated.questions
  return (
    <section aria-labelledby="method-heading" className="text-sm text-slate-600 dark:text-slate-300">
      <h2 id="method-heading" className="font-semibold text-slate-900 dark:text-slate-100">
        How these numbers were made
      </h2>
      <ul className="mt-2 list-disc space-y-1 pl-5">
        <li>
          {frozen
            ? `Frozen on ${istTime(frozen.at)} IST from commit ${shortCommit(frozen.commit)}`
            : `Not frozen: generated from commit ${shortCommit(generated.commit)}`}
          , by <code>bench/analyze.py</code> from the raw logs in <code>bench/raw/</code>; dataset sha256{' '}
          <code>{results.dataset_sha256.slice(0, 12)}</code>.
        </li>
        <li>
          Every likely range is a 95% interval from {bootstrap.resamples.toLocaleString('en-IN')} bootstrap resamples
          (seed {bootstrap.seed}) of the {results.questions} test questions, the same resamples for every setup, so
          differences are paired.
        </li>
        {calibrationQuestions !== undefined && (
          <li>
            NeuroRoute's confidence model, its thresholds and its start-tier examples were fitted on{' '}
            {calibrationQuestions} separate calibration questions, not on these.
          </li>
        )}
        {results.notes.map((note) => (
          <li key={note}>{note}</li>
        ))}
      </ul>
      <dl className="mt-3 grid gap-1 sm:grid-cols-[auto_1fr] sm:gap-x-3">
        {Object.entries(results.labels).map(([label, meaning]) => (
          <div key={label} className="contents">
            <dt className="font-medium uppercase">{label}</dt>
            <dd>{meaning}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}
