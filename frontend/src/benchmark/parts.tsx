import { Component, createContext, useContext, type ReactNode } from 'react'
import type { Label } from '../results.ts'

/** results.json's definitions of measured, estimated and projected, for the label tooltips. */
export const LabelsContext = createContext<Record<Label, string> | null>(null)

/** The label every number carries (CLAUDE.md, "Honesty in docs and UI"). Hover for its meaning. */
export function LabelTag({ label }: { label: Label }) {
  const labels = useContext(LabelsContext)
  return (
    <span
      title={labels?.[label]}
      className="ml-1.5 inline-block rounded-full border px-1.5 align-middle text-[10px] leading-4 font-normal tracking-wide uppercase border-slate-700 text-slate-400"
    >
      {label}
    </span>
  )
}

/** Plain words first, the technical term on hover (CLAUDE.md, "Plain language in the UI"). */
export function Term({ children, tip }: { children: ReactNode; tip: string }) {
  return (
    <abbr title={tip} className="cursor-help no-underline decoration-dotted underline-offset-2 hover:underline">
      {children}
    </abbr>
  )
}

export type Shape = 'circle' | 'square' | 'triangle' | 'diamond'

/** One marker, centred on (cx, cy), with a 2px ring in the surface colour so overlaps stay legible. */
export function Marker({ shape, cx, cy, fill, r = 5 }: { shape: Shape; cx: number; cy: number; fill: string; r?: number }) {
  const ring = { stroke: 'var(--surface)', strokeWidth: 2, fill }
  switch (shape) {
    case 'circle':
      return <circle cx={cx} cy={cy} r={r} {...ring} />
    case 'square':
      return <rect x={cx - r} y={cy - r} width={2 * r} height={2 * r} rx={1.5} {...ring} />
    case 'triangle': {
      const h = r * 1.25
      return <polygon points={`${cx},${cy - h} ${cx + h},${cy + h * 0.8} ${cx - h},${cy + h * 0.8}`} {...ring} />
    }
    case 'diamond': {
      const h = r * 1.35
      return <polygon points={`${cx},${cy - h} ${cx + h},${cy} ${cx},${cy + h} ${cx - h},${cy}`} {...ring} />
    }
  }
}

/** A legend entry: the mark beside the text (text never wears the series colour). */
export function Key({ shape, fill, line, children }: { shape?: Shape; fill: string; line?: boolean; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <svg width="16" height="14" aria-hidden="true" className="shrink-0">
        {line && <line x1="0" y1="7" x2="16" y2="7" stroke={fill} strokeWidth="2" strokeLinecap="round" />}
        {shape && <Marker shape={shape} cx={8} cy={7} fill={fill} r={4.5} />}
      </svg>
      {children}
    </span>
  )
}

/** The box a chart's tooltip draws in: values lead, names follow. */
export function TipBox({ children }: { children: ReactNode }) {
  return (
    <div className="max-w-72 rounded-lg border bg-white px-3 py-2 text-xs shadow-md border-slate-700 dark:bg-slate-900">
      {children}
    </div>
  )
}

/** One chart that can't be drawn says so, instead of blanking the whole page. */
class ChartBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    return this.state.failed ? (
      <p className="text-sm text-rose-600 dark:text-rose-400">This chart could not be drawn from the results file.</p>
    ) : (
      this.props.children
    )
  }
}

/** A chart with a one-line caption; `more` holds the longer explanation, one click down. */
export function ChartCard({ id, title, children, caption, more }: { id: string; title: ReactNode; children: ReactNode; caption?: ReactNode; more?: ReactNode }) {
  return (
    <section aria-labelledby={id} className="chart-card rounded-2xl border p-4 shadow-sm border-slate-800 sm:p-5">
      <h2 id={id} className="text-lg font-semibold tracking-tight">
        {title}
      </h2>
      {caption && <div className="mt-1 text-sm text-slate-300">{caption}</div>}
      <div className="mt-3">
        <ChartBoundary>{children}</ChartBoundary>
      </div>
      {more && <details className="mt-3 text-sm text-slate-300"><summary className="cursor-pointer text-xs font-medium text-slate-400">More detail</summary><div className="mt-2">{more}</div></details>}
    </section>
  )
}

export const AXIS_TICK = { fill: 'var(--ink-2)', fontSize: 12 }

/** A halo in the surface colour behind a direct label, so a whisker or line crossing it can't cut the text. */
export const HALO = { paintOrder: 'stroke', stroke: 'var(--surface)', strokeWidth: 4, strokeLinejoin: 'round' } as const
