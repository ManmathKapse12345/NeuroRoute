import { useMemo } from 'react'
import type { NodeRecord, RoundRecord, Trace } from './api.ts'
import { MOVE_WORDS, modelName, TIER_WORDS, traceEnd, phaseAt } from './traceGraph.ts'
import { Basis } from './Explain.tsx'

/**
 * The execution inspector for the right panel. Shows details of the selected step:
 * status, tier, provider, timestamps, duration, tokens, cost, confidence, verification, escalation.
 * Includes a small timeline showing where this step sits in the overall execution.
 */
export function ExecutionInspector({
  trace,
  selectedId,
  clock,
}: {
  trace: Trace
  selectedId: string | null
  clock: number
}) {
  const selected = useMemo(() => {
    if (!selectedId) return null
    for (const round of trace.rounds) {
      const node = round.nodes.find((n) => n.id === selectedId)
      if (node) return { node, round }
    }
    return null
  }, [trace, selectedId])

  const endMs = useMemo(() => traceEnd(trace), [trace])

  if (!selected) {
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <div className="px-4 py-4 text-center text-slate-400">
          <p className="font-medium">Select a step</p>
          <p className="mt-1 text-sm">Click a node in the graph to see its details</p>
        </div>
      </div>
    )
  }

  const { node, round } = selected
  const failed = node.status === 'error' || node.status === 'timeout'
  const skipped = node.status === 'skipped_budget'
  const phase = phaseAt(node, clock)
  const isEscalated = round.plan.move !== undefined && round.decision === 'escalate'

  // Compute duration in ms
  const durationMs = node.t_end_ms - node.t_start_ms

  return (
    <div className="flex min-h-0 flex-1 flex-col">

      <div className="flex-1 space-y-4 overflow-y-auto">
        {/* Status badge */}
        <div className="flex items-center gap-2">
          <StatusBadge
            phase={phase}
            failed={failed}
            skipped={skipped}
            escalated={isEscalated && phase === 'done'}
          />
        </div>

        {/* Basic info */}
        <InspectorSection title="Step">
          <dl className="grid gap-x-3 gap-y-1.5 sm:grid-cols-[max-content_minmax(0,1fr)]">
            <dt className="text-slate-400">Title</dt>
            <dd className="font-medium">{describeStep(node, round).title}</dd>
            <dt className="text-slate-400">Detail</dt>
            <dd className="text-slate-300">{describeStep(node, round).detail}</dd>
            <dt className="text-slate-400">Type</dt>
            <dd className="font-mono text-xs text-accent">{node.type}</dd>
            <dt className="text-slate-400">Node ID</dt>
            <dd className="font-mono text-xs break-all">{node.id}</dd>
          </dl>
        </InspectorSection>

        {/* Timing */}
        <InspectorSection title="Timing (measured)">
          <dl className="grid gap-x-3 gap-y-1.5 sm:grid-cols-[max-content_minmax(0,1fr)]">
            <dt className="text-slate-400">Start</dt>
            <dd className="font-mono tabular-nums">{(node.t_start_ms / 1000).toFixed(2)} s</dd>
            <dt className="text-slate-400">End</dt>
            <dd className="font-mono tabular-nums">{(node.t_end_ms / 1000).toFixed(2)} s</dd>
            <dt className="text-slate-400">Duration</dt>
            <dd className="font-mono tabular-nums font-medium">
              {Number.isFinite(durationMs) ? `${(durationMs / 1000).toFixed(2)} s` : 'running'}
            </dd>
            <dt className="text-slate-400">Progress</dt>
            <dd className="min-w-0">
              <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
                <div
                  className="h-full rounded-full transition-all duration-300"
                  style={{
                    width: `${Math.min(100, (clock / endMs) * 100)}%`,
                    background: phase === 'running' ? 'var(--accent)' : 'var(--tier-s)',
                  }}
                />
              </div>
              <p className="mt-1 text-xs text-slate-500">
                {phase === 'waiting' ? 'Not started' : phase === 'running' ? 'Running' : 'Completed'}
              </p>
            </dd>
          </dl>
        </InspectorSection>

        {/* Model info (for generate/sample steps) */}
        {node.model && (
          <InspectorSection title="Model">
            <dl className="grid gap-x-3 gap-y-1.5 sm:grid-cols-[max-content_minmax(0,1fr)]">
              <dt className="text-slate-400">Provider / Model</dt>
              <dd className="font-mono text-sm break-all">
                {node.fallback_from ? (
                  <>
                    {modelName(node.model)} (fallback from {modelName(node.fallback_from)})
                  </>
                ) : (
                  modelName(node.model)
                )}
              </dd>
              {node.tier && (
                <>
                  <dt className="text-slate-400">Tier</dt>
                  <dd className="flex items-center gap-2">
                    <span
                      className="rounded px-2 py-0.5 text-xs font-medium"
                      style={{
                        backgroundColor: `color-mix(in srgb, var(--tier-${node.tier.toLowerCase()}) 20%, transparent)`,
                        borderColor: `var(--tier-${node.tier.toLowerCase()})`,
                        color: `var(--tier-${node.tier.toLowerCase()})`,
                      }}
                    >
                      {TIER_WORDS[node.tier]}
                    </span>
                  </dd>
                </>
              )}
              {node.model_calls && node.model_calls > 0 && (
                <>
                  <dt className="text-slate-400">Model calls</dt>
                  <dd className="tabular-nums">{node.model_calls}{node.cached ? ' (cached)' : ''}</dd>
                  <dt className="text-slate-400">Tokens</dt>
                  <dd className="tabular-nums">
                    {node.tokens_in.toLocaleString()} in / {node.tokens_out.toLocaleString()} out
                  </dd>
                  <dt className="text-slate-400">Cost</dt>
                  <dd className="flex items-center gap-2">
                    <span className="tabular-nums">${node.cost_usd.toFixed(6)}</span>
                    <Basis kind="estimated" />
                  </dd>
                </>
              )}
            </dl>
          </InspectorSection>
        )}

        {/* Confidence / Verification */}
        {round.p_correct !== null && round.p_correct !== undefined && (
          <InspectorSection title="Confidence & Verification">
            <dl className="grid gap-x-3 gap-y-1.5 sm:grid-cols-[max-content_minmax(0,1fr)]">
              <dt className="text-slate-400">Score (p̂)</dt>
              <dd className="font-mono tabular-nums font-medium">
                {Math.round(round.p_correct * 100)}%
              </dd>
              {round.threshold !== null && round.threshold !== undefined && (
                <>
                  <dt className="text-slate-400">Threshold (τ)</dt>
                  <dd className="font-mono tabular-nums">{Math.round(round.threshold * 100)}%</dd>
                  <dt className="text-slate-400">Decision</dt>
                  <dd className="flex items-center gap-2">
                    <DecisionBadge decision={round.decision} />
                  </dd>
                </>
              )}
            </dl>

            {round.nodes.some((n) => n.type === 'verify') && (
              <div className="mt-3 space-y-2">
                <p className="text-xs font-medium text-slate-400 uppercase">Second-model check</p>
                {round.nodes
                  .filter((n) => n.type === 'verify')
                  .map((v) => (
                    <div
                      key={v.id}
                      className="rounded-lg border border-slate-800 bg-slate-900/50 p-3 text-sm"
                    >
                      <div className="flex items-center gap-2">
                        <span
                          className={`rounded px-2 py-0.5 text-xs font-medium ${
                            v.verdict?.verdict === 'correct'
                              ? 'bg-emerald-500/20 text-emerald-400 border-emerald-500/30'
                              : v.verdict?.verdict === 'incorrect'
                              ? 'bg-rose-500/20 text-rose-400 border-rose-500/30'
                              : 'bg-slate-500/20 text-slate-400'
                          }`}
                        >
                          {v.verdict?.verdict ?? v.status}
                        </span>
                        {v.verdict?.issue && (
                          <span className="text-slate-500 text-xs">({v.verdict.issue})</span>
                        )}
                      </div>
                      <p className="mt-1 text-slate-400 text-xs font-mono">
                        {modelName(v.model)}
                      </p>
                    </div>
                  ))}
              </div>
            )}
          </InspectorSection>
        )}

        {/* Escalation move */}
        {round.plan.move && (
          <InspectorSection title="Escalation">
            <dl className="grid gap-x-3 gap-y-1.5 sm:grid-cols-[max-content_minmax(0,1fr)]">
              <dt className="text-slate-400">Move</dt>
              <dd className="text-violet-accent font-medium">
                {MOVE_WORDS[round.plan.move]}
              </dd>
              <dt className="text-slate-400">Next tier</dt>
              <dd className="font-medium">{TIER_WORDS[round.plan.tier]}</dd>
              {round.plan.effort === 'high' && (
                <>
                  <dt className="text-slate-400">Effort</dt>
                  <dd className="text-amber-400">High (thinking harder)</dd>
                </>
              )}
            </dl>
          </InspectorSection>
        )}

        {/* Web results for web_search steps (added 8 Dec): the links the answer may cite as [w1]. */}
        {node.sources && node.sources.length > 0 && (
          <InspectorSection title="Web results">
            <ul className="space-y-2">
              {node.sources.map((source) => (
                <li key={source.id} className="rounded-lg border border-slate-800 bg-slate-900/50 p-3">
                  <div className="flex items-start gap-2">
                    <code className="text-xs text-slate-500 shrink-0">[{source.id}]</code>
                    <a href={source.url} target="_blank" rel="noopener noreferrer nofollow" className="min-w-0 break-words font-medium text-slate-200 hover:text-accent">
                      {source.title}
                      <span className="mt-0.5 block truncate text-xs font-normal text-slate-500">{source.url}</span>
                    </a>
                  </div>
                </li>
              ))}
            </ul>
          </InspectorSection>
        )}

        {/* Chunks / citations for retrieve steps */}
        {node.chunks && node.chunks.length > 0 && (
          <InspectorSection title="Handbook passages">
            <ul className="space-y-2">
              {node.chunks.map((chunk) => (
                <li key={chunk.id} className="rounded-lg border border-slate-800 bg-slate-900/50 p-3">
                  <div className="flex items-start gap-2">
                    <code className="text-xs text-slate-500 shrink-0">[{chunk.id}]</code>
                    <div className="min-w-0">
                      <p className="font-medium text-slate-200">{chunk.heading}</p>
                      <p className="mt-1 text-xs text-slate-500">
                        Similarity: <span className="tabular-nums">{chunk.score.toFixed(2)}</span>
                        <Basis kind="measured" />
                      </p>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          </InspectorSection>
        )}

        {/* Tool output for calculator */}
        {node.type === 'tool_call' && node.output && (
          <InspectorSection title="Calculator result">
            <pre className="rounded-lg bg-slate-900 p-3 text-sm text-slate-300 overflow-auto font-mono">
              {node.output}
            </pre>
          </InspectorSection>
        )}

        {/* Error details */}
        {node.error && (
          <InspectorSection title="Error">
            <p className="text-rose-300 text-sm">{node.error}</p>
          </InspectorSection>
        )}

        {/* Summary / tooltip content */}
        <InspectorSection title="Full details">
          <pre className="rounded-lg bg-slate-900 p-3 text-xs text-slate-300 overflow-auto font-mono max-h-48">
            {[
              `${node.id} · ${node.type} · ${node.status}`,
              node.model
                ? node.fallback_from
                  ? `${node.model} (fallback from ${node.fallback_from})`
                  : node.model
                : null,
              node.model_calls
                ? `${node.tokens_in.toLocaleString()} tokens in, ${node.tokens_out.toLocaleString()} out · ${node.model_calls} call(s)${node.cached ? ' (cached)' : ''}`
                : null,
              node.model_calls ? `$${node.cost_usd.toFixed(5)} (estimated at list price)` : null,
              Number.isFinite(durationMs) ? `${(durationMs / 1000).toFixed(2)} s (measured)` : 'still running',
              node.summary ?? null,
              node.error ? `error: ${node.error}` : null,
            ]
              .filter(Boolean)
              .join('\n')}
          </pre>
        </InspectorSection>
      </div>
    </div>
  )
}

function StatusBadge({
  phase,
  failed,
  skipped,
  escalated,
}: {
  phase: 'waiting' | 'running' | 'done'
  failed: boolean
  skipped: boolean
  escalated: boolean
}) {
  if (phase === 'waiting') {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-600 px-2.5 py-0.5 text-sm font-medium text-slate-400">
        <span className="h-2 w-2 rounded-full bg-slate-500" />
        Pending
      </span>
    )
  }
  if (phase === 'running') {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-accent/50 bg-accent/10 px-2.5 py-0.5 text-sm font-medium text-accent">
        <span className="h-2 w-2 rounded-full bg-accent animate-pulse" />
        Running
      </span>
    )
  }
  if (failed) {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-500/50 bg-rose-500/10 px-2.5 py-0.5 text-sm font-medium text-rose-400">
        <span className="h-2 w-2 rounded-full bg-rose-500" />
        Failed
      </span>
    )
  }
  if (skipped) {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/50 bg-amber-500/10 px-2.5 py-0.5 text-sm font-medium text-amber-400">
        <span className="h-2 w-2 rounded-full bg-amber-500" />
        Skipped
      </span>
    )
  }
  if (escalated) {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-violet-accent/50 bg-violet-accent/10 px-2.5 py-0.5 text-sm font-medium text-violet-accent">
        <span className="h-2 w-2 rounded-full bg-violet-accent" />
        Escalated
      </span>
    )
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/50 bg-emerald-500/10 px-2.5 py-0.5 text-sm font-medium text-emerald-400">
      <span className="h-2 w-2 rounded-full bg-emerald-500" />
      Completed
    </span>
  )
}

