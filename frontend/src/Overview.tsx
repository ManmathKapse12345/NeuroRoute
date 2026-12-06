import { useEffect, useState } from 'react'
import { fetchExamples, type Example } from './api.ts'
import { BASELINE, BREAK_IT, CHECKS, MEDIUM, NEUROROUTE, RESULTS } from './evidence.ts'
import { inr, pct, pctRange, points, seconds } from './results.ts'
import { Panel, Tag, PageHeading } from './ui.tsx'

/**
 * The landing page: hero with orchestration visualization, cost comparison,
 * three demo scenarios, architecture explanation, benchmark evidence, and CTA.
 * All numbers come from the frozen benchmark (evidence.ts).
 */
export default function Overview() {
  return (
    <>
      {/* Hero with orchestration visualization */}
      <section aria-labelledby="hero" className="grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <div>
          <PageHeading
            title="Your support bot pays the big model's price for every question."
          >
            Priya, a backend engineer, sends every customer question to one frontier model. NeuroRoute gives
            each question the cheapest plan likely to get it right: which model, whether to search the
            handbook, calculate or double-check.
          </PageHeading>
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
        <OrchestrationViz />
      </section>

      {/* Cost comparison - prominent Bill component */}
      <Bill />

      {/* Three demo scenario cards */}
      <DemoScenarios />

      {/* 5-step architecture explanation */}
      <ArchitectureSteps />

      {/* Benchmark evidence CTA */}
      <BenchmarkEvidenceCTA />
    </>
  )
}

/** Plain-language map of the routing stages; the final escalation is conditional. */
function OrchestrationViz() {
  const stages = [
    { label: 'Analyze', detail: 'Estimate question difficulty.', color: 'var(--tier-s)' },
    { label: 'Plan', detail: 'Choose a model, search and tools.', color: 'var(--tier-m)' },
    { label: 'Run', detail: 'Execute the selected plan.', color: 'var(--tier-l)' },
    { label: 'Check', detail: 'Score how likely the answer is right.', color: 'var(--color-accent)' },
    { label: 'Step up or stop', detail: 'Escalate if unsure; stop at a limit.', color: 'var(--color-violet-accent)' },
  ] as const

  return (
    <section aria-labelledby="orch-viz" className="panel min-w-0 p-4 sm:p-6">
      <h2 id="orch-viz" className="text-base font-semibold">One request, five stages</h2>
      <ol className="mt-4 grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-5" aria-label="NeuroRoute request stages">
        {stages.map((stage, index) => (
          <li
            key={stage.label}
            className="min-w-0 rounded-lg border border-slate-800 bg-slate-950/60 p-3"
            style={{ borderTopColor: stage.color }}
          >
            <span className="font-mono text-xs text-slate-500">0{index + 1}</span>
            <h3 className="mt-1 text-sm font-semibold leading-5" style={{ color: stage.color }}>
              {stage.label}
            </h3>
            <p className="mt-1 text-xs leading-5 text-slate-400">{stage.detail}</p>
          </li>
        ))}
      </ol>
      <p className="mt-4 text-sm leading-6 text-slate-400">
        NeuroRoute chooses each plan from the question and similar past runs. A low score can trigger
        another model; if a configured limit is reached, the answer is marked unsure.
      </p>
    </section>
  )
}

/**
 * Enhanced cost comparison: the same test questions, before and after.
 * Shows baseline (large), medium, and NeuroRoute balanced with visual bars.
 */
