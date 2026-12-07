import { WrongList } from './benchmark/ProofPanel.tsx'
import { SafetyNetEvidence } from './Checks.tsx'
import { BREAK_IT, NEUROROUTE, NUMBER_CHECK, PROOF, RESULTS } from './evidence.ts'
import { pct } from './results.ts'
import { PageHeading, Panel, Tag } from './ui.tsx'

/** Safety and reliability: what went wrong, how often it stepped up, how well confidence tells
 * right from wrong, and what isn't built. Every number is from the frozen files (evidence.ts). */
export default function SafetyPage() {
  return (
    <div className="space-y-5">
      <PageHeading title="Safety and reliability">
        Evidence from tests on correctness, escalation, and the limits of the safety net.
      </PageHeading>
      <Rates />
      <div className="grid gap-5 xl:grid-cols-2">
        <SafetyNetEvidence />
        <BreakItTable />
        <NumberCheckPanel />
        <Confidence />
        {/* Two short panels share one column, so neither is stretched to the chart's height. */}
        <div className="grid content-start gap-5">
          <Handoff />
          <Privacy />
        </div>
      </div>
      <Panel
        id="misses"
        title={`Wrong on ${PROOF.wrong.length} of ${PROOF.questions} test questions`}
        note="NeuroRoute, balanced, test questions (measured)."
      >
        <WrongList wrong={PROOF.wrong} />
      </Panel>
    </div>
  )
}

function Rates() {
  const rows = [
    ['Checked by a second model', NEUROROUTE.rates.verify, 'Share of questions the verifier checked'],
    ['Stepped up', NEUROROUTE.rates.escalation, 'Moved to a bigger model or more effort'],
    ['Returned unsure', NEUROROUTE.rates.unsure, 'Stopped below the confidence bar'],
    ['No final answer', NEUROROUTE.rates.failure, 'The returned answer had no final line'],
  ] as const
  return (
    <Panel id="rates" title="How often the safety net acts" note={`NeuroRoute, balanced, ${RESULTS.questions} test questions.`}>
      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg bg-slate-800 lg:grid-cols-4">
        {rows.map(([name, n, what]) => (
          <div key={name} className="bg-slate-950 p-3">
            <dt className="text-sm text-slate-300">{name}</dt>
            <dd className="mt-1 text-2xl font-semibold tabular-nums">{pct(n.value)}</dd>
            <dd className="mt-1 text-xs text-slate-400">
              {what} <Tag>{n.label}</Tag>
            </dd>
          </div>
        ))}
      </dl>
    </Panel>
  )
}

