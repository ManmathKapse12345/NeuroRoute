import { lazy, Suspense, useEffect, useRef, useState, type FormEvent } from 'react'
import { fetchTrace, sendChat, type ChatReply, type ChatTurn, type Trace } from './api.ts'

// The two-pane Playground: on the left, Acme Cloud's support chat calling /v1/chat/completions
// like any OpenAI app; on the right, the selected answer's trace (fetched by the
// X-NeuroRoute-Trace header), replayed as a graph (M4). The receipt and badge arrive in M5.

// Loaded with the first trace: the graph library is most of its weight.
const GraphReplay = lazy(() => import('./GraphReplay.tsx'))

// Plain words first, the technical term in a tooltip.
const TIER_WORDS: Record<string, string> = {
  S: 'small model',
  M: 'medium model',
  L: 'big model',
}
const WAKE_HINT_AFTER_MS = 4_000
// A sleeping server takes about a minute to wake, and one answer can take up to 2.5 minutes.
const GIVE_UP_AFTER_MS = 240_000

type Message =
  | { role: 'user'; content: string }
  | ({ role: 'assistant'; content: string } & Omit<ChatReply, 'answer'>)
  | { role: 'notice'; content: string } // errors: shown in the chat, never sent to the API

type TraceView =
  | { kind: 'empty' }
  | { kind: 'loading'; id: string }
  | { kind: 'ok'; trace: Trace }
  | { kind: 'error'; id: string; reason: string }

function tierWords(tier: string | null): string {
  return tier ? (TIER_WORDS[tier] ?? `tier ${tier}`) : 'unknown model'
}

function usd(value: number): string {
  return `$${value.toFixed(5)}`
}

export default function Playground() {
  const [messages, setMessages] = useState<Message[]>([])
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [slow, setSlow] = useState(false)
  const [traceView, setTraceView] = useState<TraceView>({ kind: 'empty' })
  const end = useRef<HTMLLIElement | null>(null)
  const traceRequest = useRef<AbortController | null>(null)

  useEffect(() => {
    end.current?.scrollIntoView({ block: 'end' })
  }, [messages, busy])

  useEffect(() => () => traceRequest.current?.abort(), [])

  async function showTrace(id: string) {
    traceRequest.current?.abort()
    const controller = new AbortController()
    traceRequest.current = controller
    setTraceView({ kind: 'loading', id })
    try {
      const trace = await fetchTrace(id, controller.signal)
      if (traceRequest.current === controller) setTraceView({ kind: 'ok', trace })
    } catch (error) {
      if (traceRequest.current !== controller) return // a newer request replaced this one
      const reason = error instanceof Error ? error.message : 'unknown error'
      setTraceView({ kind: 'error', id, reason })
    }
  }

  async function ask(event: FormEvent) {
    event.preventDefault()
    const question = draft.trim()
    if (!question || busy) return
    const history = [...messages, { role: 'user', content: question } as const]
    setMessages(history)
    setDraft('')
    setBusy(true)
    const controller = new AbortController()
    const slowTimer = setTimeout(() => setSlow(true), WAKE_HINT_AFTER_MS)
    const giveUpTimer = setTimeout(() => controller.abort(), GIVE_UP_AFTER_MS)
    // The whole conversation goes to the API, as an OpenAI app would send it.
    const turns: ChatTurn[] = history.flatMap((m) =>
      m.role === 'notice' ? [] : [{ role: m.role, content: m.content }],
    )
    try {
      const { answer, ...reply } = await sendChat(turns, controller.signal)
      setMessages((current) => [...current, { role: 'assistant', content: answer, ...reply }])
      if (reply.traceId) void showTrace(reply.traceId)
    } catch (error) {
      const reason = controller.signal.aborted
        ? 'no answer within 4 minutes'
        : error instanceof Error
          ? error.message
          : 'unknown error'
      setMessages((current) => [...current, { role: 'notice', content: `No answer: ${reason}` }])
    } finally {
      clearTimeout(slowTimer)
      clearTimeout(giveUpTimer)
      setBusy(false)
      setSlow(false)
    }
  }

  const selectedId =
    traceView.kind === 'ok' ? traceView.trace.id : traceView.kind === 'empty' ? null : traceView.id

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <section
        aria-labelledby="chat-heading"
        className="flex h-[70vh] min-h-96 flex-col rounded-xl border border-slate-200 dark:border-slate-800"
      >
        <header className="border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <h2 id="chat-heading" className="font-semibold">
            Acme Cloud support
          </h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            An ordinary OpenAI-style chat app. Only its server address points at NeuroRoute.
          </p>
        </header>

        <ol aria-live="polite" className="flex-1 space-y-3 overflow-y-auto px-4 py-4">
          {messages.length === 0 && (
            <li className="text-sm text-slate-500 dark:text-slate-400">
              Ask a question about Acme Cloud, or anything else.
            </li>
          )}
          {messages.map((message, index) => (
            <li key={index} className={message.role === 'user' ? 'flex justify-end' : 'flex'}>
              {message.role === 'user' && (
                <p className="max-w-[85%] rounded-2xl bg-slate-900 px-4 py-2 whitespace-pre-wrap text-white dark:bg-slate-100 dark:text-slate-900">
                  {message.content}
                </p>
              )}
              {message.role === 'notice' && (
                <p className="text-sm text-rose-600 dark:text-rose-400">{message.content}</p>
              )}
              {message.role === 'assistant' && (
                <div className="max-w-[85%]">
                  <p className="rounded-2xl bg-slate-100 px-4 py-2 whitespace-pre-wrap dark:bg-slate-800">
                    {message.content}
                  </p>
                  <p className="mt-1 flex flex-wrap items-center gap-x-2 text-xs text-slate-500 dark:text-slate-400">
                    <span title={message.tier ? `Tier ${message.tier}` : undefined}>
                      {tierWords(message.tier)}
                    </span>
                    {message.costUsd !== null && (
                      <span title="Tokens used × the provider's list price">
                        · {usd(message.costUsd)} (estimated)
                      </span>
                    )}
                    {message.singleTurn && (
                      <span title="X-NeuroRoute-Note: single-turn">
                        · answered on its own (earlier messages aren't used yet)
                      </span>
                    )}
                    {message.traceId && (
                      <button
                        type="button"
                        onClick={() => message.traceId && void showTrace(message.traceId)}
                        aria-pressed={selectedId === message.traceId}
                        className="underline decoration-dotted underline-offset-2 hover:text-slate-900 aria-pressed:font-semibold aria-pressed:text-slate-900 dark:hover:text-slate-100 dark:aria-pressed:text-slate-100"
                      >
                        · what happened
                      </button>
                    )}
                  </p>
                </div>
              )}
            </li>
          ))}
          {busy && (
            <li className="text-sm text-slate-500 dark:text-slate-400">
              {slow
                ? 'Working… (the free server may be waking up, which can take up to a minute)'
                : 'Working…'}
            </li>
          )}
          <li ref={end} aria-hidden="true" />
        </ol>

        <form
          onSubmit={(event) => void ask(event)}
          className="flex gap-2 border-t border-slate-200 p-3 dark:border-slate-800"
        >
          <label htmlFor="question" className="sr-only">
            Your question
          </label>
          <input
            id="question"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            maxLength={4000}
            placeholder="Can I get a refund after upgrading?"
            autoComplete="off"
            className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-transparent px-3 py-2 dark:border-slate-700"
          />
          <button
            type="submit"
            disabled={busy || !draft.trim()}
            className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200"
          >
            Send
          </button>
        </form>
      </section>

      <section
        aria-labelledby="trace-heading"
        className="flex h-[70vh] min-h-96 flex-col rounded-xl border border-slate-200 dark:border-slate-800"
      >
        <header className="border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <h2 id="trace-heading" className="font-semibold">
            What happened
          </h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Each step NeuroRoute ran for the selected answer, replayed. Hover a step for its
            tokens, cost and time.
          </p>
        </header>
        <TracePane view={traceView} />
      </section>
    </div>
  )
}