function Bill() {
  const rows = [
    { config: BASELINE, name: "Large model + handbook (Priya's pipeline today)", barColor: 'var(--fixed)', accentColor: 'var(--slate-500)' },
    { config: MEDIUM, name: 'Medium model + handbook, always', barColor: 'var(--tier-m)', accentColor: 'var(--tier-m)' },
    { config: NEUROROUTE, name: 'NeuroRoute, balanced', barColor: 'var(--nr-balanced)', accentColor: 'var(--accent)' },
  ] as const
  const most = Math.max(...rows.map((r) => r.config.inr_per_1k.value ?? 0))
  const vs = NEUROROUTE.vs_baseline

  return (
    <Panel
      id="cost"
      title="Cost per 1,000 questions"
      note={<>The same {RESULTS.questions} test questions, answered by each setup. <Tag tip={RESULTS.labels.estimated}>{NEUROROUTE.inr_per_1k.label}</Tag> <Tag tip={RESULTS.labels.measured}>{NEUROROUTE.accuracy.label}</Tag>.</>}
    >
      <ul className="space-y-5" role="list">
        {rows.map(({ config, name, barColor, accentColor }) => (
          <li key={name} className="group">
            <div className="flex items-baseline justify-between gap-3 flex-wrap">
              <span className="text-sm text-slate-300 min-w-[200px]">{name}</span>
              <span className="text-2xl sm:text-3xl font-semibold tabular-nums text-slate-100" style={{ color: accentColor }}>
                {inr(config.inr_per_1k.value)}
              </span>
            </div>
            <div className="mt-2 relative h-4 rounded-full bg-slate-800 overflow-hidden">
              <div
                className="h-full rounded-full transition-all duration-700 ease-out"
                style={{
                  width: `${((config.inr_per_1k.value ?? 0) / most) * 100}%`,
                  background: barColor,
                }}
                role="img"
                aria-label={`${name}: ${inr(config.inr_per_1k.value)} per 1,000 questions`}
              />
            </div>
            <p className="mt-2 text-sm text-slate-400">
              Answered correctly: <strong className="tabular-nums text-slate-100">{pct(config.accuracy.value)}</strong>{' '}
              <Tag tip={RESULTS.labels.measured}>{config.accuracy.label}</Tag>
              <span className="text-slate-500"> likely {pctRange(config.accuracy.ci95)}</span>
            </p>
          </li>
        ))}
      </ul>
      {vs && (
        <div className="mt-5 pt-4 border-t border-slate-800 rounded-lg bg-slate-800/30 p-4">
          <div className="grid gap-3 sm:grid-cols-3 text-center">
            <div>
              <p className="text-2xl font-semibold text-accent">{pct(vs.cost_ratio.value, 0)}</p>
              <p className="text-xs text-slate-400">cost vs. large model</p>
              <p className="text-[10px] text-slate-500 mt-1">
                <Tag>{vs.cost_ratio.label}</Tag> likely {pctRange(vs.cost_ratio.ci95)}
              </p>
            </div>
            <div className="border-l border-slate-700 pl-4">
              <p className="text-2xl font-semibold text-emerald-400">{points(vs.accuracy_diff.value)}</p>
              <p className="text-xs text-slate-400">accuracy change</p>
              <p className="text-[10px] text-slate-500 mt-1">
                <Tag>{vs.accuracy_diff.label}</Tag> likely {points(vs.accuracy_diff.ci95?.[0] ?? 0)} to {points(vs.accuracy_diff.ci95?.[1] ?? 0)}
              </p>
            </div>
            <div className="border-l border-slate-700 pl-4">
              <p className="text-2xl font-semibold text-amber-400">{seconds(NEUROROUTE.latency_ms.p95.value)}</p>
              <p className="text-xs text-slate-400">P95 latency</p>
              <p className="text-[10px] text-slate-500 mt-1">
                vs {seconds(BASELINE.latency_ms.p95.value)} <Tag>{NEUROROUTE.latency_ms.p95.label}</Tag>
              </p>
            </div>
          </div>
          <p className="mt-3 text-sm text-slate-300 max-w-2xl">
            Against the medium model, NeuroRoute cost more for the same share correct on this benchmark.
            <Tag tip={CHECKS.label_meaning}>{CHECKS.label}</Tag>
          </p>
        </div>
      )}
    </Panel>
  )
}

/**
 * Three demo scenario cards linking to the Playground with pre-filled examples.
 * Each card shows the scenario, expected behavior, and a "Try it" link.
 */