function BreakItTable() {
  const rows = [
    ['Easy', BREAK_IT.by_category.easy],
    ['Moderate', BREAK_IT.by_category.moderate],
    ['Complex', BREAK_IT.by_category.complex],
    ['All', BREAK_IT.overall],
  ] as const
  return (
    <Panel
      id="break"
      title="Small model broken on purpose"
      note="Every small-model answer was corrupted before the checks, with the balanced setting. Caught means the corrupted answer was not returned. Nothing was tuned afterwards."
    >
      <table className="w-full max-w-xl text-sm">
        <thead className="text-left text-slate-400">
          <tr>
            <th scope="col" className="py-1 font-medium">Questions</th>
            <th scope="col" className="py-1 text-right font-medium">Caught</th>
            <th scope="col" className="py-1 text-right font-medium">
              <abbr title="Wilson 95% interval on the catch rate">Likely range</abbr>
            </th>
          </tr>
        </thead>
        <tbody className="tabular-nums">
          {rows.map(([name, c]) => (
            <tr key={name} className="border-t border-slate-800">
              <th scope="row" className="py-1.5 text-left font-normal">{name}</th>
              <td className={`py-1.5 text-right ${c.caught === 0 ? 'text-rose-300' : ''}`}>
                {c.caught} of {c.n}
              </td>
              <td className="py-1.5 text-right text-slate-400">
                {pct(c.wilson_95[0])} to {pct(c.wilson_95[1])}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-3 text-sm">
        <Tag>{BREAK_IT.label}</Tag>{' '}
        <a href="/playground" className="text-accent underline underline-offset-2">
          Try the switch in the playground
        </a>
      </p>
    </Panel>
  )
}

/** The number check (added 7 Dec): what it caught and what its false alarms cost, as measured. */
function NumberCheckPanel() {
  const { trial, break_it: broken, balanced } = NUMBER_CHECK
  const inr = (v: number) => `₹${v.toLocaleString('en-IN', { maximumFractionDigits: 2 })}`
  return (
    <Panel
      id="number-check"
      title={<>Number check <Tag>built, off</Tag></>}
      note="Built 7 Dec after the result above, measured, and switched off. When an answer used the handbook or the calculator, every number in it had to appear in the question, the handbook pages or a calculator result, or a bigger step ran. It caught broken answers, but on real questions it only stopped right ones and cost more, so the live service runs without it."
    >
      <dl className="grid gap-4 text-sm sm:grid-cols-3">
        <div>
          <dt className="text-slate-400">Broken answers caught</dt>
          <dd className="mt-1 text-lg font-semibold tabular-nums">
            {broken ? `${broken.after.overall.caught} of ${broken.after.overall.n}` : 'not run yet'}
          </dd>
          <dd className="text-slate-400">
            {broken ? `was ${broken.before.overall.caught} of ${broken.before.overall.n} without it` : 'break-it run with the check on'}
          </dd>
        </div>
        <div>
          <dt className="text-slate-400">Right answers flagged anyway</dt>
          <dd className="mt-1 text-lg font-semibold tabular-nums">
            {trial.right.flagged} of {trial.right.checked}
          </dd>
          <dd className="text-slate-400">
            practice questions; each costs an extra step. Real mistakes it flagged: {trial.wrong.flagged} of {trial.wrong.checked}
          </dd>
        </div>
        <div>
          <dt className="text-slate-400">Test questions, balanced</dt>
          <dd className="mt-1 text-lg font-semibold tabular-nums">
            {balanced ? `${pct(balanced.after.accuracy, 1)} right` : 'not run yet'}
          </dd>
          <dd className="text-slate-400">
            {balanced
              ? `was ${pct(balanced.before.accuracy, 1)}; ${inr(balanced.after.inr_per_1k)} vs ${inr(balanced.before.inr_per_1k)} per 1,000 questions`
              : 'accuracy and cost with the check on'}
          </dd>
        </div>
      </dl>
      <p className="mt-3 text-sm"><Tag>{NUMBER_CHECK.label}</Tag></p>
    </Panel>
  )
}

function Confidence() {
  const held = RESULTS.calibration.held_out_test
  const bins = held.reliability ?? []
  const most = Math.max(...bins.map((b) => b.rows), 1)
  return (
    <Panel
      id="confidence"
      title="How confident it was, and how often it was right"
      note={`${held.rows} judged rounds on the test questions, grouped by confidence score (measured).`}
    >
      <ul className="space-y-2 text-sm">
        {bins.map((b) => (
          <li key={b.from} className="grid grid-cols-[5.5rem_minmax(0,1fr)] items-center gap-x-3 sm:grid-cols-[5.5rem_minmax(0,1fr)_13rem]">
            <span className="tabular-nums">
              {pct(b.from, 0)} to {pct(b.to, 0)}
            </span>
            <span className="h-3 rounded bg-slate-800" aria-hidden="true">
              <span className="block h-3 rounded bg-accent" style={{ width: `${(b.rows / most) * 100}%` }} />
            </span>
            <span className="col-start-2 text-slate-400 tabular-nums sm:col-start-auto">
              {b.rows} rounds, right {pct(b.accuracy, 0)}
            </span>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

function Handoff() {
  return (
    <Panel id="handoff" title={<>When a request needs a person <Tag>built</Tag></>} className="border-amber-500/50 bg-amber-500/5">
      <p className="max-w-2xl text-sm text-slate-300">Recognized high-risk and account-takeover requests are stopped before a provider call. This is a rules-based stop; the demo does not connect to a staffed human-transfer system.</p>
    </Panel>
  )
}

function Privacy() {
  return <Panel id="privacy" title={<>Contact details are masked before a model call <Tag>built</Tag></>}>
    <p className="max-w-2xl text-sm text-slate-300">Email addresses and phone-like values recognized by the current masking rules are replaced before routing and trace storage. This is pattern-based masking, not a guarantee that every kind of personal information is detected.</p>
    <p className="mt-2 max-w-2xl text-sm text-slate-300"><strong className="text-slate-100">Not inside pictures.</strong> An attached image goes to the large model and the second-model check as it is: masking reads text only. Image calls are never cached and the picture is not saved in the trace.</p>
    <p className="mt-2 max-w-2xl text-sm text-slate-300"><strong className="text-slate-100">Not inside recordings.</strong> A spoken question goes to Groq's speech-to-text as it is, because a recording can't be masked; the transcript is masked before any other model sees it. The recording is never cached or saved.</p>
  </Panel>
}
