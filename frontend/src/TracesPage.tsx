import { useEffect, useState } from 'react'
import { readHistory, type Entry } from './history.ts'
import { PageHeading, Panel } from './ui.tsx'
import { seconds } from './results.ts'
import { Basis } from './Explain.tsx'

/** Recent receipts saved in this browser; the API's public run list (Activity) carries no question text. */
export default function TracesPage() {
  const [entries, setEntries] = useState<Entry[]>([])
  useEffect(() => setEntries(readHistory()), [])
  return <div className="space-y-5">
    <PageHeading title="Traces">Open a saved answer receipt to inspect the request, replay each step, and review confidence signals.</PageHeading>
    <Panel id="recent-runs" title="Recent receipts" note="Stored locally in this browser · up to 20 receipts">
      {entries.length === 0 ? <div className="rounded-xl border border-dashed border-slate-700 px-6 py-12 text-center"><p className="font-semibold">No receipts yet</p><p className="mt-2 text-sm text-slate-400">Run a question in the Playground and it will appear here.</p><a className="btn-primary mt-4" href="/">Open Playground</a></div> : <>
        <div className="space-y-3 md:hidden">{entries.map((entry) => <a key={entry.id} href={`/trace/${encodeURIComponent(entry.id)}`} className="block rounded-xl border border-slate-800 p-4 hover:border-accent/60">
          <p className="line-clamp-2 font-medium">{entry.question}</p><p className="mt-1 break-all font-mono text-[10px] text-slate-500">{entry.id}</p>
          <div className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-xs"><span className="text-slate-500">Date</span><span className="text-right">{new Date(entry.at).toLocaleString()}</span><span className="text-slate-500">Final tier</span><span className="text-right"><Tier tier={entry.tier} /></span><span className="text-slate-500">Cost</span><span className="text-right">${entry.costUsd.toFixed(6)} <Basis kind="estimated" /></span><span className="text-slate-500">Latency</span><span className="text-right">{seconds(entry.latencyMs)} <Basis kind="measured" /></span></div>
          <p className="mt-3 border-t border-slate-800 pt-3 text-xs">{entry.unsure ? 'Returned unsure' : entry.doubleChecked ? 'Double-checked' : entry.sabotaged ? 'Break-it run' : 'Completed'} <span className="float-right text-accent">Open receipt →</span></p>
        </a>)}</div>
        <div className="hidden overflow-x-auto md:block"><table className="w-full text-left text-sm"><thead className="text-xs text-slate-500"><tr>{['Question', 'Date', 'Final tier', 'Cost (USD)', 'Latency', 'Status'].map((x) => <th key={x} className="px-3 py-2.5 font-normal">{x}</th>)}</tr></thead><tbody>{entries.map((entry) => <tr key={entry.id} className="border-t border-slate-800 hover:bg-slate-900"><td className="max-w-md px-3 py-3"><a href={`/trace/${encodeURIComponent(entry.id)}`} className="line-clamp-2 font-medium hover:text-accent">{entry.question}</a><span className="mt-1 block font-mono text-[10px] text-slate-500">{entry.id}</span></td><td className="whitespace-nowrap px-3 py-3 text-slate-400">{new Date(entry.at).toLocaleString()}</td><td className="px-3 py-3"><Tier tier={entry.tier} /></td><td className="whitespace-nowrap px-3 py-3">${entry.costUsd.toFixed(6)} <Basis kind="estimated" /></td><td className="whitespace-nowrap px-3 py-3">{seconds(entry.latencyMs)} <Basis kind="measured" /></td><td className="px-3 py-3">{entry.unsure ? 'Returned unsure' : entry.doubleChecked ? 'Double-checked' : entry.sabotaged ? 'Break-it run' : 'Completed'}</td></tr>)}</tbody></table></div>
      </>}
    </Panel>
  </div>
}

/** The final model size, with the same colour as the tier ramp in the charts. */
function Tier({ tier }: { tier: string }) {
  if (!tier) return <>—</>
  return <span className="inline-flex items-center gap-1.5"><span aria-hidden="true" className="size-2 rounded-full" style={{ background: `var(--tier-${tier.toLowerCase()})` }} />{tier}</span>
}