function TracePane({ view }: { view: TraceView }) {
  if (view.kind === 'empty') {
    return (
      <p className="px-4 py-4 text-sm text-slate-500 dark:text-slate-400">
        Ask something on the left to see each step NeuroRoute took for it.
      </p>
    )
  }
  if (view.kind === 'loading') {
    return <p className="px-4 py-4 text-sm text-slate-500 dark:text-slate-400">Loading {view.id}…</p>
  }
  if (view.kind === 'error') {
    return (
      <p className="px-4 py-4 text-sm text-rose-600 dark:text-rose-400">
        Could not load trace {view.id} ({view.reason}).
      </p>
    )
  }
  const { trace } = view
  const plan = trace.rounds[0]?.plan
  const steps = [
    plan && { text: tierWords(plan.tier), tip: `Tier ${plan.tier}` },
    plan?.retrieve && { text: 'searched the handbook', tip: 'Retrieval (RAG)' },
    plan?.calculator && { text: 'calculator available', tip: 'Calculator tool' },
    {
      text: `${trace.totals.model_calls} model call${trace.totals.model_calls === 1 ? '' : 's'}`,
      tip: 'Including the analyzer call, if any',
    },
    { text: `${usd(trace.totals.cost_usd)} (estimated)`, tip: 'Tokens used × list price' },
    { text: `${(trace.totals.latency_ms / 1000).toFixed(1)} s`, tip: 'Latency' },
  ].filter((step): step is { text: string; tip: string } => Boolean(step))
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <p className="flex flex-wrap gap-x-2 px-4 pt-3 text-sm">
        {steps.map((step, index) => (
          <span key={step.text} title={step.tip}>
            {index > 0 && '· '}
            {step.text}
          </span>
        ))}
      </p>
      <Suspense fallback={<p className="px-4 py-2 text-sm text-slate-500">Loading the graph…</p>}>
        <GraphReplay key={trace.id} trace={trace} />
      </Suspense>
      <details className="mx-4 mb-3 text-xs">
        <summary className="cursor-pointer text-slate-500 dark:text-slate-400">
          The full record (raw trace JSON)
        </summary>
        <pre className="mt-2 max-h-64 overflow-auto rounded-lg bg-slate-50 p-3 dark:bg-slate-900">
          {JSON.stringify(trace, null, 2)}
        </pre>
      </details>
    </div>
  )
}
