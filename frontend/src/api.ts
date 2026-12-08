import type { components } from './api-types.ts'
import type { BenchmarkResults } from './results.ts'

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

/** How careful NeuroRoute is, chosen by the model name the app sends (blueprint 7). */
export type Preference = 'cost' | 'balanced' | 'quality'

/** What the chat keeps from one /v1/chat/completions reply. */
export type ChatReply = {
  answer: string
  traceId: string | null
  tier: string | null
  costUsd: number | null
  singleTurn: boolean // the API answered the last question only (X-NeuroRoute-Note: single-turn)
  recorded: boolean // an example's recorded run, replayed (X-NeuroRoute-Recorded: true)
  sabotaged: boolean // the break-it demo corrupted a small-model answer (X-NeuroRoute-Sabotaged)
  handoff: boolean // stopped for a person without calling a model
  piiMasked: number // email addresses and phone-like values replaced before routing
  transcript?: string | null // a spoken question: what was heard, masked (added 8 Dec)
  askedAs?: string | null // a follow-up as it was typed, masked; question is what it was read as (8 Dec)
  question?: string
}

/**
 * POST /v1/chat/completions, the same request Priya's OpenAI SDK app sends (feature F1).
 * NeuroRoute's own numbers come back in X-NeuroRoute-* headers, which the API exposes to the
 * browser through CORS.
 */
export async function sendChat(
  turns: ChatTurn[],
  preference: Preference,
  signal: AbortSignal,
  breakSmall = false,
  image: string | null = null,
): Promise<ChatReply> {
  // An image question (added 7 Dec): the picture rides in the last user message as OpenAI's
  // image_url part, with a data: URL, exactly as Priya's own app would send it.
  const messages = image === null
    ? turns
    : turns.map((turn, n) => n === turns.length - 1
      ? { role: turn.role, content: [{ type: 'text', text: turn.content }, { type: 'image_url', image_url: { url: image } }] }
      : turn)
  const response = await fetch(`${API_URL}/v1/chat/completions`, {
    method: 'POST',
    // The break-it demo (blueprint 18): the API corrupts every small-model answer on purpose.
    headers: {
      'Content-Type': 'application/json',
      ...(breakSmall ? { 'X-NeuroRoute-Chaos': 'break-small' } : {}),
    },
    body: JSON.stringify({ model: `neuroroute-${preference}`, messages }),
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
    recorded: response.headers.get('X-NeuroRoute-Recorded') === 'true',
    sabotaged: response.headers.get('X-NeuroRoute-Sabotaged') === 'true',
    handoff: response.headers.get('X-NeuroRoute-Handoff') === 'true',
    piiMasked: Number(response.headers.get('X-NeuroRoute-PII-Masked') ?? 0),
  }
}

/** The message in an error reply: OpenAI's format ({error: {message}}) or FastAPI's ({detail}). */
function errorMessage(body: unknown): string | null {
  if (typeof body !== 'object' || body === null) return null
  const { error, detail } = body as { error?: { message?: string }; detail?: unknown }
  if (error?.message) return error.message
  return typeof detail === 'string' ? detail : null
}

// The API's own types, generated from its OpenAPI schema (`npm run api-types` with the API running).
export type Trace = components['schemas']['Trace']
export type RoundRecord = components['schemas']['RoundRecord']
export type NodeRecord = components['schemas']['NodeRecord']
export type Example = components['schemas']['ExampleOut']
export type RandomQuestion = components['schemas']['RandomQuestion']
export type GradeRequest = components['schemas']['GradeRequest']
export type GradeResponse = components['schemas']['GradeResponse']

/** GET /v1/traces/{id}: everything NeuroRoute did for one answer. */
export async function fetchTrace(id: string, signal: AbortSignal): Promise<Trace> {
  const response = await fetch(`${API_URL}/v1/traces/${encodeURIComponent(id)}`, { signal })
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`)
  }
  return (await response.json()) as Trace
}

/** GET /v1/benchmark: the committed results.json, exactly as bench/analyze.py wrote it. */
export async function fetchBenchmark(signal: AbortSignal): Promise<BenchmarkResults> {
  const response = await fetch(`${API_URL}/v1/benchmark`, { signal })
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Error(errorMessage(body) ?? `HTTP ${response.status}`)
  }
  return body as BenchmarkResults
}

/** One test question NeuroRoute (balanced) got wrong, as bench/proof.py logged it. */
export type WrongAnswer = {
  id: string
  category: string
  question: string
  checked_answer: string
  our_answer: string | null
  route: string
  confidence: number | null
  flagged_unsure: boolean
  signals: Record<string, number>
  grade: string
}

/** A claim, its test, and PASS, MISS or MEASURED (no target set in advance). */
export type Claim = { name: string; test: string; value: string; label: string; status: string; key: string }

/** GET /v1/proof (blueprint 18, U3): bench/results/proof.json. Typed by hand, like results.ts. */
export type Proof = {
  added: string
  generated: string
  commit: string
  preference: string
  questions: number
  wrong: WrongAnswer[]
  claims: Claim[]
}

export async function fetchProof(signal: AbortSignal): Promise<Proof> {
  const response = await fetch(`${API_URL}/v1/proof`, { signal })
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Error(errorMessage(body) ?? `HTTP ${response.status}`)
  }
  return body as Proof
}

/** GET /v1/examples: the demo's example questions, with the ids of their recorded runs. */
export async function fetchExamples(signal: AbortSignal): Promise<Example[]> {
  const response = await fetch(`${API_URL}/v1/examples`, { signal })
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}`)
  }
  return (await response.json()) as Example[]
}

