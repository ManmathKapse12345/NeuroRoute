import { useState } from 'react'
import { estimateSavings, type EstimateResponse } from './api.ts'
import { pct } from './results.ts'
import { PageHeading, Panel, StatTile, Tag } from './ui.tsx'

/**
 * Your savings (strategy row 23, a Could; added 7 Dec): Priya pastes past questions and sees what
 * NeuroRoute would have cost on a month like that, against her pipeline today. POST /v1/estimate
 * sorts them with the local embedding model and prices the mix with the frozen benchmark costs; it
 * calls no model and stores nothing. Every money figure is labelled projected.
 */

const TIPS = {
  projected: 'An estimate scaled to your mix and volume from the frozen benchmark costs; not measured on your traffic.',
  measured: 'Counted on the 90 held-out test questions.',
} as const

function Label({ kind }: { kind: keyof typeof TIPS }) {
  return <span className="ml-1.5 align-middle"><Tag tip={TIPS[kind]}>{kind}</Tag></span>
}

const SAMPLE = [
  'What does SSL stand for?',
  'Can I get a refund 20 days after upgrading to Pro?',
  "We're on Starter and upgrading to Pro with 18 days left in our 30-day cycle. What do we pay today, with GST?",
  'How do I reset my password?',
  'Thanks, that fixed it!',
].join('\n')

const CATEGORY_WORDS = { easy: 'Easy', moderate: 'Moderate', complex: 'Complex' } as const

export default function SavingsPage() {
  const [text, setText] = useState('')
  const [perDay, setPerDay] = useState(1000)
  const [result, setResult] = useState<EstimateResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const questions = text.split('\n').map((line) => line.trim()).filter(Boolean)

  async function run() {
    setLoading(true)
    setError(null)
    try {
      setResult(await estimateSavings(questions, perDay))
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'unknown error')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="space-y-5">
      <PageHeading title="What would NeuroRoute save me?">
        Paste questions your support assistant already gets. We sort them by how hard similar benchmark questions were and price a month of them both ways. No model is called and nothing is saved.
      </PageHeading>

      <Panel id="savings-input" title="Your questions" note="One per line, up to 100. Emails and phone numbers are fine: the text never leaves this request.">
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault()
            void run()
          }}
        >
          <textarea
            value={text}
            onChange={(event) => setText(event.target.value)}
            rows={7}
            placeholder={SAMPLE}
            aria-label="Your past questions, one per line"
            className="w-full resize-y rounded-xl border border-slate-700 bg-slate-950/80 px-4 py-3 text-sm text-slate-100 placeholder-slate-500 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/15"
          />
          <div className="flex flex-wrap items-end gap-3">
            <label className="text-sm text-slate-300">
              Questions a day
              <input
                type="number"
                min={1}
                value={perDay}
                onChange={(event) => setPerDay(Math.max(1, Number(event.target.value) || 1))}
                className="mt-1 block w-40 rounded-lg border border-slate-700 bg-slate-950/80 px-3 py-2 text-sm tabular-nums focus:border-accent focus:outline-none"
              />
            </label>
            <button type="button" className="btn-quiet" onClick={() => setText(SAMPLE)}>Use sample questions</button>
            <button type="submit" className="btn-primary ml-auto" disabled={loading || questions.length === 0}>
              {loading ? 'Estimating…' : `Estimate for ${questions.length} question${questions.length === 1 ? '' : 's'}`}
            </button>
          </div>
          {error && <p role="alert" className="text-sm text-rose-600 dark:text-rose-300">{error}</p>}
        </form>
      </Panel>

      {result && <Result result={result} sent={questions} />}
    </div>
  )
}

function Result({ result, sent }: { result: EstimateResponse; sent: string[] }) {
  const p = result.projection
  const check = result.check as { agreed: number; questions: number } | null
  const sorted = Object.values(result.counts).reduce((a, b) => a + b, 0)
  const rupees = (value: number) => `₹${value.toLocaleString('en-IN', { maximumFractionDigits: 0 })}`
  return (
    <>
      {p ? (
        <section aria-label="Projection" className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile label="With NeuroRoute, balanced" value={rupees(p.neuroroute.inr_per_month)} tag={<Label kind="projected" />} foot={`a month at ${p.per_day.toLocaleString()} questions a day`} />
          <StatTile label="Large model + handbook (today)" value={rupees(p.baseline.inr_per_month)} tag={<Label kind="projected" />} foot={`the same ${p.days}-day month`} />
          <StatTile
            label="Projected saving"
            value={p.saved_pct === null || p.saved_pct === undefined ? 'n/a' : `${pct(Math.abs(p.saved_pct), 0)} ${p.saved_pct >= 0 ? 'less' : 'more'}`}
            tag={<Label kind="projected" />}
            foot={`${rupees(Math.abs(p.baseline.inr_per_month - p.neuroroute.inr_per_month))} a month`}
          />
          <StatTile
            label="How sure the sorting is"
            value={check ? `${check.agreed} of ${check.questions}` : 'n/a'}
            tag={<Label kind="measured" />}
            foot="test questions sorted into their real category"
          />
        </section>
      ) : (
        <p className="panel text-sm text-slate-300">None of these questions is like anything in the benchmark, so there is no mix to price.</p>
      )}

      <div className="grid items-start gap-5 xl:grid-cols-2">
        <Panel id="savings-mix" title="How your questions were sorted" note={`${sorted} sorted${result.unlike ? ` · ${result.unlike} unlike anything tested, left out` : ''}`}>
          <ul className="space-y-1.5 text-sm">
            {(['easy', 'moderate', 'complex'] as const).map((c) => <li key={c} className="flex items-center gap-2">
              {CATEGORY_WORDS[c]}
              <span className="ml-auto tabular-nums text-slate-400">{result.counts[c]} · {sorted ? pct(result.counts[c] / sorted, 0) : 'n/a'}</span>
            </li>)}
          </ul>
          <details className="mt-4 text-sm">
            <summary className="cursor-pointer text-slate-400">Each question</summary>
            <ul className="mt-2 divide-y divide-slate-800">
              {result.questions.map((q, n) => <li key={n} className="flex flex-col gap-0.5 py-1.5 sm:flex-row sm:gap-3">
                <span className="min-w-0 flex-1 sm:truncate">{sent[n]}</span>
                <span className="shrink-0 text-slate-400">{q.category ? CATEGORY_WORDS[q.category] : 'Unlike anything tested'} · closeness {q.similarity.toFixed(2)}</span>
              </li>)}
            </ul>
          </details>
        </Panel>
        <Panel id="savings-assumptions" title="What this assumes" note="Read these before quoting the number.">
          <ul className="list-disc space-y-1.5 pl-5 text-sm text-slate-300">
            {result.assumptions.map((line) => <li key={line}>{line}</li>)}
          </ul>
        </Panel>
      </div>
    </>
  )
}
