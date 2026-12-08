import { useEffect, useState } from 'react'
import { fetchBenchmark } from '../api.ts'
import {
  inr,
  istTime,
  pct,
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
import EvidenceTable from './EvidenceTable.tsx'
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
        <p className="text-sm text-slate-400">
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
        <div className="flex flex-wrap items-end justify-between gap-3">
          <PageHeading
            title="Benchmark & Proof"
            subtitle={`Held-out test split (${results.questions} support questions the router never saw). Every number carries its label.`}
          />
          <p className="font-mono text-xs text-slate-400">Dataset sha256 {results.dataset_sha256.slice(0, 12)} · reproducible from bench/raw/ · <a href="#method-heading" className="text-accent underline underline-offset-2">how we tested</a></p>
        </div>
        {results.partial && (
          <p className="rounded-lg border border-amber-400 px-4 py-2 text-sm">
            Partial results: not every test question has been run yet. These are not the final numbers.
          </p>
        )}
        <HeadlineCards base={base} after={neuroroute} results={results} />

        <div className="grid gap-5">
        <div className="min-w-0"><ChartCard
          id="scatter-heading"
          title="Cost and accuracy of every setup"
          caption={
            <>
              Each point is one setup answering the same {results.questions} test questions; the whiskers show
              the likely range (<Term tip="95% interval from a paired bootstrap">95%</Term>).
            </>
          }
          more={
            <>
              A shuffled control gives the questions NeuroRoute's mix of models at random: NeuroRoute, balanced,
              scored <strong>{points(results.neuroroute_vs_shuffled.value)}</strong> against its shuffled control
              {rangeText(results.neuroroute_vs_shuffled)}
              <LabelTag label={results.neuroroute_vs_shuffled.label} />. The oracle picks, for each question, the
              cheapest single model that got it right: a small or medium model was right on{' '}
              <strong>{pct(results.cheaper_tier_right.value)}</strong> of them
              <LabelTag label={results.cheaper_tier_right.label} />.
            </>
          }
        >
          <CostAccuracyChart results={results} />
        </ChartCard></div>
        <div className="min-w-0"><ChartCard
          id="reliability-heading"
          title="Confidence calibration"
          caption={<>When NeuroRoute gives a high score, is it right? Scores against observed correctness on the held-out test questions.</>}
        ><ReliabilityChart results={results} /></ChartCard></div>
        </div>

        {/* "Where answers missed" is as tall as the claims table beside it, whatever is opened in it,
            and scrolls inside (8 Dec). */}
        <div className="grid gap-5 xl:grid-cols-2">
          <div className="relative min-w-0 xl:[&>section]:absolute xl:[&>section]:inset-0 xl:[&>section]:overflow-y-auto"><ProofPanel /></div>
          <EvidenceTable />
        </div>

        <div className="grid gap-5">

        <ChartCard
          id="tau-heading"
          title="Accuracy as the confidence bar changes"
          caption={<>Replayed on separate calibration questions. The x-axis shows how often the planner steps up to a bigger model; the test results remain unchanged.</>}
        >
          <TauCurveChart results={results} />
        </ChartCard>
        </div>

        <details className="panel">
          <summary className="card-title cursor-pointer">Additional comparisons and calibration detail</summary>
          <div className="mt-4 grid gap-5"><MediumComparison /><SafetyNetEvidence /></div>
        </details>


        <Method results={results} />
      </div>
    </LabelsContext.Provider>
  )
}

/** The two headline cards of the Stitch Benchmark & Proof screen (8 Dec): today's pipeline, then
 * NeuroRoute. Every value is read from results.json as it is, with its label. */
function HeadlineCards({ base, after, results }: { base: Config; after: Config; results: BenchmarkResults }) {
  const ratio = after.vs_baseline?.cost_ratio
  const shuffled = results.neuroroute_vs_shuffled
  const auroc = results.calibration.held_out_test.auroc
  return (
    <section aria-label="Today's pipeline against NeuroRoute" className="grid gap-5 xl:grid-cols-12">
      <div className="panel xl:col-span-5">
        <div className="flex items-start justify-between gap-3">
          <h2 className="card-title">{base.name}</h2>
          <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[11px] tracking-wide text-slate-300">BASELINE</span>
        </div>
        <dl className="mt-6 grid grid-cols-3 gap-4">
          <Metric name="Accuracy" n={base.accuracy} value={pct(base.accuracy.value)} />
          <Metric name="₹ / 1,000" n={base.inr_per_1k} value={inr(base.inr_per_1k.value)} />
          <Metric name="Slowest 5%" n={base.latency_ms.p95} value={seconds(base.latency_ms.p95.value)} />
        </dl>
      </div>
      <div className="panel border-accent/60 xl:col-span-7" style={{ borderWidth: 2 }}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <h2 className="card-title flex flex-wrap items-center gap-2">{after.name}
            {ratio && ratio.value !== null && <span className="rounded-full bg-accent/15 px-2.5 py-0.5 text-xs font-normal text-accent">{ratio.value.toFixed(2)}× the cost{ratio.ci95 ? ` (95% CI ${ratio.ci95[0].toFixed(2)} to ${ratio.ci95[1].toFixed(2)})` : ''}</span>}
          </h2>
          {ratio && <LabelTag label={ratio.label} />}
        </div>
        <dl className="mt-6 grid grid-cols-2 gap-4 sm:grid-cols-4">
          <Metric name="Accuracy" n={after.accuracy} value={pct(after.accuracy.value)} accent foot={`${points(shuffled.value)} vs shuffled control`} />
          <Metric name="₹ / 1,000" n={after.inr_per_1k} value={inr(after.inr_per_1k.value)} accent foot={`vs ${inr(base.inr_per_1k.value)} today`} />
          <Metric name="Stepped up" n={after.rates.escalation} value={pct(after.rates.escalation.value)} foot={auroc ? `confidence AUROC ${auroc.toFixed(3)}` : undefined} />
          <Metric name="Slowest 5%" n={after.latency_ms.p95} value={seconds(after.latency_ms.p95.value)} warn foot={`vs ${seconds(base.latency_ms.p95.value)} today`} />
        </dl>
      </div>
    </section>
  )
}

function Metric({ name, n, value, foot, accent, warn }: { name: string; n: Num; value: string; foot?: string; accent?: boolean; warn?: boolean }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-slate-400">{name}<LabelTag label={n.label} /></dt>
      <dd className={`mt-1 font-display text-[1.75rem] leading-tight font-bold tabular-nums ${accent ? 'text-accent' : warn ? 'text-[var(--tier-m)]' : 'text-slate-50'}`}>{value}</dd>
      {foot && <dd className="mt-0.5 text-xs text-slate-400">{foot}</dd>}
    </div>
  )
}

function rangeText(n: Num): string {
  return n.ci95 ? ` (likely ${points(n.ci95[0])} to ${points(n.ci95[1])})` : ''
}


function Method({ results }: { results: BenchmarkResults }) {
  const { frozen, generated, bootstrap } = results
  const calibrationQuestions = results.calibration.cross_validated.questions
  return (
    <section aria-labelledby="method-heading" className="text-sm text-slate-300">
      <h2 id="method-heading" className="font-semibold text-slate-100">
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
