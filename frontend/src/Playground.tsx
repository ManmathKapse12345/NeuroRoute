import { lazy, Suspense, useEffect, useRef, useState, type FormEvent } from 'react'
import {
  API_URL,
  fetchExamples,
  fetchTrace,
  sendChat,
  type ChatReply,
  type ChatTurn,
  type Example,
  type Preference,
  type Trace,
} from './api.ts'
import { Answer, ConfidenceBadge, ReceiptCard, RecordedTag, WhyPanel } from './Explain.tsx'
import { StageList } from './Stages.tsx'

// The Playground (blueprint section 10). Top: the one-line switch, and the preference the app's
// `model` name picks. Left, the customer view: Acme Cloud's support chat, which calls
// /v1/chat/completions like any OpenAI app. Right, the engineer view of the selected answer: its
// confidence badge, receipt and reasons, and the steps it took, replayed as a graph.

// Loaded with the first trace: the graph library is most of its weight.
const GraphReplay = lazy(() => import('./GraphReplay.tsx'))

// Plain words first, the technical term in a tooltip.
const TIER_WORDS: Record<string, string> = {
  S: 'small model',
  M: 'medium model',
  L: 'large model',
}
const PREFERENCES: { value: Preference; label: string }[] = [
  { value: 'cost', label: 'Lowest cost' },
  { value: 'balanced', label: 'Balanced' },
  { value: 'quality', label: 'Best quality' },
]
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
  const [preference, setPreference] = useState<Preference>('balanced')
  const [breakSmall, setBreakSmall] = useState(false) // the break-it demo, off by default
  const [examples, setExamples] = useState<Example[]>([])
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

  useEffect(() => {
    const controller = new AbortController()
    fetchExamples(controller.signal)
      .then(setExamples)
      .catch(() => setExamples([])) // no example buttons; the chat still works
    return () => controller.abort()
  }, [])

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

  async function ask(question: string) {
    question = question.trim()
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
      const { answer, ...reply } = await sendChat(turns, preference, controller.signal, breakSmall)
      setMessages((current) => [...current, { role: 'assistant', content: answer, ...reply }])
      if (reply.traceId) void showTrace(reply.traceId)
    } catch (error) {
      let reason = controller.signal.aborted
        ? 'no answer within 4 minutes'
        : error instanceof Error
          ? error.message
          : 'unknown error'
      if (reason.includes('spending limit') && examples.length > 0) {
        reason += ' The example questions still work: they replay recorded runs.'
      }
      setMessages((current) => [...current, { role: 'notice', content: `No answer: ${reason}` }])
    } finally {
      clearTimeout(slowTimer)
      clearTimeout(giveUpTimer)
      setBusy(false)
      setSlow(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    void ask(draft)
  }

  const selectedId =
    traceView.kind === 'ok' ? traceView.trace.id : traceView.kind === 'empty' ? null : traceView.id

  return (
    <div className="flex flex-col gap-6">
      <SwitchCard preference={preference} onPreference={setPreference} />

      <div className="grid gap-6 lg:grid-cols-2">
        <section
          aria-labelledby="chat-heading"
          className="flex h-[75vh] min-h-[28rem] flex-col rounded-xl border border-slate-200 dark:border-slate-800"
        >
          <header className="border-b border-slate-200 px-4 py-3 dark:border-slate-800">
            <h2 id="chat-heading" className="font-semibold">
              Acme Cloud support
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              What Priya's customers see: an ordinary OpenAI-style chat app. Only its server address
              points at NeuroRoute.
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
                    <div className="rounded-2xl bg-slate-100 px-4 py-2 dark:bg-slate-800">
                      <Answer text={message.content} />
                    </div>
                    <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-slate-500 dark:text-slate-400">
                      {message.recorded && <RecordedTag />}
                      {message.sabotaged && <BrokenTag />}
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

          {examples.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 border-t border-slate-200 px-3 pt-3 text-sm dark:border-slate-800">
              <span className="text-xs text-slate-500 dark:text-slate-400">Try:</span>
              {examples.map((example) => (
                <button
                  key={example.id}
                  type="button"
                  disabled={busy}
                  onClick={() => void ask(example.question)}
                  title={example.question}
                  className="rounded-full border border-slate-300 px-3 py-1 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
                >
                  {example.label}
                </button>
              ))}
            </div>
          )}

          <form onSubmit={submit} className="flex gap-2 p-3">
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
          className="flex h-[75vh] min-h-[28rem] flex-col rounded-xl border border-slate-200 dark:border-slate-800"
        >
          <header className="border-b border-slate-200 px-4 py-3 dark:border-slate-800">
            <h2 id="trace-heading" className="font-semibold">
              What happened
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              What Priya sees for the selected answer: how sure NeuroRoute was, what it cost, why,
              and each step it ran.
            </p>
            <label
              className="mt-2 flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300"
              title="Sends X-NeuroRoute-Chaos: break-small. The question starts on the small model and every small-model answer is corrupted before the checks run, to show whether the safety net catches it."
            >
              <input
                type="checkbox"
                checked={breakSmall}
                onChange={(event) => setBreakSmall(event.target.checked)}
                className="accent-rose-600"
              />
              Break the small model (demo)
              {breakSmall && (
                <span className="text-rose-600 dark:text-rose-400">
                  on: small-model answers are corrupted on purpose
                </span>
              )}
            </label>
          </header>
          <TracePane view={traceView} />
        </section>
      </div>
    </div>
  )
}