function DecisionBadge({ decision }: { decision: RoundRecord['decision'] }) {
  switch (decision) {
    case 'accept':
      return (
        <span className="rounded-full border border-emerald-500/50 bg-emerald-500/10 px-2 py-0.5 text-xs font-medium text-emerald-400">
          Accepted
        </span>
      )
    case 'escalate':
      return (
        <span className="rounded-full border border-violet-accent/50 bg-violet-accent/10 px-2 py-0.5 text-xs font-medium text-violet-accent">
          Escalate
        </span>
      )
    case 'stop':
      return (
        <span className="rounded-full border border-amber-500/50 bg-amber-500/10 px-2 py-0.5 text-xs font-medium text-amber-400">
          Stopped (unsure)
        </span>
      )
    default:
      return (
        <span className="rounded-full border border-slate-500/50 bg-slate-500/10 px-2 py-0.5 text-xs font-medium text-slate-400">
          {decision}
        </span>
      )
  }
}

function InspectorSection({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-800 bg-slate-900/50 p-3">
      <h3 className="text-xs font-medium text-slate-400 uppercase tracking-wide mb-3">{title}</h3>
      {children}
    </section>
  )
}

function describeStep(record: NodeRecord, round: RoundRecord): { title: string; detail: string } {
  const model = modelName(record.model) + (record.fallback_from ? ' (fallback)' : '')
  switch (record.type) {
    case 'transcribe':
      return { title: 'Listened to the question', detail: [record.summary, model].filter(Boolean).join(' · ') }
    case 'rewrite':
      return { title: 'Read the conversation', detail: [record.summary, model].filter(Boolean).join(' · ') }
    case 'analyze':
      // While the live graph is drawn (added 8 Dec) a running step has no end and no model yet.
      return { title: 'Read the question', detail: record.t_end_ms === Number.POSITIVE_INFINITY ? 'running…' : model || 'rules only' }
    case 'retrieve':
      return { title: 'Searched the handbook', detail: record.summary }
    case 'web_search':
      return { title: 'Searched the web', detail: record.summary }
    case 'generate': {
      const tier = record.tier ?? round.plan.tier
      const effort = round.plan.effort === 'high' ? ' · thinking harder' : ''
      return { title: `${TIER_WORDS[tier]} answered`, detail: model + effort }
    }
    case 'sample':
      return { title: 'Asked again', detail: model }
    case 'tool_call':
      return { title: 'Calculator', detail: record.summary }
    case 'verify':
      return record.status === 'ok'
        ? { title: `Second model said: ${record.summary}`, detail: model }
        : { title: 'Second-model check', detail: record.summary }
    case 'finalize':
      return {
        title: round.decision === 'accept' ? 'Passed the bar: answered' : 'Below the bar',
        detail: round.threshold ? `scored ${Math.round((round.p_correct ?? 0) * 100)}%, needs ${Math.round(round.threshold * 100)}%` : '',
      }
    default:
      return { title: record.type, detail: record.summary }
  }
}