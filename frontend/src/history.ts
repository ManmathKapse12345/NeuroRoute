import type { Trace } from './api.ts'

/**
 * This browser's recent receipts. Kept in localStorage on purpose: the API's list of runs (GET /v1/traces)
 * has no question text, so other visitors' questions stay private (nothing else masks them). The numbers are
 * copied from each trace as the API returned it.
 */

export type Entry = {
  id: string
  question: string
  at: string
  costUsd: number
  fixedCostUsd: number | null
  latencyMs: number
  tier: string
  unsure: boolean
  doubleChecked: boolean
  recorded: boolean
  sabotaged: boolean
}

const KEY = 'neuroroute.receipts'
const KEEP = 20

export function readHistory(): Entry[] {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(KEY) ?? '[]')
    return Array.isArray(stored) ? (stored as Entry[]) : []
  } catch {
    return [] // private window or blocked storage: the page works without history
  }
}

export function remember(trace: Trace): Entry[] {
  const entry: Entry = {
    id: trace.id,
    question: trace.query,
    at: trace.created_at,
    costUsd: trace.totals.cost_usd,
    fixedCostUsd: trace.receipt?.fixed_cost_usd ?? null,
    latencyMs: trace.totals.latency_ms,
    tier: trace.rounds[trace.answer_round]?.plan.tier ?? '',
    unsure: trace.low_confidence,
    doubleChecked: trace.rounds[trace.answer_round]?.nodes.some((node) => node.type === 'verify' && node.status === 'ok' && node.verdict?.verdict === 'correct') ?? false,
    recorded: trace.recorded ?? false,
    sabotaged: trace.sabotaged ?? false,
  }
  const next = [entry, ...readHistory().filter((e) => e.id !== entry.id)].slice(0, KEEP)
  try {
    localStorage.setItem(KEY, JSON.stringify(next))
  } catch {
    // not stored; the list just won't survive a reload
  }
  return next
}
