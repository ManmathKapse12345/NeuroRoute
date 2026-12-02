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

/** A small badge that checks GET /health on load, so a sleeping server is explained, not silent. */
export default function ApiStatus() {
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
    <section aria-label="System status" className="max-w-sm text-sm">
      <div className="flex items-center gap-3">
        <p role="status" aria-live="polite" className="flex items-center gap-2 font-medium">
          <span aria-hidden="true" className={`h-2.5 w-2.5 shrink-0 rounded-full ${view.dot}`} />
          {view.label}
        </p>
        <button
          type="button"
          onClick={() => void check()}
          disabled={busy}
          title={`${API_URL}/health`}
          className="rounded-md border border-slate-300 px-2 py-0.5 text-xs hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          Check again
        </button>
      </div>
      {text && <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{text}</p>}
    </section>
  )
}
