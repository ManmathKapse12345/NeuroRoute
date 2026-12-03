import { CartesianGrid, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from 'recharts'
import { pct, type BenchmarkResults, type ReliabilityBin } from '../results.ts'
import { AXIS_TICK, Key, LabelTag, Marker, Term, TipBox, type Shape } from './parts.tsx'

/**
 * The reliability diagram (blueprint 10): when NeuroRoute's confidence model said "x% sure", how
 * often was the answer right? Points on the diagonal keep their promise. Two sets: rounds judged
 * on the test split (held out) and the calibration split's cross-validated predictions. A bigger
 * point stands for more answers.
 */

type Split = 'test' | 'calibration'
type Point = { x: number; y: number; bin: ReliabilityBin; split: Split }

const SPLITS: Record<Split, { name: string; shape: Shape; colour: string }> = {
  test: { name: 'Test questions (held out)', shape: 'circle', colour: 'var(--split-test)' },
  calibration: { name: 'Calibration questions (cross-validated)', shape: 'square', colour: 'var(--split-cal)' },
}

function toPoints(bins: ReliabilityBin[] | undefined, split: Split): Point[] {
  return (bins ?? [])
    .filter((b) => b.rows > 0 && b.mean_p !== undefined && b.accuracy !== undefined)
    .map((bin) => ({ x: (bin.mean_p as number) * 100, y: (bin.accuracy as number) * 100, bin, split }))
}

function radius(rows: number): number {
  return 3.5 + 1.6 * Math.log10(rows + 1) // 3 answers ≈ 4.5px, 750 answers ≈ 8px
}

function ReliabilityShape(props: { cx?: number; cy?: number; payload?: Point; isActive?: boolean }) {
  const { cx, cy, payload, isActive } = props
  if (cx === undefined || cy === undefined || !payload) return null
  const { shape, colour } = SPLITS[payload.split]
  return (
    <g>
      <circle cx={cx} cy={cy} r={12} fill="transparent" />
      <Marker shape={shape} cx={cx} cy={cy} fill={colour} r={radius(payload.bin.rows) + (isActive ? 1.5 : 0)} />
    </g>
  )
}

function auroc(value: number | null | undefined, ci: [number, number] | null | undefined): string {
  if (value === null || value === undefined) return 'n/a'
  return `${pct(value)}${ci ? ` (likely ${pct(ci[0])}–${pct(ci[1])})` : ''}`
}

export default function ReliabilityChart({ results }: { results: BenchmarkResults }) {
  const { cross_validated: cv, held_out_test: test } = results.calibration
  // Calibration first, so the test points draw on top of it.
  const series: { split: Split; points: Point[] }[] = [
    { split: 'calibration', points: toPoints(cv.reliability, 'calibration') },
    { split: 'test', points: toPoints(test.reliability, 'test') },
  ]

  return (
    <div>
      <dl className="grid gap-3 text-sm sm:grid-cols-2">
        {(
          [
            ['test', test.auroc, test.auroc_95, test.ece, test.rows, test.questions],
            ['calibration', cv.auroc, cv.auroc_95, cv.ece, cv.rows, cv.questions],
          ] as const
        ).map(([split, a, ci, ece, rows, questions]) => (
          <div key={split} className="rounded-lg bg-slate-50 p-3 dark:bg-slate-900">
            <dt className="text-xs text-slate-500 dark:text-slate-400">
              <Key shape={SPLITS[split].shape} fill={SPLITS[split].colour}>
                {SPLITS[split].name}: {rows} answers from {questions} questions
              </Key>
            </dt>
            <dd className="mt-1">
              Pick one right and one wrong answer: the right one was rated surer{' '}
              <strong>{auroc(a, ci)}</strong> of the time{' '}
              <Term tip="AUROC: the area under the ROC curve; 50% is a coin toss">(AUROC)</Term>
              <LabelTag label="measured" />
            </dd>
            <dd className="mt-1">
              Promised and actual hit rates differed by <strong>{ece === undefined ? 'n/a' : `${(ece * 100).toFixed(1)} points`}</strong> on
              average <Term tip="ECE: expected calibration error, over five equal-width bins">(ECE)</Term>
              <LabelTag label="measured" />
            </dd>
          </div>
        ))}
      </dl>

      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600 dark:text-slate-300" aria-hidden="true">
        {(['test', 'calibration'] as const).map((split) => (
          <Key key={split} shape={SPLITS[split].shape} fill={SPLITS[split].colour}>
            {SPLITS[split].name}
          </Key>
        ))}
        <Key line fill="var(--axis)">on this line: kept its promise</Key>
        <span>a bigger point stands for more answers</span>
      </div>

      <div className="mt-2 h-[340px] max-w-[560px]" role="img" aria-label="Reliability diagram: actual share right against promised confidence; the table below lists the same values.">
        <ResponsiveContainer width="100%" height="100%">
          <ScatterChart margin={{ top: 12, right: 24, bottom: 28, left: 8 }}>
            <CartesianGrid stroke="var(--grid)" />
            <XAxis
              type="number"
              dataKey="x"
              domain={[0, 100]}
              ticks={[0, 20, 40, 60, 80, 100]}
              tick={AXIS_TICK}
              stroke="var(--axis)"
              tickFormatter={(v: number) => `${v}%`}
              label={{ value: 'How sure it said it was', position: 'bottom', offset: 8, fill: 'var(--ink-2)', fontSize: 12 }}
            />
            <YAxis
              type="number"
              dataKey="y"
              domain={[0, 100]}
              ticks={[0, 20, 40, 60, 80, 100]}
              tick={AXIS_TICK}
              stroke="var(--axis)"
              tickFormatter={(v: number) => `${v}%`}
              label={{ value: 'How often it was right', angle: -90, position: 'insideLeft', offset: 10, dy: 70, fill: 'var(--ink-2)', fontSize: 12 }}
            />
            <ReferenceLine
              segment={[
                { x: 0, y: 0 },
                { x: 100, y: 100 },
              ]}
              stroke="var(--axis)"
              strokeWidth={1.5}
            />
            <Tooltip
              cursor={false}
              isAnimationActive={false}
              content={({ active, payload }) => {
                const point = payload?.[0]?.payload as Point | undefined
                if (!active || !point) return null
                const { bin } = point
                return (
                  <TipBox>
                    <p>
                      Said <strong className="text-sm">{pct(bin.mean_p, 0)}</strong> sure on average, right{' '}
                      <strong className="text-sm">{pct(bin.accuracy, 0)}</strong> of the time
                      <LabelTag label="measured" />
                    </p>
                    <p className="mt-1 text-slate-500 dark:text-slate-400">
                      {bin.rows} answers rated {pct(bin.from, 0)}–{pct(bin.to, 0)} · {SPLITS[point.split].name}
                    </p>
                  </TipBox>
                )
              }}
            />
            {series.map(({ split, points }) => (
              <Scatter key={split} name={SPLITS[split].name} data={points} shape={ReliabilityShape} isAnimationActive={false} />
            ))}
          </ScatterChart>
        </ResponsiveContainer>
      </div>

      <details className="mt-3 text-sm">
        <summary className="cursor-pointer text-slate-600 dark:text-slate-300">The diagram as a table</summary>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full min-w-[520px] text-xs">
            <thead className="border-b border-slate-200 text-slate-600 dark:border-slate-800 dark:text-slate-300">
              <tr>
                <th className="px-2 py-1.5 text-left font-medium">Questions</th>
                <th className="px-2 py-1.5 text-left font-medium">Rated</th>
                <th className="px-2 py-1.5 text-left font-medium">Answers</th>
                <th className="px-2 py-1.5 text-left font-medium">
                  Said sure, on average <LabelTag label="measured" />
                </th>
                <th className="px-2 py-1.5 text-left font-medium">
                  Actually right <LabelTag label="measured" />
                </th>
              </tr>
            </thead>
            <tbody>
              {(
                [
                  ['test', test.reliability ?? []],
                  ['calibration', cv.reliability],
                ] as const
              ).flatMap(([split, bins]) =>
                bins.map((bin) => (
                  <tr key={`${split}${bin.from}`} className="border-b border-slate-100 tabular-nums dark:border-slate-900">
                    <td className="px-2 py-1">{SPLITS[split].name}</td>
                    <td className="px-2 py-1">
                      {pct(bin.from, 0)}–{pct(bin.to, 0)}
                    </td>
                    <td className="px-2 py-1">{bin.rows}</td>
                    <td className="px-2 py-1">{pct(bin.mean_p)}</td>
                    <td className="px-2 py-1">{pct(bin.accuracy)}</td>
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