/** The one-line switch (feature F1), with the preference the `model` name picks. */
function SwitchCard({
  preference,
  onPreference,
}: {
  preference: Preference
  onPreference: (p: Preference) => void
}) {
  return (
    <section
      aria-labelledby="switch-heading"
      className="grid gap-4 rounded-xl border border-slate-200 p-4 lg:grid-cols-[minmax(0,1fr)_auto] dark:border-slate-800"
    >
      <div className="min-w-0">
        <h2 id="switch-heading" className="font-semibold">
          The one-line switch
        </h2>
        <p className="text-sm text-slate-600 dark:text-slate-300">
          Acme Cloud's support app keeps its OpenAI code. Only the server address changes, and the
          model name says how careful NeuroRoute should be.
        </p>
        <pre className="mt-3 overflow-x-auto rounded-lg bg-slate-50 p-3 text-[13px] leading-6 dark:bg-slate-900">
          <code>
            <span className="block text-rose-700 dark:text-rose-300">- client = OpenAI()</span>
            <span className="block text-emerald-700 dark:text-emerald-300">
              + client = OpenAI(base_url="{API_URL}/v1", api_key="demo")
            </span>
            <span className="block text-slate-600 dark:text-slate-300">
              {'  '}reply = client.chat.completions.create(model="neuroroute-{preference}", messages=...)
            </span>
          </code>
        </pre>
      </div>
      <div className="flex flex-col gap-2 lg:items-end lg:justify-center">
        <span id="preference-label" className="text-sm font-medium">
          How careful
        </span>
        <div role="group" aria-labelledby="preference-label" className="flex">
          {PREFERENCES.map((p) => (
            <button
              key={p.value}
              type="button"
              aria-pressed={preference === p.value}
              onClick={() => onPreference(p.value)}
              title={`model="neuroroute-${p.value}": the confidence an answer needs (τ) and the caps come from this preference`}
              className="border border-slate-300 px-3 py-1.5 text-sm first:rounded-l-lg last:rounded-r-lg aria-pressed:bg-slate-900 aria-pressed:text-white dark:border-slate-700 dark:aria-pressed:bg-white dark:aria-pressed:text-slate-900"
            >
              {p.label}
            </button>
          ))}
        </div>
        <p className="text-xs text-slate-500 lg:text-right dark:text-slate-400">
          The benchmark measured all three.{' '}
          <a href="/benchmark" className="underline underline-offset-2">
            See the results
          </a>
        </p>
      </div>
    </section>
  )
}

function TracePane({ view }: { view: TraceView }) {
  if (view.kind === 'empty') {
    return (
      <p className="px-4 py-4 text-sm text-slate-500 dark:text-slate-400">
        Ask something on the left to see how NeuroRoute answered it.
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
  const tier = trace.rounds[trace.answer_round]?.plan.tier ?? null
  const calls = trace.totals.model_calls
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
      <div className="space-y-3 px-4 py-3">
        <p className="flex flex-wrap items-center gap-2 text-sm">
          <ConfidenceBadge trace={trace} />
          <span title={tier ? `Tier ${tier}` : undefined}>
            Answered by the {tierWords(tier)}, {calls} model call{calls === 1 ? '' : 's'}
          </span>
          {trace.recorded && <RecordedTag when={trace.created_at} />}
        </p>
        <ReceiptCard trace={trace} />
        <WhyPanel trace={trace} />
        <StageList trace={trace} />
      </div>
      <div className="flex h-80 shrink-0 flex-col border-t border-slate-200 dark:border-slate-800">
        <Suspense fallback={<p className="px-4 py-2 text-sm text-slate-500">Loading the graph…</p>}>
          <GraphReplay key={trace.id} trace={trace} />
        </Suspense>
      </div>
      <p className="px-4 pb-2 text-sm">
        <a href={`/trace/${trace.id}`} className="underline underline-offset-2">
          Inspect every step
        </a>
      </p>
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

/** Marks an answer from a run where the break-it demo corrupted a small-model answer. */
function BrokenTag() {
  return (
    <span
      title="The break-it demo was on: a small-model answer was corrupted on purpose. See what happened for whether it was caught."
      className="rounded bg-rose-100 px-1.5 py-0.5 font-medium text-rose-800 dark:bg-rose-950 dark:text-rose-200"
    >
      break-it demo
    </span>
  )
}
