import { Graph, layout } from '@dagrejs/dagre'
import { MarkerType, type BuiltInEdge, type Node } from '@xyflow/react'
import type { NodeRecord, RoundRecord, Trace } from './api.ts'

/**
 * Turns a trace into the graph the replay draws (blueprint section 10): one column per round, left
 * to right; inside a round, its steps top to bottom as dagre lays them out from their `deps`. A
 * step that depends on a step of an earlier round is where the ladder escalated, so that edge is
 * dashed and named by the move it made, and it bends in the gap before its round's column, so it
 * never crosses a step. Everything shown comes from the trace itself.
 */

export const STEP_WIDTH = 212
export const STEP_HEIGHT = 58
const ROUND_GAP = 104 // between round columns: room for an escalation edge and its label
const RANK_GAP = 26 // between a step and the next one down
const SIDE_GAP = 14 // between steps side by side (a calculator call next to a double-check)

type Tier = 'S' | 'M' | 'L'
type Move = NonNullable<RoundRecord['plan']['move']>
type StopReason = NonNullable<RoundRecord['stop_reason']>

export type Phase = 'waiting' | 'running' | 'done'

export type StepData = {
  record: NodeRecord
  title: string // plain words
  detail: string // the model underneath, or what the step found
  tip: string // the technical details, for the tooltip
  tier: Tier | null // set on the steps where a model answered
  escalated?: boolean // a round's closing check that sent the request on
  untraced?: string // the number check's finding on this round, in words (added 7 Dec)
  phase: Phase // where the replay's clock is
  selected?: boolean // the step the Trace page's inspector shows
}
export type StepNode = Node<StepData, 'step'>

/** What the ladder did between two rounds, in plain words (blueprint 6.11). */
export const MOVE_WORDS: Record<Move, string> = {
  retrieval: 'search the handbook',
  calculator: 'add the calculator',
  tier_M: 'medium model',
  effort_high: 'think harder',
  tier_L: 'large model',
  sample: 'ask again',
}

export const STOP_WORDS: Record<StopReason, string> = {
  budget_cost: 'cost cap',
  budget_time: 'time cap',
  max_calls: 'model-call cap',
  max_escalations: 'escalation cap',
  ladder_exhausted: 'nothing left to try',
}

export const STATUS_WORDS: Record<NodeRecord['status'], string> = {
  ok: '',
  error: ' (failed)',
  timeout: ' (timed out)',
  skipped_budget: ' (skipped)',
}

export const TIER_WORDS: Record<Tier, string> = { S: 'Small model', M: 'Medium model', L: 'Large model' }

/** "openrouter/openai/gpt-oss-120b" -> "gpt-oss-120b": the name a judge would recognise. */
export function modelName(model: string | null | undefined): string {
  return model ? (model.split('/').pop() ?? model) : ''
}

function scored(p: number | null, tau: number | null | undefined): string {
  if (p === null) return ''
  const needed = tau === null || tau === undefined ? '' : `, needs ${Math.round(tau * 100)}%`
  return `scored ${Math.round(p * 100)}%${needed}`
}

/** The confidence check that ends each round: the round's decision, in plain words. */
function judged(round: RoundRecord): { title: string; detail: string } {
  const detail = scored(round.p_correct, round.threshold)
  switch (round.decision) {
    case 'accept':
      return { title: 'Passed the bar: answered', detail }
    case 'escalate':
      return { title: 'Below the bar', detail }
    case 'stop':
      return {
        title: 'Stopped, flagged unsure',
        detail: round.stop_reason ? `${STOP_WORDS[round.stop_reason]}; ${detail}` : detail,
      }
    default:
      return { title: 'Answer ready', detail } // a fixed run judges nothing
  }
}

/** The number check's finding, when it found a figure in no source (added 7 Dec). */
export function untracedWords(round: RoundRecord): string | null {
  const values = round.number_check?.untraced ?? []
  if (values.length === 0) return null
  return `${values.map((v) => v.toLocaleString('en-IN')).join(', ')} isn't in ${placesWords(round.number_check?.sources ?? [])}`
}

const PLACE_WORDS = { question: 'the question', handbook: 'the handbook pages', calculator: "the calculator's result" } as const

function placesWords(sources: (keyof typeof PLACE_WORDS)[]): string {
  const names = sources.map((s) => PLACE_WORDS[s])
  return names.length <= 1 ? (names[0] ?? 'any source') : `${names.slice(0, -1).join(', ')} or ${names.at(-1)}`
}

