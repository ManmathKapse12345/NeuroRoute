import { useCallback, useEffect, useRef, useState } from 'react'
import { API_URL, fetchHealth, type Health } from './api.ts'

// The free Render server sleeps when idle and takes about a minute to wake, so we explain the wait
// after a few seconds and only give up after 75 seconds.
const WAKE_HINT_AFTER_MS = 4_000
const GIVE_UP_AFTER_MS = 75_000

type Status =
  | { kind: 'checking' }
  | { kind: 'waking' }
  | { kind: 'ok'; health: Health }
  | { kind: 'down'; reason: string }

const VIEW: Record<Status['kind'], { label: string; dot: string }> = {
  checking: { label: 'API: checking…', dot: 'bg-slate-400' },
  waking: { label: 'API: waking up…', dot: 'bg-amber-400' },
  ok: { label: 'API: ok', dot: 'bg-emerald-500' },
  down: { label: 'API: unreachable', dot: 'bg-rose-500' },
}

function detail(status: Status): string | null {
  switch (status.kind) {
    case 'checking':
      return null
    case 'waking':
      return 'The free server sleeps when nobody uses it. Waking it can take up to a minute.'
    case 'ok':
      return `Version ${status.health.version}, build ${status.health.commit}.`
    case 'down':
      return `Could not reach the API (${status.reason}). Is it running, and does it allow requests from this website?`
  }
}

export default function App() {
  const [status, setStatus] = useState<Status>({ kind: 'checking' })
  const current = useRef<AbortController | null>(null)

  const check = useCallback(async () => {
    current.current?.abort()
    const controller = new AbortController()
    current.current = controller
    setStatus({ kind: 'checking' })
    const wakeTimer = setTimeout(() => setStatus({ kind: 'waking' }), WAKE_HINT_AFTER_MS)
    const giveUpTimer = setTimeout(() => controller.abort(), GIVE_UP_AFTER_MS)
    try {
      const health = await fetchHealth(controller.signal)
      if (current.current !== controller) return // a newer check replaced this one
      setStatus(
        health.status === 'ok'
          ? { kind: 'ok', health }
          : { kind: 'down', reason: `it reported "${health.status}"` },
      )
    } catch (error) {
      if (current.current !== controller) return
      const reason = controller.signal.aborted
        ? 'no answer within 75 seconds'
        : error instanceof Error
          ? error.message
          : 'unknown error'
      setStatus({ kind: 'down', reason })
    } finally {
      clearTimeout(wakeTimer)
      clearTimeout(giveUpTimer)
    }
  }, [])

  useEffect(() => {
    void check()
    return () => current.current?.abort()
  }, [check])

  const view = VIEW[status.kind]
  const busy = status.kind === 'checking' || status.kind === 'waking'
  const text = detail(status)

  return (
    <main className="mx-auto flex min-h-screen max-w-2xl flex-col gap-8 px-4 py-12">
      <header>
        <h1 className="text-3xl font-semibold tracking-tight">NeuroRoute</h1>
        <p className="mt-2 text-slate-600 dark:text-slate-300">
          Gives each question the cheapest plan likely to get it right, double-checks the answer
          when unsure, and shows a receipt.
        </p>
      </header>

      <section
        aria-labelledby="status-heading"
        className="rounded-xl border border-slate-200 p-6 dark:border-slate-800"
      >
        <h2
          id="status-heading"
          className="text-sm font-medium tracking-wide text-slate-500 uppercase dark:text-slate-400"
        >
          System status
        </h2>
        <p role="status" aria-live="polite" className="mt-3 flex items-center gap-3">
          <span aria-hidden="true" className={`h-3 w-3 shrink-0 rounded-full ${view.dot}`} />
          <span className="text-2xl font-semibold">{view.label}</span>
        </p>
        {text && <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">{text}</p>}
        <div className="mt-5 flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={() => void check()}
            disabled={busy}
            className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200"
          >
            Check again
          </button>
          <span className="font-mono text-xs break-all text-slate-500 dark:text-slate-400">
            {API_URL}/health
          </span>
        </div>
      </section>

      <footer className="text-sm text-slate-500 dark:text-slate-400">
        Milestone 1 of 6: the foundation. The support chat and the engineer view come next.
      </footer>
    </main>
  )
}
