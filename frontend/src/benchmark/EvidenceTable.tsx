import endpoint from '../data/endpoint_check.json'
import estimate from '../data/estimate_check.json'
import followups from '../data/followup_check_heldout.json'
import image from '../data/image_check.json'
import stream from '../data/stream_check.json'
import web from '../data/web_check.json'
import { LabelTag } from './parts.tsx'

/**
 * "Claims and test evidence" (layout from the Stitch Benchmark & Proof screen, added 8 Dec).
 * Each row reads its numbers from a byte-identical copy of its bench/results/ file
 * (backend/tests/test_frontend_evidence.py checks the copies), so the UI formats numbers and never
 * computes or types new ones. Every check here ran after the 4 Dec freeze; none changes it.
 */

type Row = { claim: string; result: string; source: string; note?: string }

const third = followups.by_prompt.third

const ROWS: Row[] = [
  {
    claim: 'One-line switch (OpenAI SDK endpoint)',
    result: `${endpoint.overall.same_as_pipeline} of ${endpoint.overall.n} answered the same as the benchmark pipeline`,
    source: 'endpoint_check.json',
  },
  {
    claim: 'Live graph (streaming)',
    result: `${stream.route_stream.same} of ${stream.route_stream.n} the same; every step streamed`,
    source: 'stream_check.json',
  },
  {
    claim: 'OpenAI stream=true',
    result: `${stream.chat_stream.same} of ${stream.chat_stream.n} the same, text and token counts included`,
    source: 'stream_check.json',
  },
  {
    claim: 'Side-by-side compare',
    result: `${stream.compare.same} of ${stream.compare.n} matched the frozen large-model + handbook run`,
    source: 'stream_check.json',
  },
  {
    claim: 'Follow-up questions',
    result: `${third.follow_up.right} of ${third.follow_up.n} follow-ups read correctly; ${third.standalone.right} of ${third.standalone.n} standalone questions kept`,
    source: 'followup_check_heldout.json',
    note: 'held-out chats, word-match check',
  },
  {
    claim: 'Image questions',
    result: `${image.correct} of ${image.n} right (Wilson 95% ${Math.round(image.wilson_95[0] * 100)}% to ${Math.round(image.wilson_95[1] * 100)}%)`,
    source: 'image_check.json',
    note: 'made-up invoices, clean renders, not photos',
  },
  {
    claim: 'Web search: when it fires',
    result: `searched ${web.searched_when_it_should.k} of ${web.searched_when_it_should.n} times it should; held back ${web.held_back_when_it_should.k} of ${web.held_back_when_it_should.n}`,
    source: 'web_check.json',
    note: 'not accuracy: web answers are not graded',
  },
  {
    claim: 'Savings estimate: sorting questions',
    result: `put ${estimate.agreed} of ${estimate.questions} test questions in their real category`,
    source: 'estimate_check.json',
    note: 'the monthly saving itself is projected',
  },
]

export default function EvidenceTable() {
  return (
    <section aria-labelledby="evidence-table-heading" className="panel">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="evidence-table-heading" className="card-title">Claims and test evidence</h2>
        <span className="text-xs text-slate-400">Checked 7–8 Dec, after the freeze; each from its own script and log</span>
      </div>
      <div className="mt-4 overflow-x-auto">
        <table className="w-full min-w-[640px] border-collapse text-left text-sm">
          <thead>
            <tr className="border-b border-slate-800 text-xs text-slate-400">
              <th scope="col" className="py-2 pr-3 font-medium">Feature</th>
              <th scope="col" className="py-2 pr-3 font-medium">Result</th>
              <th scope="col" className="py-2 font-medium">Source</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800 tabular-nums">
            {ROWS.map((row) => (
              <tr key={row.claim}>
                <th scope="row" className="py-2.5 pr-3 align-top font-medium text-slate-100">{row.claim}</th>
                <td className="py-2.5 pr-3 align-top text-slate-300">
                  {row.result}<LabelTag label="measured" />
                  {row.note && <div className="text-xs text-slate-400">{row.note}</div>}
                </td>
                <td className="py-2.5 align-top font-mono text-xs text-slate-400">bench/results/{row.source}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
