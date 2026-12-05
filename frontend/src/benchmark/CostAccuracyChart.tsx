import { CartesianGrid, ErrorBar, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from 'recharts'
import {
  inr,
  inrRange,
  pct,
  pctRange,
  seconds,
  type BenchmarkResults,
  type Config,
  type Kind,
} from '../results.ts'
import { AXIS_TICK, HALO, Key, LabelTag, Marker, Term, TipBox, type Shape } from './parts.tsx'

/**
 * The cost-accuracy scatter (blueprint 10 and 17): every configuration on the same test
 * questions, cost across and accuracy up, with whiskers for both 95% intervals. Colour says which
 * kind of setup a point is; the shape says it again, and the table view below repeats every value.
 */

type Point = {
  key: string
  config: Config
  colour: string
  shape: Shape
  x: number // ₹ per 1,000 questions
  y: number // answered correctly, in %
  xErr: [number, number] // distances below and above x
  yErr: [number, number]
}

const SHAPE: Record<Kind, Shape> = {
  fixed: 'circle',
  neuroroute: 'diamond',
  shuffled: 'triangle',
  oracle: 'square',
}

export function colourOf(key: string, kind: Kind): string {
  if (kind === 'neuroroute') return `var(--nr-${key.replace('neuroroute_', '')})`
  return kind === 'fixed' ? 'var(--fixed)' : kind === 'shuffled' ? 'var(--shuffled)' : 'var(--oracle)'
}

// Names drawn beside the points that need one to be read; the rest are in the tooltip and table.
// Upper-right or lower-left of a point, clear of its own whiskers. Cost first sits almost on top of
// balanced, so one label names both.
const DIRECT: Record<string, { text: string; dx: number; dy: number; anchor: 'start' | 'middle' | 'end' }> = {
  fixed_L_rag: { text: 'Large model + handbook (today)', dx: -8, dy: -10, anchor: 'end' },
  neuroroute_cost: { text: 'NeuroRoute, cost first and balanced', dx: 9, dy: -10, anchor: 'start' },
  neuroroute_quality: { text: 'NeuroRoute, quality first', dx: 8, dy: 18, anchor: 'start' },
  fixed_M_rag: { text: 'Medium model + handbook', dx: -8, dy: 17, anchor: 'end' },
  fixed_S_rag: { text: 'Small model + handbook', dx: 6, dy: 19, anchor: 'start' },
  fixed_L_plain: { text: 'Large model alone', dx: 12, dy: 4, anchor: 'start' },
  oracle: { text: 'Oracle', dx: -12, dy: -8, anchor: 'end' },
  // The shuffled controls go unlabelled: theirs is the only triangle in the legend.
}

function toPoint(key: string, config: Config): Point | null {
  const { accuracy, inr_per_1k: cost } = config
  if (accuracy.value === null || cost.value === null) return null
  const x = cost.value
  const y = accuracy.value * 100
  const xci = cost.ci95 ?? [x, x]
  const yci = accuracy.ci95 ? [accuracy.ci95[0] * 100, accuracy.ci95[1] * 100] : [y, y]
  return {
    key,
    config,
    colour: colourOf(key, config.kind),
    shape: SHAPE[config.kind],
    x,
    y,
    xErr: [Math.max(x - xci[0], 0), Math.max(xci[1] - x, 0)],
    yErr: [Math.max(y - yci[0], 0), Math.max(yci[1] - y, 0)],
  }
}

function PointShape(props: { cx?: number; cy?: number; payload?: Point; isActive?: boolean }) {
  const { cx, cy, payload, isActive } = props
  if (cx === undefined || cy === undefined || !payload) return null
  const label = DIRECT[payload.key]
  return (
    <g>
      <circle cx={cx} cy={cy} r={12} fill="transparent" />
      <Marker shape={payload.shape} cx={cx} cy={cy} fill={payload.colour} r={isActive ? 6.5 : 5} />
      {label && (
        <text
          x={cx + label.dx}
          y={cy + label.dy}
          textAnchor={label.anchor}
          className="fill-slate-700 text-xs dark:fill-slate-200"
          {...HALO}
        >
          {label.text}
        </text>
      )}
    </g>
  )
}

function PointTip({ point }: { point: Point }) {
  const { accuracy, inr_per_1k: cost } = point.config
  return (
    <TipBox>
      <p>
        <strong className="text-sm">{pct(accuracy.value)}</strong> answered correctly
        {accuracy.ci95 && <span> (likely {pctRange(accuracy.ci95)})</span>}
        <LabelTag label={accuracy.label} />
      </p>
      <p className="mt-1">
        <strong className="text-sm">{inr(cost.value)}</strong> per 1,000 questions
        {cost.ci95 && <span> (likely {inrRange(cost.ci95)})</span>}
        <LabelTag label={cost.label} />
      </p>
      <p className="mt-1 text-slate-500 dark:text-slate-400">
        {point.config.name} · {point.config.n} questions
      </p>
    </TipBox>
  )
}

const SERIES: { kind: Kind; legend: string }[] = [
  { kind: 'fixed', legend: 'One model for every question' },
  { kind: 'neuroroute', legend: 'NeuroRoute' },
  { kind: 'shuffled', legend: 'Shuffled control' },
  { kind: 'oracle', legend: 'Oracle' },
]

export default function CostAccuracyChart({ results }: { results: BenchmarkResults }) {
  const points = results.order
    .map((key) => toPoint(key, results.configs[key]))
    .filter((p): p is Point => p !== null)
  const maxX = Math.ceil(Math.max(...points.map((p) => p.x + p.xErr[1])) / 50) * 50
  const minY = Math.floor(Math.min(...points.map((p) => p.y - p.yErr[0])) / 10) * 10
  const yTicks = Array.from({ length: (100 - minY) / 10 + 1 }, (_, i) => minY + i * 10)
  const xTicks = Array.from({ length: maxX / 50 + 1 }, (_, i) => i * 50)

  return (
    <div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600 dark:text-slate-300" aria-hidden="true">
        <Key shape="circle" fill="var(--fixed)">
          One model for every question
        </Key>
        <Key shape="diamond" fill="var(--nr-cost)">
          NeuroRoute, cost first
        </Key>
        <Key shape="diamond" fill="var(--nr-balanced)">
          balanced
        </Key>
        <Key shape="diamond" fill="var(--nr-quality)">
          quality first
        </Key>
        <Key shape="triangle" fill="var(--shuffled)">
          <Term tip="NeuroRoute's mix of models, dealt to the questions at random (seeded)">Shuffled control</Term>
        </Key>
        <Key shape="square" fill="var(--oracle)">
          <Term tip="For each question, the cheapest single model that got it right: the best routing could do">
            Oracle
          </Term>
        </Key>
      </div>

      <div className="mt-2 h-[460px]" role="img" aria-label="Scatter chart of accuracy against cost for every setup; the table below lists the same values.">
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 24, right: 24, bottom: 28, left: 8 }}>
            <CartesianGrid stroke="var(--grid)" />
            <XAxis
              type="number"
              dataKey="x"
              domain={[0, maxX]}
              ticks={xTicks}
              tick={AXIS_TICK}
              stroke="var(--axis)"
              tickFormatter={(v: number) => `₹${v}`}
              label={{ value: 'Cost per 1,000 questions (estimated)', position: 'bottom', offset: 8, fill: 'var(--ink-2)', fontSize: 12 }}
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
                return active && point ? <PointTip point={point} /> : null
              }}
            />
            {SERIES.map(({ kind, legend }) => (
              <Scatter
                key={kind}
                name={legend}
                data={points.filter((p) => p.config.kind === kind)}
                shape={PointShape}
                isAnimationActive={false}
              >
                <ErrorBar dataKey="xErr" direction="x" width={0} stroke={kind === 'neuroroute' ? 'var(--nr-balanced)' : colourOf('', kind)} strokeOpacity={0.55} strokeWidth={1.25} isAnimationActive={false} />
                <ErrorBar dataKey="yErr" direction="y" width={0} stroke={kind === 'neuroroute' ? 'var(--nr-balanced)' : colourOf('', kind)} strokeOpacity={0.55} strokeWidth={1.25} isAnimationActive={false} />
              </Scatter>
            ))}
          </ScatterChart>
        </ResponsiveContainer>
      </div>

      <details className="mt-3 text-sm">
        <summary className="cursor-pointer text-slate-600 dark:text-slate-300">Every setup as a table</summary>
        <ResultsTable results={results} />
      </details>
    </div>
  )
}

