import type { RoundRecord, Trace } from './api.ts'
import { Basis } from './Explain.tsx'
import { MOVE_WORDS, STOP_WORDS } from './traceGraph.ts'

/**
 * The SNH-AI-02 brief's five stages, shown for one answer: complexity estimator → model/tool graph
 * generation → execution → confidence check → escalation or termination (strategy section 1 asks
 * for these exact names). Each line leads with plain words filled from the trace; the stage's name
 * is beside it, and the code that runs it is in the tooltip. Nothing here is computed beyond
 * counting and rounding what the trace already holds.
 */

type Tier = 'S' | 'M' | 'L'
const TIER_WORDS: Record<Tier, string> = { S: 'small', M: 'medium', L: 'large' }

function pct(p: number): string {
  return `${Math.round(p * 100)}%`
}

function estimatorLine(trace: Trace): string {
  const estimate = trace.estimate
  if (!estimate) return 'Not used: a fixed setup always starts on the same model.'
  const odds = (['S', 'M', 'L'] as const).map((t) => `${TIER_WORDS[t]} ${pct(estimate.p_ok[t])}`).join(', ')
  return estimate.knn_used
    ? `Similar past questions say how likely each model is to get it right: ${odds}.`
    : `No close past question, so a guess from how deep the question is: ${odds}.`
}

function planLine(round: RoundRecord | undefined): string {
  if (!round) return 'No plan was made.'
  const plan = round.plan
  const parts: string[] = []
  if (plan.retrieve) parts.push('search the handbook')
  parts.push(
    `the ${TIER_WORDS[plan.tier]} model answers` +
      (plan.effort === 'high' ? ', thinking harder' : '') +
      (plan.calculator ? ', with the calculator' : ''),
  )
  if (plan.verify) parts.push('double-check')
  const steps = round.nodes.length
  const sentence = parts.join(' → ')
  return `${sentence[0].toUpperCase()}${sentence.slice(1)} (${steps} step${steps === 1 ? '' : 's'}).`
}

function confidenceLine(trace: Trace): string {
  const scored = trace.rounds.filter((r) => r.p_correct !== null && r.p_correct !== undefined)
  if (scored.length === 0) return 'Not scored: a fixed setup judges nothing.'
  return scored
    .map((r) => {
      const needs = r.threshold === null || r.threshold === undefined ? '' : ` (needs ${pct(r.threshold)})`
      return `${pct(r.p_correct!)} sure${needs}`
    })
    .join(', then ')
}

function endLine(trace: Trace): string {
  const moves = trace.rounds
    .slice(1)
    .map((r) => (r.plan.move ? MOVE_WORDS[r.plan.move] : 'another round'))
  const last = trace.rounds[trace.rounds.length - 1]
  const reason = last?.stop_reason
  const ending =
    last?.decision === 'stop'
      ? `stopped${reason ? ` at the ${STOP_WORDS[reason]}` : ''} and gave its surest answer, marked unsure`
      : 'answered'
  if (moves.length === 0) return `No step up: ${ending}.`
  return `Stepped up ${moves.length === 1 ? 'once' : `${moves.length} times`} (${moves.join(', then ')}), then ${ending}.`
}

const STAGES = [
  {
    name: 'Complexity estimator',
    plain: 'How hard it looked',
    tip: 'kNN over the 60 labelled calibration questions gives each model size a chance of being right (estimator/knn.py).',
  },
  {
    name: 'Model/tool graph generation',
    plain: 'What it planned',
    tip: 'Fixed rules compile the first round into a graph of typed steps; no model decides the route (planner/compiler.py).',
  },
  {
    name: 'Execution',
    plain: 'What it ran',
    tip: 'An asyncio executor runs the graph layer by layer, checking the budget before every step (executor/runner.py).',
  },
  {
    name: 'Confidence check',
    plain: 'How sure it was',
    tip: 'A calibrated logistic regression over 14 signals gives p̂; the answer stands when p̂ ≥ τ (confidence/).',
  },
  {
    name: 'Escalation or termination',
    plain: 'Step up or stop',
    tip: 'The ladder takes the next affordable move within the cost, time, call and escalation caps, or stops (planner/ladder.py, planner/budget.py).',
  },
] as const

/** The five stages of the brief for one answer, each in plain words from its trace. */
export function StageList({ trace }: { trace: Trace }) {
  const steps = trace.rounds.reduce((n, r) => n + r.nodes.length, 0)
  const calls = trace.totals.model_calls
  const rounds = trace.rounds.length
  const lines = [
    <>{estimatorLine(trace)}</>,
    <>{planLine(trace.rounds[0])}</>,
    <>
      {steps} steps in {rounds} round{rounds === 1 ? '' : 's'}, {calls} model call{calls === 1 ? '' : 's'},{' '}
      {(trace.totals.latency_ms / 1000).toFixed(1)} s
      <Basis kind="measured" />
    </>,
    <>{confidenceLine(trace)}.</>,
    <>{endLine(trace)}</>,
  ]
  return (
    <section aria-labelledby={`stages-${trace.id}`} className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
      <h3 id={`stages-${trace.id}`} className="text-sm font-semibold">
        The five stages
      </h3>
      <ol className="mt-1.5 space-y-1.5 text-sm">
        {STAGES.map((stage, i) => (
          <li key={stage.name} className="flex gap-2">
            <span aria-hidden="true" className="w-4 shrink-0 text-right text-slate-400 tabular-nums">
              {i + 1}
            </span>
            <span className="min-w-0">
              <span className="font-medium">{stage.plain}</span>{' '}
              <span title={stage.tip} className="cursor-help text-xs text-slate-500 dark:text-slate-400">
                ({stage.name})
              </span>
              <span className="block text-slate-700 dark:text-slate-200">{lines[i]}</span>
            </span>
          </li>
        ))}
      </ol>
    </section>
  )
}
