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
import { PageHeading, StatTile } from '../ui.tsx'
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
        <p className="-mt-4 text-sm"><a href="#method-heading" className="text-accent underline underline-offset-2">How we tested ↗</a></p>
        {results.partial && (
          <p className="rounded-lg border border-amber-400 px-4 py-2 text-sm">
            Partial results: not every test question has been run yet. These are not the final numbers.
          </p>
        )}
        <StatRow base={base} after={neuroroute} />
        <BeforeAfter base={base} after={neuroroute} questions={results.questions} />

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
          title="Accuracy as the confidence bar changes"
          caption={<>Replayed on separate calibration questions. The x-axis shows how often the planner steps up to a bigger model; the test results remain unchanged.</>}
        >
          <TauCurveChart results={results} />
        </ChartCard>
        </div>

        <details className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
          <summary className="cursor-pointer text-sm font-semibold">Additional comparisons and calibration detail</summary>
          <div className="mt-4 grid items-start gap-4 xl:grid-cols-2"><MediumComparison /><SafetyNetEvidence />
            <div className="xl:col-span-2"><ChartCard
          id="reliability-heading"
          title="When NeuroRoute gives a high score, is it right?"
          caption={<>Confidence scores are compared with observed correctness on held-out test questions. This reliability diagram is separate from the calibration curve above.</>}
        ><ReliabilityChart results={results} /></ChartCard></div>
          </div>
        </details>

        <ProofPanel />

        <Method results={results} />
      </div>
    </LabelsContext.Provider>
  )
}

const TIER_ROWS = [
  { tier: 'S', word: 'Small', color: 'var(--tier-s)' },
  { tier: 'M', word: 'Medium', color: 'var(--tier-m)' },
  { tier: 'L', word: 'Large', color: 'var(--tier-l)' },
] as const

/** Headline tiles: values read from results.json as they are; the bar widths are the tier shares. */
function StatRow({ base, after }: { base: Config; after: Config }) {
  const vsBase = (n: Num, show: (v: number | null) => string) => <>Large model + handbook: {show(n.value)}</>
  return (
    <section aria-label="Headline results for NeuroRoute, balanced" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      <StatTile label="Answered correctly" value={pct(after.accuracy.value)} tag={<LabelTag label={after.accuracy.label} />} foot={vsBase(base.accuracy, pct)} />
      <StatTile label="Cost per 1,000 questions" value={inr(after.inr_per_1k.value)} tag={<LabelTag label={after.inr_per_1k.label} />} foot={vsBase(base.inr_per_1k, inr)} />
      <StatTile
        label={<Term tip="Escalation rate: the share of test questions where NeuroRoute moved to a bigger model or added a step after its first answer">Stepped up when unsure</Term>}
        value={pct(after.rates.escalation.value)}
        tag={<LabelTag label={after.rates.escalation.label} />}
        foot={`of ${after.n} test questions`}
      />
      <StatTile label={<Term tip="Tier mix: which model size gave the final answer">Final answer by model size</Term>}>
        <div className="mt-1 flex h-2 overflow-hidden rounded-full bg-slate-800" aria-hidden="true">
          {TIER_ROWS.map(({ tier, color }) => <span key={tier} style={{ width: `${(after.tier_mix[tier].value ?? 0) * 100}%`, background: color }} />)}
        </div>
        <ul className="mt-3 space-y-1 text-sm">
          {TIER_ROWS.map(({ tier, word, color }) => <li key={tier} className="flex items-center gap-2">
            <span aria-hidden="true" className="size-2 rounded-full" style={{ background: color }} />{word}
            <span className="ml-auto tabular-nums">{pct(after.tier_mix[tier].value)}</span>
          </li>)}
        </ul>
        <p className="mt-2 text-xs text-slate-400"><LabelTag label={after.tier_mix.S.label} /></p>
      </StatTile>
    </section>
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
    <section aria-labelledby="card-heading" className="panel p-4 sm:p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="card-heading" className="text-lg font-semibold">Two approaches, one test set</h2>
        <p className="text-xs text-slate-500">{questions} questions <LabelTag label="measured" /></p>
      </div>
      <div className="mt-4 grid items-stretch gap-3 lg:grid-cols-[1fr_auto_1fr]">
        {[after, base].map((config, index) => <article key={config.name} className={`rounded-xl border p-4 ${index === 0 ? 'border-accent/60 bg-accent/5' : 'border-violet-accent/40 bg-violet-accent/5'}`}>
          <p className="text-xs font-medium uppercase tracking-wide text-slate-500">{index === 0 ? 'Adaptive routing' : 'Fixed baseline'}</p>
          <h3 className="mt-1 text-base font-semibold">{index === 0 ? 'NeuroRoute · balanced' : 'Fixed large model + handbook'}</h3>
          <p className="mt-1 min-h-10 text-xs text-slate-500">{index === 0 ? 'Chooses model size and checks from the request and confidence score.' : 'One large model with the handbook for every question.'}</p>
          <div className="mt-3 grid grid-cols-2 gap-3 border-t border-slate-700/50 pt-3">
            <div><p className="text-xs text-slate-500">Accuracy</p><p className="mt-1 text-xl font-semibold tabular-nums">{pct(config.accuracy.value)} <LabelTag label={config.accuracy.label} /></p></div>
            <div><p className="text-xs text-slate-500">₹ / 1,000 questions</p><p className="mt-1 text-xl font-semibold tabular-nums">{inr(config.inr_per_1k.value)} <LabelTag label={config.inr_per_1k.label} /></p></div>
          </div>
        </article>)}
        <span aria-hidden="true" className="hidden self-center text-sm font-bold text-slate-500 lg:block">VS</span>
      </div>
      <details className="mt-3 rounded-lg border border-slate-200 px-3 dark:border-slate-800">
      <summary className="cursor-pointer py-2 text-xs font-medium text-slate-500">More metrics: latency, tier mix, and paired result</summary>
      <div className="overflow-x-auto pb-3">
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
      </details>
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
