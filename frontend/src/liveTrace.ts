import type { NodeRecord, RoundRecord, Trace } from './api.ts'

/**
 * The graph while a request is still running (added 8 Dec). POST /v1/route/stream sends each step
 * as it starts and ends (backend app/events.py); this folds those events into a partial Trace,
 * so the existing graph, labels and inspector draw it without knowing it is live. When the stream
 * ends, the Playground swaps it for the saved trace, which holds exactly the same steps.
 *
 * - A step that has started but not ended has t_end_ms = Infinity, so the graph shows it running.
 * - `clock` is the latest server time any event mentioned: every finished step is before it and
 *   every running step after its start, which is all the graph needs to colour them.
 * - The transcription and the analyzer belong to round 0 but come before its plan; until the plan
 *   arrives, round 0 has a placeholder plan that no label reads for those two steps.
 */

export type Live = { trace: Trace; clock: number }
export type LiveEvent = { name: string; data: Record<string, unknown> }

const PLACEHOLDER_PLAN: RoundRecord['plan'] = {
  round: 0, tier: 'S', effort: null, retrieve: false, web_search: false, calculator: false, verify: false, sample: false, reason: '',
}

/** An empty live trace for one question; `image` only changes the graph's "with image" labels. */
export function startLive(query: string, preference: Trace['preference'], image: boolean): Live {
  return {
    clock: 0,
    trace: {
      id: 'live',
      created_at: new Date().toISOString(),
      query,
      preference,
      mode: 'adaptive',
      analysis: {
        intent: 'other', domain: '', risk: 'low', modality: image ? 'image' : 'text', needs_retrieval: false,
        needs_calculation: false, needs_fresh_info: false, reasoning_depth: 1, source: 'rules',
      },
      estimate: null,
      rounds: [],
      answer: '',
      confidence: null,
      low_confidence: false,
      recorded: false,
      sabotaged: false,
      handoff: false,
      pii_masked: 0,
      totals: { cost_usd: 0, tokens_in: 0, tokens_out: 0, latency_ms: 0, model_calls: 0, router_overhead_ms: 0, router_overhead_usd: 0 },
      receipt: null,
      answer_round: 0,
    },
  }
}

function emptyRound(plan: RoundRecord['plan']): RoundRecord {
  return { plan, nodes: [], answer: null, final: null, signals: {}, p_correct: null, decision: null, stop_reason: null }
}

/** The live trace after one more event. Unknown events change nothing. */
export function applyEvent(live: Live, { name, data }: LiveEvent): Live {
  const rounds = live.trace.rounds.map((r) => ({ ...r, nodes: [...r.nodes] }))
  let clock = live.clock
  const roundAt = (n: number): RoundRecord => {
    while (rounds.length <= n) rounds.push(emptyRound({ ...PLACEHOLDER_PLAN, round: rounds.length }))
    return rounds[n]
  }

  if (name === 'round_start') {
    const plan = data.plan as RoundRecord['plan']
    roundAt(plan.round).plan = plan
  } else if (name === 'round_end') {
    const round = roundAt(data.round as number)
    round.decision = data.decision as RoundRecord['decision']
    round.p_correct = data.p_correct as number | null
    round.threshold = data.threshold as number | null
    round.stop_reason = data.stop_reason as RoundRecord['stop_reason']
  } else if (name === 'node_start') {
    const started = data.t_start_ms as number
    const record: NodeRecord = {
      id: data.id as string,
      type: data.type as NodeRecord['type'],
      round: data.round as number,
      deps: data.deps as string[],
      tier: data.tier as NodeRecord['tier'],
      t_start_ms: started,
      t_end_ms: Number.POSITIVE_INFINITY,
      status: 'ok',
      tokens_in: 0, tokens_out: 0, reasoning_tokens: 0, cost_usd: 0, model_calls: 0,
      cached: false, usage_estimated: false, summary: 'running…', sabotaged: false,
    }
    roundAt(record.round).nodes.push(record)
    clock = Math.max(clock, started)
  } else if (name === 'node_done') {
    const record = data as unknown as NodeRecord
    const nodes = roundAt(record.round).nodes
    const at = nodes.findIndex((n) => n.id === record.id)
    if (at >= 0) nodes[at] = record
    else nodes.push(record) // a calculator call is reported once it has ended
    clock = Math.max(clock, record.t_start_ms, record.t_end_ms)
  } else {
    return live
  }
  return { clock, trace: { ...live.trace, rounds } }
}
