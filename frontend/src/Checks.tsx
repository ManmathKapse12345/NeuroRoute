import { CHECKS, MEDIUM, BASELINE, NEUROROUTE, RESULTS } from './evidence.ts'
import { inr, pct, points, seconds } from './results.ts'
import { Panel, Tag } from './ui.tsx'

/**
 * The comparisons the headline leaves out (added 5 Dec): always using the medium model, which
 * matches NeuroRoute on this benchmark, and what the safety net did and didn't do. Read from the
 * results file built into the page; nothing is computed here.
 */

const SETUPS = [
  [BASELINE, "Large model + handbook (Priya's pipeline today)"],
  [MEDIUM, 'Medium model + handbook, always'],
  [NEUROROUTE, 'NeuroRoute, balanced'],
] as const

const CATEGORIES = [
  ['easy', 'Easy'],
  ['moderate', 'Moderate'],
  ['complex', 'Complex'],
] as const

export function MediumComparison() {
  const versus = CHECKS.static_medium.neuroroute_balanced_minus_this
  return (
    <Panel
      id="medium"
      title="Against always using the medium model"
      note={`The same ${RESULTS.questions} test questions. On this benchmark a fixed medium model is as accurate, cheaper and faster than NeuroRoute.`}
    >
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-slate-400">
            <tr>
              <th scope="col" className="py-1 font-medium">Setup</th>
              <th scope="col" className="py-1 pl-2 text-right font-medium">Correct</th>
              <th scope="col" className="py-1 pl-2 text-right font-medium">Per 1,000</th>
              <th scope="col" className="py-1 pl-2 text-right font-medium">
                <abbr title="P95: 1 answer in 20 took longer">Slowest 1 in 20</abbr>
              </th>
            </tr>
          </thead>
          <tbody className="tabular-nums">
            {SETUPS.map(([config, name]) => (
              <tr key={name} className="border-t border-slate-800">
                <th scope="row" className="py-1.5 text-left font-normal">{name}</th>
                <td className="py-1.5 pl-2 text-right">{pct(config.accuracy.value)}</td>
                <td className="py-1.5 pl-2 text-right">{inr(config.inr_per_1k.value)}</td>
                <td className="py-1.5 pl-2 text-right">{seconds(config.latency_ms.p95.value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-slate-400">
        Correct and time <Tag>measured</Tag>; cost <Tag>estimated</Tag>. Question by question, NeuroRoute cost{' '}
        {versus.cost_ratio.value?.toFixed(2)} times the medium model (likely {versus.cost_ratio.ci95?.[0].toFixed(2)} to{' '}
        {versus.cost_ratio.ci95?.[1].toFixed(2)}), with an accuracy difference of {points(versus.accuracy_diff.value)}.
      </p>
      <h3 className="mt-4 text-sm font-semibold">Where routing pays, and where it doesn't</h3>
      <dl className="mt-1 text-sm">
        {CATEGORIES.map(([key, name]) => (
          <div key={key} className="grid gap-x-3 border-t border-slate-800 py-1.5 sm:grid-cols-[7rem_minmax(0,1fr)]">
            <dt>{name} questions</dt>
            <dd className="text-slate-300 tabular-nums">
              NeuroRoute {inr(NEUROROUTE.by_category[key].inr_per_1k.value)} per 1,000, medium{' '}
              {inr(MEDIUM.by_category[key].inr_per_1k.value)}. Correct: {pct(NEUROROUTE.by_category[key].accuracy.value)}{' '}
              against {pct(MEDIUM.by_category[key].accuracy.value)}.
            </dd>
          </div>
        ))}
      </dl>
    </Panel>
  )
}

export function SafetyNetEvidence() {
  const own = CHECKS.own_trace
  const { quality_test: test, calibration_walks: walks } = CHECKS.verifier
  const verifier = [
    ['Test questions, best quality', test],
    ['Calibration questions, every step checked', walks],
  ] as const
  return (
    <Panel
      id="net"
      title="What the safety net did"
      note={
        <>
          Counted from the logged answers <Tag tip={CHECKS.label_meaning}>{CHECKS.label}</Tag>
        </>
      }
    >
      <p className="max-w-2xl text-sm text-slate-300">
        NeuroRoute's first answers were right on <strong>{own.first_answer_right}</strong> of {own.questions} test
        questions, its final answers on <strong>{own.final_right}</strong>. {own.second_round} questions got a second
        round: it fixed {own.fixed} and broke {own.broken}.
      </p>
      <h3 className="mt-4 text-sm font-semibold">The second model rarely catches a wrong answer</h3>
      <dl className="mt-1 text-sm">
        {verifier.map(([name, v]) => (
          <div key={name} className="border-t border-slate-800 py-1.5">
            <dt className="text-slate-400">{name}</dt>
            <dd className="tabular-nums">
              Flagged <strong className="text-rose-300">{v.wrong_flagged} of {v.wrong}</strong> wrong answers and passed{' '}
              {v.wrong_passed}. Also flagged {v.right_flagged} of {v.right} right ones.
            </dd>
          </div>
        ))}
      </dl>
    </Panel>
  )
}
