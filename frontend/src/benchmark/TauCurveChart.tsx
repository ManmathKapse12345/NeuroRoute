import { CartesianGrid, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from 'recharts'
import { inr, pct, type BenchmarkResults, type Preference, type TauPoint } from '../results.ts'
import { AXIS_TICK, HALO, Key, LabelTag, Marker, TipBox } from './parts.tsx'

/**
 * The τ curve (approved 4 Dec, M4): how escalation rate and accuracy change when the confidence
 * bar moves, replayed over calibration walks with every threshold shifted by the same amount. It is
 * calibration data, never mixed with the test points: the test split shows only the three
 * preferences as they ran (in the scatter above).
 */

const NAMES: Record<Preference, string> = { cost: 'cost first', balanced: 'balanced', quality: 'quality first' }
const PREFERENCES: Preference[] = ['cost', 'balanced', 'quality']

type Point = { x: number; y: number; entry: TauPoint; last: boolean }

function shiftText(shift: number): string {
  if (shift === 0) return 'as frozen'
  return `every threshold ${shift > 0 ? 'raised' : 'lowered'} by ${Math.abs(shift).toFixed(2)}`
}

function curve(results: BenchmarkResults, preference: Preference): Point[] {
  const entries = results.tau_curve
    .filter((e) => e.preference === preference && e.accuracy.value !== null && e.escalation.value !== null)
    .sort((a, b) => a.shift - b.shift)
  return entries.map((entry, i) => ({
    x: (entry.escalation.value as number) * 100,
    y: (entry.accuracy.value as number) * 100,
    entry,
    last: i === entries.length - 1,
  }))
}

function shapeFor(preference: Preference) {
  const fill = `var(--nr-${preference})`
  return function TauPointShape(props: { cx?: number; cy?: number; payload?: Point; isActive?: boolean }) {
    const { cx, cy, payload, isActive } = props
    if (cx === undefined || cy === undefined || !payload) return null
    const frozen = payload.entry.shift === 0
    return (
      <g>
        <circle cx={cx} cy={cy} r={12} fill="transparent" />
        {frozen && <circle cx={cx} cy={cy} r={9} fill="none" stroke={fill} strokeWidth={2} />}
        <Marker shape="diamond" cx={cx} cy={cy} fill={fill} r={isActive ? 5.5 : 4} />
        {payload.last && (
          <text x={cx + 10} y={cy + 4} className="fill-slate-700 text-xs dark:fill-slate-200" {...HALO}>
            {NAMES[preference]}
          </text>
        )}
      </g>
    )
  }
}

const SHAPES = Object.fromEntries(PREFERENCES.map((p) => [p, shapeFor(p)])) as Record<Preference, ReturnType<typeof shapeFor>>

export default function TauCurveChart({ results }: { results: BenchmarkResults }) {
  const lines = PREFERENCES.map((p) => ({ preference: p, points: curve(results, p) }))
  const all = lines.flatMap((l) => l.points)
  if (all.length === 0) return <p className="text-sm text-slate-500">No calibration walks were analysed.</p>
  const maxX = Math.max(5, Math.ceil(Math.max(...all.map((p) => p.x)) / 5) * 5)
  const minY = Math.floor(Math.min(...all.map((p) => p.y)) / 5) * 5
  const questions = all[0].entry.questions
  const xTicks = Array.from({ length: maxX / 5 + 1 }, (_, i) => i * 5)
  const yTicks = Array.from({ length: (100 - minY) / 5 + 1 }, (_, i) => minY + i * 5)

  return (
    <div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600 dark:text-slate-300" aria-hidden="true">
        {PREFERENCES.map((p) => (
          <Key key={p} shape="diamond" line fill={`var(--nr-${p})`}>
            NeuroRoute, {NAMES[p]}
          </Key>
        ))}
        <span className="inline-flex items-center gap-1.5">
          <svg width="16" height="14" aria-hidden="true">
            <circle cx="8" cy="7" r="5.5" fill="none" stroke="var(--ink-2)" strokeWidth="1.5" />
          </svg>
          the thresholds the test runs used
        </span>
      </div>
      <div className="mt-2 h-[320px]" role="img" aria-label={`Line chart: accuracy against escalation rate on the ${questions} calibration questions as every confidence threshold moves.`}>
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 16, right: 24, bottom: 28, left: 8 }}>
            <CartesianGrid stroke="var(--grid)" />
            <XAxis
              type="number"
              dataKey="x"
              domain={[0, maxX]}
              ticks={xTicks}
              tick={AXIS_TICK}
              stroke="var(--axis)"
              tickFormatter={(v: number) => `${v}%`}
              label={{ value: 'Escalation rate on calibration questions (measured)', position: 'bottom', offset: 8, fill: 'var(--ink-2)', fontSize: 12 }}
            />
            <YAxis
              type="number"
              dataKey="y"
              domain={[minY, 100]}
              ticks={yTicks}
              tick={AXIS_TICK}
              stroke="var(--axis)"
              tickFormatter={(v: number) => `${v}%`}
              label={{ value: 'Answered correctly (measured)', angle: -90, position: 'insideLeft', offset: 10, dy: 90, fill: 'var(--ink-2)', fontSize: 12 }}
            />
            <Tooltip
              cursor={false}
              isAnimationActive={false}
              content={({ active, payload }) => {
                const point = payload?.[0]?.payload as Point | undefined
                if (!active || !point) return null
                const { entry } = point
                return (
                  <TipBox>
                    <p>
                      <strong className="text-sm">{pct(entry.accuracy.value)}</strong> answered correctly
                      <LabelTag label={entry.accuracy.label} />
                    </p>
                    <p className="mt-1">
                      <strong className="text-sm">{inr(entry.inr_per_1k.value)}</strong> per 1,000 questions
                      <LabelTag label={entry.inr_per_1k.label} />
                    </p>
                    <p className="mt-1">
                      {pct(entry.escalation.value)} moved up to a bigger step
                      <LabelTag label={entry.escalation.label} />
                    </p>
                    <p className="mt-1 text-slate-500 dark:text-slate-400">
                      NeuroRoute, {NAMES[entry.preference]}: {shiftText(entry.shift)} (τ shift {entry.shift > 0 ? '+' : ''}
                      {entry.shift.toFixed(2)}) · {entry.questions} calibration questions
                    </p>
                  </TipBox>
                )
              }}
            />
            {lines.map(({ preference, points }) => (
              <Scatter
                key={preference}
                name={NAMES[preference]}
                data={points}
                line={{ stroke: `var(--nr-${preference})`, strokeWidth: 2 }}
                lineType="joint"
                shape={SHAPES[preference]}
                isAnimationActive={false}
              />
            ))}
          </ScatterChart>
        </ResponsiveContainer>
      </div>
      <details className="mt-3 text-sm">
        <summary className="cursor-pointer text-slate-600 dark:text-slate-300">The curve as a table</summary>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full min-w-[560px] text-xs">
            <thead className="border-b border-slate-200 text-slate-600 dark:border-slate-800 dark:text-slate-300">
              <tr>
                <th className="px-2 py-1.5 text-left font-medium">Preference</th>
                <th className="px-2 py-1.5 text-left font-medium">Threshold shift (τ)</th>
                <th className="px-2 py-1.5 text-left font-medium">
                  Answered correctly <LabelTag label="measured" />
                </th>
                <th className="px-2 py-1.5 text-left font-medium">
                  ₹ per 1,000 questions <LabelTag label="estimated" />
                </th>
                <th className="px-2 py-1.5 text-left font-medium">
                  Moved up <LabelTag label="measured" />
                </th>
              </tr>
            </thead>
            <tbody>
              {lines.flatMap(({ preference, points }) =>
                points.map(({ entry }) => (
                  <tr key={`${preference}${entry.shift}`} className="border-b border-slate-100 tabular-nums dark:border-slate-900">
                    <td className="px-2 py-1">{NAMES[preference]}</td>
                    <td className="px-2 py-1">
                      {entry.shift > 0 ? '+' : ''}
                      {entry.shift.toFixed(2)}
                      {entry.shift === 0 && ' (as frozen)'}
                    </td>
                    <td className="px-2 py-1">{pct(entry.accuracy.value)}</td>
                    <td className="px-2 py-1">{inr(entry.inr_per_1k.value)}</td>
                    <td className="px-2 py-1">{pct(entry.escalation.value)}</td>
                  </tr>
                )),
              )}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  )
}
