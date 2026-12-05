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
import { BreakItResult, BreakItSwitch } from './BreakIt.tsx'
import { Answer, ConfidenceBadge, ReceiptCard, RecordedTag, WhyPanel } from './Explain.tsx'
import { remember } from './history.ts'
import { FullReceipt } from './Receipt.tsx'
import { StageList } from './Stages.tsx'

// The Playground (blueprint section 10). Top: the preference the app's `model` name picks, the
// one-line switch and the break-it demo. Left, the customer view: Acme Cloud's support chat, which calls
// /v1/chat/completions like any OpenAI app. Right, the engineer view of the selected answer: its
// confidence badge, receipt and reasons, and the steps it took, replayed as a graph once the
// trace arrives (the API sends no live step events).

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
  const [examplesFailed, setExamplesFailed] = useState(false)
  const [examplesTry, setExamplesTry] = useState(0)
  const autoAsked = useRef(false)
  const tracePane = useRef<HTMLElement | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [slow, setSlow] = useState(false)
  const [traceView, setTraceView] = useState<TraceView>({ kind: 'empty' })
  const end = useRef<HTMLLIElement | null>(null)
  const traceRequest = useRef<AbortController | null>(null)

  useEffect(() => {
    // Scrolls the chat's own list, never the page.
    const list = end.current?.parentElement
    if (list) list.scrollTop = list.scrollHeight
  }, [messages, busy])

  useEffect(() => () => traceRequest.current?.abort(), [])

  useEffect(() => {
    const controller = new AbortController()
    setExamplesFailed(false)
    fetchExamples(controller.signal)
      .then(setExamples)
      .catch(() => {
        if (!controller.signal.aborted) setExamplesFailed(true) // the chat still works
      })
    return () => controller.abort()
  }, [examplesTry])

  // /playground?example=<id>, from the Overview's "Try a question": asked once.
  useEffect(() => {
    const wanted = new URLSearchParams(window.location.search).get('example')
    const example = examples.find((e) => e.id === wanted)
    if (!example || autoAsked.current) return
    autoAsked.current = true
    window.history.replaceState(null, '', window.location.pathname)
    void ask(example.question)
  })

  async function showTrace(id: string) {
    traceRequest.current?.abort()
    const controller = new AbortController()
    traceRequest.current = controller
    setTraceView({ kind: 'loading', id })
    try {
      const trace = await fetchTrace(id, controller.signal)
      if (traceRequest.current !== controller) return
      setTraceView({ kind: 'ok', trace })
      remember(trace)
    } catch (error) {
      if (traceRequest.current !== controller) return // a newer request replaced this one
      const reason = error instanceof Error ? error.message : 'unknown error'
      setTraceView({ kind: 'error', id, reason })
    }
  }

  async function ask(question: string, broken = breakSmall) {
    question = question.trim()
    if (!question || busy) return
    const history = [...messages, { role: 'user', content: question } as const]
    setMessages(history)
    setDraft('')
    setBusy(true)
    traceRequest.current?.abort()
    setTraceView({ kind: 'empty' })
    const controller = new AbortController()
    const slowTimer = setTimeout(() => setSlow(true), WAKE_HINT_AFTER_MS)
    const giveUpTimer = setTimeout(() => controller.abort(), GIVE_UP_AFTER_MS)
    // The whole conversation goes to the API, as an OpenAI app would send it.
    const turns: ChatTurn[] = history.flatMap((m) =>
      m.role === 'notice' ? [] : [{ role: m.role, content: m.content }],
    )
    try {
      const { answer, ...reply } = await sendChat(turns, preference, controller.signal, broken)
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

  const refund = examples.find((e) => e.id === 'handbook')?.question ?? null

  return (
    <div className="flex flex-col gap-4">
      <Toolbar preference={preference} onPreference={setPreference} />

      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <section aria-labelledby="chat-heading" className="panel flex h-[32rem] min-w-0 flex-col lg:h-[48rem]">
          <header className="border-b border-slate-800 px-4 py-3">
            <h2 id="chat-heading" className="font-semibold">
              Acme Cloud support
            </h2>
            <p className="text-xs text-slate-400">
              What Priya's customers see: an ordinary OpenAI-style chat app pointed at NeuroRoute.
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
                  <p className="max-w-[85%] rounded-2xl border border-accent/30 bg-accent/10 px-4 py-2 break-words whitespace-pre-wrap">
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
                          onClick={() => {
                            if (message.traceId) void showTrace(message.traceId)
                            tracePane.current?.scrollIntoView({ block: 'start' })
                          }}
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

          <div className="flex flex-wrap items-center gap-2 border-t border-slate-800 px-3 pt-3 text-sm">
            <span className="text-xs text-slate-400">Try:</span>
            {examples.map((example) => (
              <button
                key={example.id}
                type="button"
                disabled={busy}
                onClick={() => void ask(example.question)}
                title={example.question}
                className="btn-quiet rounded-full px-3 py-1"
              >
                {example.label}
              </button>
            ))}
            {examples.length === 0 && !examplesFailed && <span className="text-xs text-slate-400">Loading examples…</span>}
            {examplesFailed && (
              <button type="button" className="btn-quiet" onClick={() => setExamplesTry((n) => n + 1)}>
                Examples didn't load. Try again
              </button>
            )}
          </div>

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
            <button type="submit" disabled={busy || !draft.trim()} className="btn-primary">
              Send
            </button>
          </form>
        </section>

        <section ref={tracePane} aria-labelledby="trace-heading" className="panel flex min-w-0 scroll-mt-4 flex-col lg:h-[48rem]">
          <header className="border-b border-slate-800 px-4 py-3">
            <h2 id="trace-heading" className="font-semibold">
              Engineer console
            </h2>
            <p className="text-xs text-slate-400">
              The selected answer: each step it ran, how sure it was, what it cost and why.
            </p>
          </header>
          {busy ? <Working slow={slow} /> : <TracePane view={traceView} onRetry={(id) => void showTrace(id)} />}
        </section>
      </div>

      <BreakItSwitch
        on={breakSmall}
        onToggle={setBreakSmall}
        busy={busy}
        question={refund}
        onRun={() => {
          if (!refund) return
          setBreakSmall(true)
          tracePane.current?.scrollIntoView({ block: 'start' })
          void ask(refund, true)
        }}
      />
    </div>
  )
}

/** While a request runs. The API answers in one piece, so no step is shown as running until its
 * trace says what ran. */
function Working({ slow }: { slow: boolean }) {
  return (
    <div role="status" className="px-4 py-4 text-sm text-slate-300">
      <p className="flex items-center gap-2">
        <span aria-hidden="true" className="h-2 w-2 animate-pulse rounded-full bg-accent motion-reduce:animate-none" />
        Waiting for the answer. The steps appear when it arrives.
      </p>
      {slow && <p className="mt-2 text-slate-400">The free server may be waking up, which can take up to a minute.</p>}
    </div>
  )
}

/** The preference, and the one-line switch (feature F1) that carries it. */
function Toolbar({ preference, onPreference }: { preference: Preference; onPreference: (p: Preference) => void }) {
  return (
    <section aria-label="Settings for the next question" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="mr-auto text-2xl font-semibold tracking-tight">Playground</h1>
        <span id="preference-label" className="text-sm text-slate-300">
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
              className="border border-slate-700 px-3 py-1.5 text-sm first:rounded-l-lg last:rounded-r-lg aria-pressed:border-accent aria-pressed:bg-accent aria-pressed:font-semibold aria-pressed:text-accent-ink"
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>
      <details className="panel px-4 py-2 text-sm">
        <summary className="cursor-pointer text-slate-300">The one-line switch: how Acme Cloud's app reaches NeuroRoute</summary>
        <pre className="mt-2 overflow-x-auto rounded-lg bg-slate-950 p-3 text-[13px] leading-6 break-all whitespace-pre-wrap">
          <code>
            <span className="block text-rose-300">- client = OpenAI()</span>
            <span className="block text-emerald-300">
              + client = OpenAI(base_url="{API_URL}/v1", api_key="demo")
            </span>
            <span className="block text-slate-300">
              reply = client.chat.completions.create(model="neuroroute-{preference}", messages=...)
            </span>
          </code>
        </pre>
      </details>
    </section>
  )
}

function TracePane({ view, onRetry }: { view: TraceView; onRetry: (id: string) => void }) {
  if (view.kind === 'empty') {
    return <p className="px-4 py-4 text-sm text-slate-400">Pick an example or ask a question to see how NeuroRoute answers it.</p>
  }
  if (view.kind === 'loading') {
    return <p className="px-4 py-4 text-sm text-slate-400">Loading the record of answer {view.id}…</p>
  }
  if (view.kind === 'error') {
    return (
      <div role="alert" className="px-4 py-4 text-sm text-rose-300">
        <p>
          Could not load the record of answer {view.id} ({view.reason}).
        </p>
        <button type="button" className="btn-quiet mt-2 text-slate-100" onClick={() => onRetry(view.id)}>
          Try again
        </button>
      </div>
    )
  }
  const { trace } = view
  const tier = trace.rounds[trace.answer_round]?.plan.tier ?? null
  const calls = trace.totals.model_calls
  return (
    <div className="flex min-h-0 flex-1 flex-col lg:overflow-y-auto">
      <div className="space-y-3 px-4 py-3">
        <p className="flex flex-wrap items-center gap-2 text-sm">
          <ConfidenceBadge trace={trace} />
          <span title={tier ? `Tier ${tier}` : undefined}>
            Answered by the {tierWords(tier)}, {calls} model call{calls === 1 ? '' : 's'}
          </span>
          {trace.recorded && <RecordedTag when={trace.created_at} />}
        </p>
        <BreakItResult trace={trace} />
      </div>
      <div className="flex h-80 shrink-0 flex-col border-y border-slate-800">
        <Suspense fallback={<p className="px-4 py-2 text-sm text-slate-400">Loading the graph…</p>}>
          <GraphReplay key={trace.id} trace={trace} />
        </Suspense>
      </div>
      <div className="space-y-3 px-4 py-3">
        <ReceiptCard trace={trace} />
        <FullReceipt trace={trace} />
        <WhyPanel trace={trace} />
        <details className="rounded-lg border border-slate-800">
          <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Execution trace, stage by stage</summary>
          <div className="px-1 pb-1">
            <StageList trace={trace} />
          </div>
        </details>
        <p className="text-sm">
          <a href={`/trace/${trace.id}`} className="text-accent underline underline-offset-2">
            Inspect every step
          </a>
        </p>
      </div>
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
