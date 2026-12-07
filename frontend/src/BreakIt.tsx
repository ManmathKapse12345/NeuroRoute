import type { Trace } from './api.ts'
import { untracedWords } from './traceGraph.ts'
import { Answer } from './Explain.tsx'
import { BREAK_IT } from './evidence.ts'
import { pct } from './results.ts'
import { Tag } from './ui.tsx'

/**
 * The break-it demonstration (blueprint 18, U1). The switch sends X-NeuroRoute-Chaos: break-small
 * with a real request; the API corrupts every small-model answer before the checks run. The result
 * below the switch is read from that request's trace: caught or missed, whichever happened.
 */

// The button's question. A refund-window question, because corrupting it changes the answer itself
// (the number of days). scripts/demo_check.py asks the same one.
export const BREAK_IT_QUESTION = 'How many days do annual-plan customers have to request a refund?'

export function BreakItSwitch({
  on,
  onToggle,
  onRun,
  busy,
}: {
  on: boolean
  onToggle: (on: boolean) => void
  onRun: () => void
  busy: boolean
}) {
  const measured = BREAK_IT.overall
  return (
    <section aria-labelledby="break-heading" className={`panel ${on ? 'border-rose-500! bg-rose-950/30!' : ''}`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="break-heading" className="card-title">
          Break the small model
        </h2>
        <button
          type="button"
          role="switch"
          aria-checked={on}
          onClick={() => onToggle(!on)}
          className="flex items-center gap-2 rounded-full text-sm font-medium"
        >
          <span aria-hidden="true" className={`flex h-6 w-11 items-center rounded-full p-0.5 ${on ? 'justify-end bg-rose-500' : 'justify-start bg-slate-700'}`}>
            <span className="h-5 w-5 rounded-full bg-white" />
          </span>
          {on ? 'On' : 'Off'}
        </button>
      </div>
      <p className="mt-2 max-w-3xl text-sm text-slate-300">
        When on, each question starts on the small model and its answer is made wrong on purpose (a number
        raised by a quarter, or another question's answer swapped in). The checks aren't told. You see
        whether they catch it.
      </p>
      <p className="mt-2 max-w-3xl text-sm text-amber-300">
        Measured result: {measured.caught} of {measured.n} caught ({pct(measured.catch_rate, 0)}) with the
        balanced setting <Tag>{BREAK_IT.label}</Tag>. Balanced doesn't double-check small-model answers. Best
        quality double-checks every answer; its catch rate hasn't been measured.
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button type="button" className="btn-primary" disabled={busy} onClick={onRun}>
          Switch on and ask a refund question
        </button>
        <span className="min-w-0 text-sm text-slate-400">{BREAK_IT_QUESTION}</span>
      </div>
    </section>
  )
}

const TIER_WORDS = { S: 'Small model', M: 'Medium model', L: 'Large model' } as const

/** What happened to a request whose small-model answer was corrupted. */
export function BreakItResult({ trace }: { trace: Trace }) {
  if (!trace.sabotaged) return null
  const returned = trace.rounds[trace.answer_round]
  const missed = returned.nodes.some((n) => n.sabotaged)
  return (
    <section aria-label="Break-it result" className={`rounded-lg border p-3 ${missed ? 'border-rose-500' : 'border-emerald-500'}`}>
      <p className={`font-semibold ${missed ? 'text-rose-300' : 'text-emerald-300'}`}>
        {missed
          ? `Missed: the broken answer was returned${trace.low_confidence ? ', marked unsure' : ' and not marked unsure'}.`
          : 'Caught: the broken answer was not returned.'}
      </p>
      <ol className="mt-2 space-y-3">
        {trace.rounds.map((round, i) => {
          const broken = round.nodes.some((n) => n.sabotaged)
          const check = round.nodes.find((n) => n.type === 'verify')
          return (
            <li key={i} className="border-t border-slate-800 pt-2 text-sm">
              <p className="font-medium">
                {TIER_WORDS[round.plan.tier]}
                {broken && <span className="ml-2 text-rose-300">broken on purpose</span>}
                {i === trace.answer_round && <span className="ml-2 text-accent">returned to the customer</span>}
              </p>
              {round.answer && (
                <div className="mt-1 max-h-40 overflow-y-auto rounded-md bg-slate-950 p-2 text-slate-300">
                  <Answer text={round.answer} />
                </div>
              )}
              <p className="mt-1 text-slate-400">
                Second-model check:{' '}
                {check?.verdict
                  ? `${check.verdict.verdict}${check.verdict.issue ? ` (${check.verdict.issue})` : ''}`
                  : check
                    ? 'did not finish'
                    : 'not run'}
                {round.p_correct !== null && round.p_correct !== undefined && (
                  <>
                    . Confidence {pct(round.p_correct, 0)}
                    {round.threshold !== null && round.threshold !== undefined && `, needed ${pct(round.threshold, 0)}`}
                  </>
                )}
                {round.decision === 'escalate' && <span className="text-violet-accent">. Stepped up.</span>}
              </p>
              <p className="mt-1 text-slate-400">
                Number check:{' '}
                {!round.number_check
                  ? 'not run (no handbook or calculator)'
                  : untracedWords(round) ?? 'every number found in a source'}
              </p>
            </li>
          )
        })}
      </ol>
    </section>
  )
}