/** GET /v1/examples/random: one held-out question, without its gold answer or rubric. */
export async function fetchRandomQuestion(signal: AbortSignal): Promise<RandomQuestion> {
  const response = await fetch(`${API_URL}/v1/examples/random`, { signal })
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Error(errorMessage(body) ?? `HTTP ${response.status}`)
  }
  return body as RandomQuestion
}

/** POST /v1/examples/{id}/grade: run the selected question through NeuroRoute and grade its trace. */
export async function gradeQuestion(
  id: string,
  preference: Preference,
  signal: AbortSignal,
): Promise<GradeResponse> {
  const response = await fetch(`${API_URL}/v1/examples/${encodeURIComponent(id)}/grade`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ preference } satisfies GradeRequest),
    signal,
  })
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Error(errorMessage(body) ?? `HTTP ${response.status}`)
  }
  return body as GradeResponse
}

export type ActivityMetrics = components['schemas']['ActivityMetrics']
export type ActivityRow = components['schemas']['ActivityRow']
export type EstimateResponse = components['schemas']['EstimateResponse']

async function getJson<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, { signal })
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) throw new Error(errorMessage(body) ?? `HTTP ${response.status}`)
  return body as T
}

/** GET /v1/metrics: totals over recent live answers (the Activity page; added 7 Dec). */
export function fetchMetrics(signal: AbortSignal): Promise<ActivityMetrics> {
  return getJson('/v1/metrics', signal)
}

/** GET /v1/traces: the newest runs, without question text. */
export function fetchRecentRuns(signal: AbortSignal): Promise<ActivityRow[]> {
  return getJson('/v1/traces', signal)
}

/** POST /v1/estimate: sort past questions and project a month's cost both ways. No model call. */
export async function estimateSavings(questions: string[], perDay: number): Promise<EstimateResponse> {
  const response = await fetch(`${API_URL}/v1/estimate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ questions, per_day: perDay }),
  })
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) throw new Error(errorMessage(body) ?? `HTTP ${response.status}`)
  return body as EstimateResponse
}

export type RouteResponse = components['schemas']['RouteResponse']

/**
 * POST /v1/route with mode "fixed_L_rag": the same question on the large model + handbook, every
 * time, which is Priya's pipeline today. The Playground's side-by-side compare (added 7 Dec) sends
 * it next to the normal request; the API keeps these runs out of the Activity totals.
 */
export async function askFixedPipeline(question: string, signal: AbortSignal, image: string | null = null, audio: string | null = null): Promise<RouteResponse> {
  // A spoken question is sent as the recording: today's pipeline would need it transcribed too.
  const asked = audio ? { audio_b64: audio } : { query: question }
  const response = await fetch(`${API_URL}/v1/route`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...asked, mode: 'fixed_L_rag', ...(image ? { image_b64: image } : {}) }),
    signal,
  })
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) throw new Error(errorMessage(body) ?? `HTTP ${response.status}`)
  return body as RouteResponse
}

/** /v1/route's reply as the chat keeps it. */
export function replyFromRoute(reply: RouteResponse): ChatReply {
  return {
    answer: reply.answer,
    traceId: reply.trace_id,
    tier: reply.tier ?? null,
    costUsd: reply.cost_usd,
    singleTurn: false,
    recorded: reply.recorded ?? false,
    sabotaged: reply.sabotaged ?? false,
    handoff: reply.handoff ?? false,
    piiMasked: reply.pii_masked ?? 0,
    transcript: reply.transcript ?? null,
    askedAs: reply.asked_as ?? null,
    question: reply.question,
  }
}

/** What the Playground asks: a typed question or a recording (added 8 Dec), and its settings. */
/** One earlier message of the conversation (added 8 Dec): sent so a follow-up can be read on its own. */
export type Turn = { role: 'user' | 'assistant'; content: string }

export type StreamQuestion = {
  query?: string
  history?: Turn[]
  audio_b64?: string
  image_b64?: string
  preference: Preference
}

/**
 * POST /v1/route/stream (added 8 Dec): the question is answered as /v1/route does, and each step
 * is passed to `onEvent` as it starts and ends, so the graph can be drawn while it runs. Resolves
 * with the final reply (the done event); rejects with the API's message on an error event.
 */
export async function streamRoute(
  question: StreamQuestion,
  signal: AbortSignal,
  onEvent: (name: string, data: Record<string, unknown>) => void,
  breakSmall = false,
): Promise<ChatReply> {
  const response = await fetch(`${API_URL}/v1/route/stream`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(breakSmall ? { 'X-NeuroRoute-Chaos': 'break-small' } : {}),
    },
    body: JSON.stringify(question),
    signal,
  })
  if (!response.ok || !response.body) {
    const body: unknown = await response.json().catch(() => null)
    throw new Error(errorMessage(body) ?? `HTTP ${response.status}`)
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += value
    let end: number
    while ((end = buffer.indexOf('\n\n')) >= 0) {
      const block = buffer.slice(0, end)
      buffer = buffer.slice(end + 2)
      const lines = block.split('\n').filter((line) => !line.startsWith(':')) // comments keep it alive
      const name = lines.find((line) => line.startsWith('event: '))?.slice(7)
      const data = lines.find((line) => line.startsWith('data: '))?.slice(6)
      if (!name || data === undefined) continue
      const parsed = JSON.parse(data) as Record<string, unknown>
      if (name === 'done') return replyFromRoute(parsed as unknown as RouteResponse)
      if (name === 'error') throw new Error(typeof parsed.detail === 'string' ? parsed.detail : 'Request failed')
      onEvent(name, parsed)
    }
  }
  throw new Error('The answer stream ended before the answer arrived. Please try again.')
}