function DemoScenarios() {
  const [scenarios, setScenarios] = useState<Example[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    fetchExamples(controller.signal)
      .then((items) => { setScenarios(items); setError(false) })
      .catch(() => { if (!controller.signal.aborted) setError(true) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [])


  return (
    <Panel
      id="demos"
      title="Try a configured example"
      note="Each card opens the Playground with a pre-filled question. Watch the live execution graph replay the actual trace."
    >
      {loading && <p className="text-sm text-slate-400">Loading configured examples…</p>}
      {error && <p role="alert" className="text-sm text-amber-300">Examples could not be loaded from the API.</p>}
      {!loading && !error && scenarios.length === 0 && <p className="text-sm text-slate-400">No examples are configured.</p>}
      <div className="grid min-w-0 gap-4 sm:grid-cols-3">
        {scenarios.map((s) => (
          <article
            key={s.id}
            className="group min-w-0 panel p-4 hover:border-accent/50 transition-colors"
          >
            <div className="flex items-start gap-3">
              <div className="flex-1 min-w-0">
                <h3 className="font-semibold text-slate-100">{s.label}</h3>
                <p className="mt-1 text-sm text-slate-400 truncate">"{s.question}"</p>
              </div>
            </div>
            <a
              href={`/playground?example=${encodeURIComponent(s.id)}`}
              className="btn-quiet mt-4 w-full text-center group-hover:border-accent group-hover:text-accent transition-colors"
            >
              Try this scenario →
            </a>
          </article>
        ))}
      </div>
    </Panel>
  )
}

/**
 * The 5-step architecture explanation, kept from the original design.
 */
function ArchitectureSteps() {
  const STEPS: [string, string][] = [
    ['Size it up', 'How hard does it look, going by similar past questions?'],
    ['Plan', 'Pick a model size, handbook search, calculator and double-check.'],
    ['Run', 'Run those steps within caps on cost, time and model calls.'],
    ['Check', 'Score how likely the answer is to be right.'],
    ['Step up or stop', 'Low score: take a stronger step. At a cap: answer, marked unsure.'],
  ]

  return (
    <Panel
      id="how"
      title="What happens to each question"
      note="Five steps, in order. The route is chosen by code from the question's labels and similar past questions."
    >
      <ol className="grid gap-px overflow-hidden rounded-lg bg-slate-800 sm:grid-cols-5" role="list">
        {STEPS.map(([name, text], i) => (
          <li key={name} className="bg-slate-950 p-4 group">
            <div className="flex items-center gap-2">
              <span className="text-accent tabular-nums font-mono text-lg">{i + 1}</span>
              <h4 className="text-sm font-semibold text-slate-100">{name}</h4>
            </div>
            <p className="mt-2 text-sm text-slate-400">{text}</p>
          </li>
        ))}
      </ol>
    </Panel>
  )
}

/**
 * Benchmark evidence CTA: summarizes key proof points and links to Benchmark and Safety pages.
 */
function BenchmarkEvidenceCTA() {
  const vs = NEUROROUTE.vs_baseline
  const own = CHECKS.own_trace

  return (
    <section aria-labelledby="evidence" className="panel p-4 sm:p-6">
      <h2 id="evidence" className="text-lg font-semibold text-center mb-4">
        The evidence behind the claims
      </h2>
      <div className="grid gap-4 md:grid-cols-3 text-center">
        <div className="bg-slate-800/50 rounded-xl p-4">
          <p className="text-3xl font-semibold text-accent">{pct(vs?.cost_ratio.value ?? 0)}</p>
          <p className="text-sm text-slate-300 mt-1">cost vs. large model + handbook</p>
          <p className="text-[10px] text-slate-500 mt-1"><Tag>{vs?.cost_ratio.label}</Tag></p>
        </div>
        <div className="bg-slate-800/50 rounded-xl p-4">
          <p className="text-3xl font-semibold text-emerald-400">{own.final_right} / {own.questions}</p>
          <p className="text-sm text-slate-300 mt-1">final answers correct</p>
          <p className="text-[10px] text-slate-500 mt-1"><Tag>{CHECKS.label}</Tag></p>
        </div>
        <div className="bg-slate-800/50 rounded-xl p-4">
          <p className="text-3xl font-semibold text-violet-accent">{BREAK_IT.overall.caught} / {BREAK_IT.overall.n}</p>
          <p className="text-sm text-slate-300 mt-1">corrupted answers caught</p>
          <p className="text-[10px] text-slate-500 mt-1"><Tag>{BREAK_IT.label}</Tag></p>
        </div>
      </div>
      <div className="mt-6 flex flex-wrap justify-center gap-3">
        <a href="/benchmark" className="btn-primary">
          Full benchmark →
        </a>
        <a href="/safety" className="btn-quiet">
          Safety &amp; failure modes →
        </a>
      </div>
      <p className="mt-4 text-xs text-slate-500 text-center max-w-2xl mx-auto">
        Frozen on 4 Dec 2026 from commit cab5678. Dataset sha256 d62d49f03f51. Every number is measured
        or estimated from the same {RESULTS.questions} test questions — nothing is simulated or projected here.
      </p>
    </section>
  )
}