function describe(record: NodeRecord, round: RoundRecord, image = false): Omit<StepData, 'record' | 'tip' | 'phase'> {
  const model = modelName(record.model) + (record.fallback_from ? ' (fallback)' : '')
  switch (record.type) {
    case 'transcribe':
      return { title: 'Listened to the question', detail: [record.summary, model].filter(Boolean).join(' · '), tier: null }
    case 'rewrite':
      // A follow-up (added 8 Dec): the small model read the conversation to make it a standalone question.
      return { title: 'Read the conversation', detail: [record.summary, model].filter(Boolean).join(' · '), tier: null }
    case 'analyze':
      // While the live graph is drawn (added 8 Dec) a running step has no end and no model yet.
      return { title: 'Read the question', detail: record.t_end_ms === Number.POSITIVE_INFINITY ? 'running…' : model || 'rules only', tier: null }
    case 'retrieve':
      return { title: 'Searched the handbook', detail: record.summary, tier: null }
    case 'web_search':
      return { title: 'Searched the web', detail: record.summary, tier: null }
    case 'generate': {
      const tier = record.tier ?? round.plan.tier
      const effort = round.plan.effort === 'high' ? ' · thinking harder' : ''
      // An image question (added 7 Dec): the picture went to this model with the text.
      return { title: `${TIER_WORDS[tier]} answered${image ? ' · with image' : ''}`, detail: model + effort, tier }
    }
    case 'sample':
      return { title: 'Asked again', detail: model, tier: record.tier ?? round.plan.tier }
    case 'tool_call':
      return { title: 'Calculator', detail: record.summary, tier: null }
    case 'verify':
      return record.status === 'ok'
        ? { title: `Second model said: ${record.summary}`, detail: model + (image ? ' · saw the image' : ''), tier: null }
        : { title: 'Second-model check', detail: record.summary, tier: null }
    case 'finalize': {
      const untraced = untracedWords(round)
      return { ...judged(round), tier: null, escalated: round.decision === 'escalate', ...(untraced ? { untraced } : {}) }
    }
  }
}

function tooltip(record: NodeRecord): string {
  const lines = [`${record.id} · ${record.type} · ${record.status}`]
  if (record.model) {
    lines.push(record.fallback_from ? `${record.model} (fallback from ${record.fallback_from})` : record.model)
  }
  if (record.model_calls) {
    lines.push(
      `${record.tokens_in.toLocaleString()} tokens in, ${record.tokens_out.toLocaleString()} out · ` +
        `${record.model_calls} model call${record.model_calls === 1 ? '' : 's'}${record.cached ? ' (cached)' : ''}`,
    )
    lines.push(`$${record.cost_usd.toFixed(5)} (estimated at list price)`)
  }
  if (Number.isFinite(record.t_end_ms)) lines.push(`${((record.t_end_ms - record.t_start_ms) / 1000).toFixed(2)} s (measured)`)
  else lines.push('still running')
  if (record.summary) lines.push(record.summary)
  if (record.error) lines.push(`error: ${record.error}`)
  return lines.join('\n')
}

/** Where the replay's clock is, for one step. */
export function phaseAt(record: NodeRecord, clockMs: number): Phase {
  if (clockMs < record.t_start_ms) return 'waiting'
  return clockMs < record.t_end_ms ? 'running' : 'done'
}

/** The last moment anything happened: where the replay ends. */
export function traceEnd(trace: Trace): number {
  const ends = trace.rounds.flatMap((round) => round.nodes.map((n) => n.t_end_ms))
  return Math.max(trace.totals.latency_ms, ...ends, 0)
}

export function buildGraph(trace: Trace): { nodes: StepNode[]; edges: BuiltInEdge[] } {
  const roundOf = new Map<string, number>()
  trace.rounds.forEach((round, r) => round.nodes.forEach((n) => roundOf.set(n.id, r)))

  const nodes: StepNode[] = []
  const edges: BuiltInEdge[] = []
  const placed = new Map<string, number>() // step id -> its left edge
  let left = 0
  trace.rounds.forEach((round, r) => {
    const g = new Graph()
    g.setGraph({ rankdir: 'TB', ranksep: RANK_GAP, nodesep: SIDE_GAP, marginx: 0, marginy: 0 })
    g.setDefaultEdgeLabel(() => ({}))
    for (const n of round.nodes) g.setNode(n.id, { width: STEP_WIDTH, height: STEP_HEIGHT })
    for (const n of round.nodes) {
      for (const dep of n.deps) if (roundOf.get(dep) === r) g.setEdge(dep, n.id)
    }
    layout(g)

    for (const record of round.nodes) {
      const { x = 0, y = 0 } = g.node(record.id) // dagre gives the centre
      const at = left + x - STEP_WIDTH / 2
      placed.set(record.id, at)
      nodes.push({
        id: record.id,
        type: 'step',
        position: { x: at, y: y - STEP_HEIGHT / 2 },
        width: STEP_WIDTH,
        height: STEP_HEIGHT,
        data: { record, ...describe(record, round, trace.analysis.modality === 'image'), tip: tooltip(record), phase: 'done' },
      })
      for (const dep of record.deps) {
        const from = roundOf.get(dep)
        if (from === undefined) continue // a step the trace doesn't hold: nothing to draw
        const arrow = { type: MarkerType.ArrowClosed, width: 16, height: 16 }
        const id = `${dep}->${record.id}`
        if (from === r) {
          edges.push({ id, source: dep, target: record.id, sourceHandle: 'bottom', targetHandle: 'top', type: 'straight', markerEnd: arrow })
          continue
        }
        // An escalation: from the right of the earlier round's step to the left of this one,
        // bending halfway across the gap before this round's column.
        const sourceRight = (placed.get(dep) ?? 0) + STEP_WIDTH
        const span = at - sourceRight
        const bend = span > 0 ? (left - ROUND_GAP / 2 - sourceRight) / span : 0.5
        const move = round.plan.move
        edges.push({
          id,
          source: dep,
          target: record.id,
          sourceHandle: 'right',
          targetHandle: 'left',
          type: 'smoothstep',
          pathOptions: { stepPosition: Math.min(Math.max(bend, 0), 1), borderRadius: 6 },
          label: move ? MOVE_WORDS[move] : undefined,
          style: { strokeDasharray: '6 4' },
          markerEnd: arrow,
        })
      }
    }
    left += (g.graph().width ?? STEP_WIDTH) + ROUND_GAP
  })
  return { nodes, edges }
}

