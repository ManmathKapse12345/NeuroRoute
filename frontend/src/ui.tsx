import { useState, type ReactNode } from 'react'

/** Small shared pieces of the UI: a page heading, a panel and a code block with a copy button. */

export function PageHeading({ title, subtitle, children }: { title: string; subtitle?: ReactNode; children?: ReactNode }) {
  return (
    <header className="page-heading max-w-4xl">
      <h1 className="text-2xl font-semibold tracking-tight text-slate-50 sm:text-[1.75rem] sm:leading-tight">{title}</h1>
      {subtitle && <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-300">{subtitle}</p>}
      {children && <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-300">{children}</p>}
    </header>
  )
}

export function Panel({ id, title, note, subtitle, className, children }: { id: string; title: ReactNode; note?: ReactNode; subtitle?: ReactNode; className?: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className={`panel min-w-0 p-4 sm:p-5 ${className}`}>
      <h2 id={id} className="text-base font-semibold tracking-tight sm:text-lg">
        {title}
      </h2>
      {note && <p className="mt-1 max-w-2xl text-sm text-slate-400">{note}</p>}
      {subtitle && <p className="mt-1 max-w-2xl text-xs text-slate-400">{subtitle}</p>}
      <div className="mt-3">{children}</div>
    </section>
  )
}

/** A label from the results file (measured, estimated, ...), or a feature's status. */
export function Tag({ children, tip }: { children: ReactNode; tip?: string }) {
  return (
    <span
      title={tip}
      className="inline-block rounded-full border border-slate-700 px-1.5 align-middle text-[10px] leading-4 font-normal tracking-wide text-slate-400 uppercase"
    >
      {children}
    </span>
  )
}

export function CodeBlock({ code, label }: { code: string; label: string }) {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle')
  async function copy() {
    try {
      await navigator.clipboard.writeText(code)
      setState('copied')
    } catch {
      setState('failed') // no clipboard access: the text stays selectable
    }
    setTimeout(() => setState('idle'), 2000)
  }
  return (
    <figure className="min-w-0 overflow-hidden rounded-xl border border-slate-800 bg-slate-950 shadow-sm">
      <figcaption className="flex items-center justify-between gap-3 border-b border-slate-800 px-3 py-1.5 text-xs text-slate-400">
        {label}
        <button type="button" onClick={() => void copy()} className="btn-quiet px-2 py-0.5 text-xs">
          <span aria-live="polite">{state === 'copied' ? 'Copied' : state === 'failed' ? 'Select and copy' : 'Copy'}</span>
        </button>
      </figcaption>
      <pre tabIndex={0} aria-label={label} className="overflow-x-auto p-3 text-[13px] leading-6">
        <code>{code}</code>
      </pre>
    </figure>
  )
}

/** One headline figure: a small label, a large number with its label chip, and a comparison line. */
export function StatTile({ label, value, tag, foot, children }: { label: ReactNode; value?: ReactNode; tag?: ReactNode; foot?: ReactNode; children?: ReactNode }) {
  return (
    <div className="panel min-w-0 p-4">
      <p className="text-sm text-slate-400">{label}</p>
      {value != null && <p className="mt-2 flex flex-wrap items-baseline gap-2 text-[1.75rem] leading-none font-medium tabular-nums text-slate-50">{value}{tag}</p>}
      {foot && <p className="mt-2 text-xs text-slate-400">{foot}</p>}
      {children}
    </div>
  )
}
