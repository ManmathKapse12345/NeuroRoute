import { useEffect, useState } from 'react'
import { readHistory, type Entry } from './history.ts'
import { PageHeading, Panel } from './ui.tsx'
import { inr, seconds } from './results.ts'
import { Basis } from './Explain.tsx'

/** Recent receipts saved in this browser; the API intentionally has no public trace listing. */
export default function TracesPage() {
  const [entries, setEntries] = useState<Entry[]>([])
  useEffect(() => setEntries(readHistory()), [])
  return <div className="space-y-5">
    <PageHeading title="Trace receipts">Review answers run in this browser. Each receipt can be reopened for its full trace.</PageHeading>
    <Panel id="recent-runs" title="Recent runs" note="Stored locally in this browser · up to 20 receipts">
      {entries.length === 0 ? <div className="rounded-xl border border-dashed border-slate-700 px-6 py-12 text-center"><p className="font-semibold">No receipts yet</p><p className="mt-2 text-sm text-slate-400">Run a question in the Playground and it will appear here.</p><a className="btn-primary mt-4" href="/">Open Playground</a></div> : <div className="overflow-x-auto"><table className="w-full min-w-[700px] text-left text-sm"><thead className="text-xs uppercase text-slate-500"><tr>{['Question', 'Date', 'Final tier', 'Cost', 'Latency', 'Status'].map((x) => <th key={x} className="px-3 py-3">{x}</th>)}</tr></thead><tbody>{entries.map((entry) => <tr key={entry.id} className="border-t border-slate-800 hover:bg-slate-800/40"><td className="max-w-md px-3 py-3"><a href={`/trace/${encodeURIComponent(entry.id)}`} className="line-clamp-2 font-medium hover:text-accent">{entry.question}</a><span className="mt-1 block font-mono text-[10px] text-slate-500">{entry.id}</span></td><td className="whitespace-nowrap px-3 py-3 text-slate-400">{new Date(entry.at).toLocaleString()}</td><td className="px-3 py-3">{entry.tier || '—'}</td><td className="whitespace-nowrap px-3 py-3">{inr(entry.costUsd * 92.5)} <Basis kind="estimated" /></td><td className="whitespace-nowrap px-3 py-3">{seconds(entry.latencyMs)} <Basis kind="measured" /></td><td className="px-3 py-3">{entry.unsure ? 'Double-checked' : entry.sabotaged ? 'Break-it run' : 'Completed'}</td></tr>)}</tbody></table></div>}
    </Panel>
  </div>
}
