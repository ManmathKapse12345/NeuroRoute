import type { ReactNode } from 'react'
import type { Trace } from './api.ts'
import { Basis } from './Explain.tsx'
import { MOVE_WORDS, modelName } from './traceGraph.ts'

/** Every field of one answer's record, read from its trace; nothing here is recomputed. */

const TIER_WORDS = { S: 'small', M: 'medium', L: 'large' } as const

export function FullReceipt({ trace, open = false }: { trace: Trace; open?: boolean }) {
  const nodes = trace.rounds.flatMap((r) => r.nodes)
  const answerModel = (round: number) => {
    const r = trace.rounds[round]
    const node = r?.nodes.find((n) => n.type === 'generate' || n.type === 'sample')
    return r ? `${TIER_WORDS[r.plan.tier]} (${modelName(node?.model) || 'no model answered'})` : 'none'
  }
  const a = trace.analysis
  const searches = nodes.filter((n) => n.type === 'retrieve')
  const tools = nodes.filter((n) => n.type === 'tool_call')
  const checks = nodes.filter((n) => n.type === 'verify')
  const moves = trace.rounds.flatMap((r) => (r.plan.move ? [MOVE_WORDS[r.plan.move]] : []))
  const receipt = trace.receipt

  const rows: [string, ReactNode][] = [
    ['Request id', <code className="break-all">{trace.id}</code>],
    ['How hard it looked', `${a.intent.replace('_', ' ')}, ${a.risk} risk, reasoning depth ${a.reasoning_depth} of 5`],
    ['First model', answerModel(0)],
    ['Final model', answerModel(trace.answer_round)],
    [
      'Execution graph',
      <a href={`/trace/${trace.id}`} className="text-accent underline underline-offset-2">
        {nodes.length} steps in {trace.rounds.length} round{trace.rounds.length === 1 ? '' : 's'}
      </a>,
    ],
    ['Handbook search', searches.length ? searches.map((n) => `${n.chunks?.length ?? 0} passages`).join(', ') : 'not used'],
    ['Tools', tools.length ? tools.map((n) => `calculator: ${n.output ?? n.summary}`).join('; ') : 'none called'],
    [
      'Second-model check',
      checks.length
        ? checks.map((n) => `round ${n.round + 1}: ${n.verdict?.verdict ?? n.status.replace('_', ' ')}`).join('; ')
        : 'not run',
    ],
    ['Stepped up', moves.length ? moves.join(', then ') : 'no'],
    ['Ended', trace.low_confidence ? 'marked unsure' : 'accepted'],
    [
      'Cost',
      <>
        ${trace.totals.cost_usd.toFixed(6)}
        <Basis kind="estimated" />
      </>,
    ],
    [
      'Fixed pipeline would cost',
      receipt ? (
        <>
          ${receipt.fixed_cost_usd.toFixed(6)}
          <Basis kind="estimated" />
        </>
      ) : (
        'not estimated'
      ),
    ],
    [
      'Difference',
      receipt
        ? receipt.saved_pct >= 0
          ? `saved ${receipt.saved_pct.toFixed(0)}% (derived from the two costs)`
          : `cost ${Math.abs(receipt.saved_pct).toFixed(0)}% more (derived from the two costs)`
        : 'not estimated',
    ],
    [
      'Time',
      <>
        {(trace.totals.latency_ms / 1000).toFixed(2)} s
        <Basis kind="measured" />
        {trace.recorded && ' on the recorded run'}
      </>,
    ],
  ]

  return (
    <details open={open} className="rounded-lg border border-slate-800">
      <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Full receipt</summary>
      <dl className="px-3 pb-2 text-sm">
        {rows.map(([name, value]) => (
          <div key={name} className="grid gap-x-3 border-t border-slate-800 py-1.5 sm:grid-cols-[11rem_minmax(0,1fr)]">
            <dt className="text-slate-400">{name}</dt>
            <dd className="min-w-0 break-words tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </details>
  )
}