function ResultsTable({ results }: { results: BenchmarkResults }) {
  const head = 'px-2 py-1.5 text-left font-medium'
  const cell = 'px-2 py-1.5 tabular-nums'
  return (
    <div className="mt-2 overflow-x-auto">
      <table className="w-full min-w-[720px] text-xs">
        <thead className="border-b border-slate-200 text-slate-600 dark:border-slate-800 dark:text-slate-300">
          <tr>
            <th className={head}>Setup</th>
            <th className={head}>
              Answered correctly <LabelTag label="measured" />
            </th>
            <th className={head}>
              ₹ per 1,000 questions <LabelTag label="estimated" />
            </th>
            <th className={head}>
              <Term tip="P95 latency on the virtual clock: 95% of answers were faster">Slowest 1 in 20</Term>{' '}
              <LabelTag label="measured" />
            </th>
            <th className={head}>
              Answered by small / medium / large <LabelTag label="measured" />
            </th>
            <th className={head}>
              <Term tip="Escalation rate: the share of questions that moved to a bigger step">Moved up</Term>{' '}
              <LabelTag label="measured" />
            </th>
            <th className={head}>
              <Term tip="Verify rate: the share of answers a second model checked">Second-model check</Term>{' '}
              <LabelTag label="measured" />
            </th>
          </tr>
        </thead>
        <tbody>
          {results.order.map((key) => {
            const c = results.configs[key]
            return (
              <tr key={key} className="border-b border-slate-100 dark:border-slate-900">
                <td className="px-2 py-1.5">
                  <Key shape={SHAPE[c.kind]} fill={colourOf(key, c.kind)}>
                    {c.name}
                  </Key>
                </td>
                <td className={cell}>
                  {pct(c.accuracy.value)} <span className="text-slate-500">({pctRange(c.accuracy.ci95)})</span>
                </td>
                <td className={cell}>
                  {inr(c.inr_per_1k.value)} <span className="text-slate-500">({inrRange(c.inr_per_1k.ci95)})</span>
                </td>
                <td className={cell}>{seconds(c.latency_ms.p95.value)}</td>
                <td className={cell}>
                  {pct(c.tier_mix.S.value, 0)} / {pct(c.tier_mix.M.value, 0)} / {pct(c.tier_mix.L.value, 0)}
                </td>
                <td className={cell}>{pct(c.rates.escalation.value)}</td>
                <td className={cell}>{pct(c.rates.verify.value)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
