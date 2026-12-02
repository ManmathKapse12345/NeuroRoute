/**
 * Calls to the NeuroRoute API. The base URL comes from VITE_API_URL at build time (set it in
 * Vercel's project settings); without it the UI talks to a local API.
 */
export const API_URL: string = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(
  /\/+$/,
  '',
)

export type Health = { status: string; version: string; commit: string }

/** GET /health: a liveness check that calls no model. */
export async function fetchHealth(signal: AbortSignal): Promise<Health> {
  const response = await fetch(`${API_URL}/health`, { signal })
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`)
  }
  return (await response.json()) as Health
}

/** One turn of the support chat, in OpenAI's message format. */
export type ChatTurn = { role: 'user' | 'assistant'; content: string }

/** What the chat keeps from one /v1/chat/completions reply. */
export type ChatReply = {
  answer: string
  traceId: string | null
  tier: string | null
  costUsd: number | null
  singleTurn: boolean // the API answered the last question only (X-NeuroRoute-Note: single-turn)
}

/**
 * POST /v1/chat/completions, the same request Priya's OpenAI SDK app sends (feature F1).
 * NeuroRoute's own numbers come back in X-NeuroRoute-* headers, which the API exposes to the
 * browser through CORS.
 */
export async function sendChat(turns: ChatTurn[], signal: AbortSignal): Promise<ChatReply> {
  const response = await fetch(`${API_URL}/v1/chat/completions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model: 'neuroroute-balanced', messages: turns }),
    signal,
  })
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Error(errorMessage(body) ?? `HTTP ${response.status}`)
  }
  const completion = body as { choices: { message: { content: string | null } }[] }
  const cost = response.headers.get('X-NeuroRoute-Cost-USD')
  return {
    answer: completion.choices[0]?.message.content ?? '',
    traceId: response.headers.get('X-NeuroRoute-Trace'),
    tier: response.headers.get('X-NeuroRoute-Tier'),
    costUsd: cost === null ? null : Number(cost),
    singleTurn: response.headers.get('X-NeuroRoute-Note') === 'single-turn',
  }
}

/** The message in an error reply: OpenAI's format ({error: {message}}) or FastAPI's ({detail}). */
function errorMessage(body: unknown): string | null {
  if (typeof body !== 'object' || body === null) return null
  const { error, detail } = body as { error?: { message?: string }; detail?: unknown }
  if (error?.message) return error.message
  return typeof detail === 'string' ? detail : null
}

/**
 * The few trace fields the Playground summarises; it shows the whole trace as raw JSON.
 * Hand-written for now: M4 generates the API's types from its OpenAPI schema.
 */
export type TraceSummary = {
  id: string
  rounds: { plan: { tier: string; retrieve: boolean; calculator: boolean } }[]
  totals: { cost_usd: number; latency_ms: number; model_calls: number }
}

/** GET /v1/traces/{id}: everything NeuroRoute did for one answer. */
export async function fetchTrace(id: string, signal: AbortSignal): Promise<TraceSummary> {
  const response = await fetch(`${API_URL}/v1/traces/${encodeURIComponent(id)}`, { signal })
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`)
  }
  return (await response.json()) as TraceSummary
}
