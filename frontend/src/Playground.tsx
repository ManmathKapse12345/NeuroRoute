import { useState, useEffect, useCallback, useRef } from 'react'
import {
  fetchExamples,
  fetchRandomQuestion,
  gradeQuestion,
  sendChat,
  fetchTrace,
  type Trace,
  type ChatReply,
  type Example,
  type GradeResponse,
} from './api.ts'
import GraphReplay from './GraphReplay.tsx'
import { ExecutionInspector } from './ExecutionInspector.tsx'
import { Panel, PageHeading, Tag } from './ui.tsx'
import { CostSplit } from './Receipt.tsx'
import { Answer, Basis, ReceiptCard, WhyPanel } from './Explain.tsx'
import { BreakItResult } from './BreakIt.tsx'
import { inr, seconds } from './results.ts'
import { remember } from './history.ts'
import { BASELINE, NEUROROUTE } from './evidence.ts'

/**
 * The Playground: a three-panel experience (responsive).
 * Left: Chat + configuration. Center: Execution graph replay. Right: Step inspector.
 * On answer arrival: auto-fetch the trace and replay the actual execution graph.
 */
export default function Playground() {
  const [question, setQuestion] = useState('')
  const [preference, setPreference] = useState<'cost' | 'balanced' | 'quality'>('balanced')
  const [breakIt, setBreakIt] = useState(false)
  const [reply, setReply] = useState<ChatReply | null>(null)
  const [trace, setTrace] = useState<Trace | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [showInspector, setShowInspector] = useState(true)
  const [examples, setExamples] = useState<Example[]>([])
  const [judgeResult, setJudgeResult] = useState<GradeResponse | null>(null)
  const submitExampleRef = useRef<(example: Example) => void>(() => {})

  // Replay clock state
  const [clockMs, setClockMs] = useState(0)
  const [speed, setSpeed] = useState<1 | 4>(4)
  const [playing, setPlaying] = useState(false)
  const animationRef = useRef<number | null>(null)
  const lastFrameRef = useRef(0)
  const traceEndRef = useRef(0)

  // Load examples and handle URL parameter on mount
  useEffect(() => {
    const controller = new AbortController()
    fetchExamples(controller.signal).then((ex) => {
      setExamples(ex)

      // Handle URL parameter for demo scenarios
      const params = new URLSearchParams(window.location.search)
      const exampleId = params.get('example')
      if (exampleId) {
        const example = ex.find((e) => e.id === exampleId)
        if (example) {
          setQuestion(example.question)
          submitExampleRef.current(example)
        }
      }
    }).catch(() => { /* Examples are optional; users can still ask their own question. */ })
    return () => controller.abort()
  }, [])

  // Animation loop for replay
  useEffect(() => {
    if (!playing || !trace) return

    const animate = (timestamp: number) => {
      if (lastFrameRef.current === 0) {
        lastFrameRef.current = timestamp
        animationRef.current = requestAnimationFrame(animate)
        return
      }
      const delta = timestamp - lastFrameRef.current
      lastFrameRef.current = timestamp
      const advance = delta * speed
      setClockMs((prev) => {
        const next = prev + advance
        if (next >= traceEndRef.current) {
          setPlaying(false)
          return traceEndRef.current
        }
        return next
      })
      animationRef.current = requestAnimationFrame(animate)
    }

    animationRef.current = requestAnimationFrame(animate)
    return () => {
      if (animationRef.current) cancelAnimationFrame(animationRef.current)
    }
  }, [playing, speed, trace])

  // Update traceEndRef when trace changes
  useEffect(() => {
    if (trace) {
      traceEndRef.current = trace.rounds.flatMap((r) => r.nodes.map((n) => n.t_end_ms)).reduce((a, b) => Math.max(a, b), 0)
      // Reset and start replay at 4x
      setClockMs(0)
      setSpeed(4)
      setPlaying(true)
      lastFrameRef.current = 0
    }
  }, [trace])

  const handleSubmit = useCallback(async (questionToRun = question, preferenceToRun = preference) => {
    if (!questionToRun.trim() || loading) return
    setLoading(true)
    setError(null)
    setReply(null)
    setJudgeResult(null)
    setTrace(null)
    setSelectedNodeId(null)
    setClockMs(0)
    setPlaying(false)
    lastFrameRef.current = 0

    try {
      const controller = new AbortController()
      const response = await sendChat([{ role: 'user', content: questionToRun }], preferenceToRun, controller.signal, breakIt)
      setReply(response)

      // Fetch full trace for replay
      if (response.traceId) {
        const fullTrace = await fetchTrace(response.traceId, controller.signal)
        remember(fullTrace)
        setTrace(fullTrace)
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Request failed')
    } finally {
      setLoading(false)
    }
  }, [question, preference, breakIt, loading])

  const handleJudgeQuestion = useCallback(async () => {
    if (loading) return
    setLoading(true)
    setError(null)
    setReply(null)
    setTrace(null)
    setJudgeResult(null)
    setSelectedNodeId(null)
    setClockMs(0)
    setPlaying(false)
    setBreakIt(false)
    lastFrameRef.current = 0

    try {
      const controller = new AbortController()
      const question = await fetchRandomQuestion(controller.signal)
      setQuestion(question.question)
      const result = await gradeQuestion(question.id, preference, controller.signal)
      const fullTrace = await fetchTrace(result.trace_id, controller.signal)
      remember(fullTrace)
      setTrace(fullTrace)
      setJudgeResult(result)
      setReply({
        answer: fullTrace.answer,
        traceId: fullTrace.id,
        tier: fullTrace.rounds[fullTrace.answer_round]?.plan.tier ?? null,
        costUsd: fullTrace.totals.cost_usd,
        singleTurn: true,
        recorded: fullTrace.recorded,
        sabotaged: fullTrace.sabotaged,
        handoff: fullTrace.handoff,
        piiMasked: fullTrace.pii_masked,
      })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The held-out question could not be graded')
    } finally {
      setLoading(false)
    }
  }, [loading, preference])

  const handleExampleClick = (ex: Example) => {
    setQuestion(ex.question)
    void handleSubmit(ex.question)
  }

  submitExampleRef.current = (ex) => {
    setQuestion(ex.question)
    void handleSubmit(ex.question)
  }

  const handleGraphNodeClick = (nodeId: string | null) => {
    setSelectedNodeId(nodeId)
    if (nodeId) setShowInspector(true)
  }

  const handleScrubberChange = (value: number) => {
    setPlaying(false)
    setClockMs(value)
  }

  // Determine layout mode based on screen width
  const [layoutMode, setLayoutMode] = useState<'desktop' | 'tablet' | 'mobile'>('desktop')

  useEffect(() => {
    const updateLayout = () => {
      const w = window.innerWidth
      if (w < 768) setLayoutMode('mobile')
      else if (w < 1200) setLayoutMode('tablet')
      else setLayoutMode('desktop')
    }
    updateLayout()
    window.addEventListener('resize', updateLayout)
    return () => window.removeEventListener('resize', updateLayout)
  }, [])

  const traceDuration = traceEndRef.current
  const hasTrace = trace !== null
  const traceEnded = clockMs >= traceDuration && traceDuration > 0

  return (
    <div className="workspace-page min-w-0">
      <div className="mx-auto max-w-full py-2">
        <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <PageHeading
          title="Right-sized answers. A receipt every time."
          subtitle="Ask Acme Cloud a support question, then see how NeuroRoute chose a plan, checked the answer, and recorded the request."
        />
          <span className="mb-1 inline-flex items-center gap-2 rounded-full border border-slate-700/80 bg-slate-900/70 px-3 py-1.5 text-xs text-slate-300 shadow-sm">
            <span className="size-1.5 rounded-full bg-emerald-400 shadow-[0_0_10px_var(--color-emerald-400)]" aria-hidden="true" />
            Acme Cloud · support workspace
          </span>
        </div>

        {/* Keep the customer request and the engineer's trace in two clear work areas. */}
        <section id="question" aria-label="Question" className="question-composer rounded-2xl border border-slate-700/80 bg-slate-900/80 p-4 shadow-xl shadow-black/10 sm:p-5">
          <div className="mb-3 flex items-center justify-between gap-3">
            <div>
              <p className="text-sm font-semibold tracking-tight text-slate-100">Ask Acme Cloud</p>
              <p className="mt-0.5 text-xs text-slate-400">Try a support question or choose a sample below.</p>
            </div>
            <span className="hidden rounded-md border border-slate-700/80 bg-slate-950/70 px-2 py-1 font-mono text-[10px] tracking-wide text-slate-500 sm:inline">OPENAI-COMPATIBLE</span>
          </div>
          <form className="flex flex-col gap-3 sm:flex-row" onSubmit={(event) => { event.preventDefault(); void handleSubmit() }}>
            <textarea value={question} onChange={(e) => setQuestion(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void handleSubmit() } }} placeholder="Ask a question about Acme Cloud…" rows={2} disabled={loading} className="min-h-14 flex-1 resize-y rounded-xl border border-slate-700 bg-slate-950/80 px-4 py-3 text-sm text-slate-100 shadow-inner shadow-black/10 placeholder-slate-500 transition focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/15" aria-label="Your question" />
            <button type="submit" disabled={!question.trim() || loading} className="btn-primary min-w-40 self-end rounded-xl px-5 py-3 shadow-lg shadow-cyan-950/25">{loading ? 'Running…' : '▶ Run question'}</button>
          </form>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Answer preference">
              {(['cost', 'balanced', 'quality'] as const).map((p) => <button key={p} type="button" role="radio" aria-checked={preference === p} onClick={() => setPreference(p)} className={`rounded-full border px-3 py-1.5 text-xs capitalize transition ${preference === p ? 'border-accent/70 bg-accent/10 text-accent shadow-[inset_0_0_0_1px_color-mix(in_srgb,var(--color-accent)_12%,transparent)]' : 'border-slate-700/80 text-slate-400 hover:border-slate-500 hover:text-slate-200'}`}>{p}</button>)}
              <label className="flex items-center gap-2 rounded-full border border-slate-700 px-3 py-1.5 text-xs text-slate-400"><input type="checkbox" checked={breakIt} onChange={(e) => setBreakIt(e.target.checked)} className="accent-accent" /> Break-it demo</label>
            </div>
            <button type="button" onClick={() => void handleJudgeQuestion()} disabled={loading} className="text-xs text-accent underline underline-offset-4">Try a held-out benchmark question</button>
          </div>
          {examples.length > 0 && <div className="mt-3 flex gap-2 overflow-x-auto pb-1">{examples.slice(0, 4).map((ex) => <button key={ex.id} type="button" onClick={() => handleExampleClick(ex)} disabled={loading} className="max-w-[18rem] shrink-0 truncate rounded-full border border-slate-700 px-3 py-1.5 text-xs text-slate-400 hover:border-accent hover:text-accent">{ex.question}</button>)}</div>}
          {error && <div role="alert" className="mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-300">{error}</div>}
        </section>
        {reply && <AnswerReceiptDisplay reply={reply} trace={trace} breakIt={breakIt} judgeResult={judgeResult} />}

        <div className="grid min-w-0 content-start gap-4 lg:grid-cols-[minmax(0,1.8fr)_minmax(18rem,0.82fr)]">
          {/* CENTER PANEL: Execution Graph Replay */}
          {(layoutMode === 'desktop' || layoutMode === 'tablet' || layoutMode === 'mobile') && (
            <section className="flex flex-col min-h-0" style={{ minWidth: 0 }}>
              <Panel
                id="graph"
                title="How this ran"
                note={hasTrace
                  ? traceEnded
                    ? 'Replay complete. Drag the scrubber or click a step to inspect.'
                    : `Replaying at ${speed}× — ${playing ? 'playing' : 'paused'}`
                  : 'Run a question to see the execution graph'}
                className="trace-panel flex-1 flex flex-col min-h-0"
              >
                <div className="relative h-80 min-h-[20rem] w-full">
                  {hasTrace && trace?.handoff ? (
                    <div className="flex h-full flex-col items-center justify-center gap-2 text-center text-amber-800 dark:text-amber-200">
                      <p className="font-medium">Stopped — contact a person</p>
                      <p className="max-w-md text-sm text-slate-400">NeuroRoute stopped before a provider call. This demo has no staffed transfer integration.</p>
                    </div>
                  ) : hasTrace ? (
                    <GraphReplay
                      trace={trace}
                      clockMs={clockMs}
                      selectedId={selectedNodeId}
                      onNodeClick={handleGraphNodeClick}
                    />
                  ) : (
                    <div className="flex h-full items-center justify-center text-slate-500">
                      <p className="text-center">No execution yet. Send a question to see the live trace.</p>
                    </div>
                  )}
                </div>

                {/* Playback controls */}
                {hasTrace && (
                  <div className="mt-4 space-y-3">
                    <div className="flex items-center gap-3">
                      <button
                        onClick={() => setPlaying(!playing)}
                        disabled={traceEnded}
                        className="btn-quiet"
                      >
                        {playing ? 'Pause' : traceEnded ? 'Replay' : 'Play'}
                      </button>
                      <button
                        onClick={() => {
                          setPlaying(false)
                          setClockMs(0)
                        }}
                        className="btn-quiet"
                      >
                        Restart
                      </button>
                      <div className="flex-1" />
                      <select
                        value={speed}
                        onChange={(e) => setSpeed(Number(e.target.value) as 1 | 4)}
                        className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-sm text-slate-100 focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent"
                      >
                        <option value={1}>1× (real time)</option>
                        <option value={4}>4× (fast)</option>
                      </select>
                    </div>

                    <div className="relative">
                      <input
                        type="range"
                        min={0}
                        max={traceDuration}
                        value={clockMs}
                        onChange={(e) => handleScrubberChange(Number(e.target.value))}
                        className="w-full h-2 appearance-none bg-slate-800 rounded-lg cursor-pointer accent-accent"
                        aria-label="Replay timeline"
                      />
                      <div className="flex justify-between mt-1 text-[10px] text-slate-500">
                        <span>0 s</span>
                        <span>{seconds(traceDuration)}</span>
                      </div>
                    </div>

                    <p className="text-xs text-slate-500 text-center">
                      <span className="font-mono tabular-nums">{(clockMs / 1000).toFixed(2)} s</span> /
                      <span className="font-mono tabular-nums">{seconds(traceDuration)}</span>
                      {' '}(measured timings, replayed)
                    </p>
                  </div>
                )}
              </Panel>

            </section>
          )}

          {/* The trace inspector belongs with the engineer's execution view. */}
          {(layoutMode === 'desktop' || layoutMode === 'tablet' || showInspector) && (
            <aside className="flex flex-col min-h-0" style={{ minWidth: 0 }}>
              <Panel
                id="inspector"
                title="Step inspector"
                note={selectedNodeId ? 'Details for the selected step' : 'Click a step in the graph'}
                className="flex-1 flex flex-col min-h-0"
              >
                <div className="flex-1 min-h-0">
                  {trace ? (
                    <ExecutionInspector
                      trace={trace}
                      selectedId={selectedNodeId}
                      clock={clockMs}
                    />
                  ) : (
                    <div className="flex h-full items-center justify-center text-slate-500">
                      <p className="text-center">Run a question to see step details</p>
                    </div>
                  )}
                </div>
              </Panel>
            </aside>
          )}
        </div>

        {/* Break-It Result Banner (if break-it mode and we have a reply and a trace) */}
        {breakIt && reply && trace && !reply.handoff && (
          <BreakItResult trace={trace} />
        )}
        <PlaygroundProof />
      </div>
    </div>
  )
}

/**
 * Answer and receipt display shown below the graph.
 * Shows confidence/safety status, model used, latency, tokens, cost, escalation count, receipt link.
 */
function AnswerReceiptDisplay({
  reply,
  trace,
  breakIt,
  judgeResult,
}: {
  reply: ChatReply
  trace: Trace | null
  breakIt: boolean
  judgeResult: GradeResponse | null
}) {
  const totals = trace?.totals
  return (
    <div className="mt-4 grid min-w-0 gap-4 lg:grid-cols-[minmax(0,1.65fr)_minmax(18rem,0.85fr)]">
      <Panel id="answer" title="Answer" subtitle={reply.handoff ? 'Stopped before a provider call.' : 'The final answer from this request.'}>
      <div className="space-y-4">
        {judgeResult && (
          <div
            role="status"
            className={`rounded-lg border p-4 ${judgeResult.correct ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-800 dark:text-emerald-100' : 'border-rose-500/30 bg-rose-500/10 text-rose-800 dark:text-rose-100'}`}
          >
            <p className="font-semibold">
              {judgeResult.correct ? 'Correct by the benchmark rubric' : 'Not correct by the benchmark rubric'}
            </p>
            <p className="mt-1 text-sm opacity-80">
              One held-out question, graded from the actual execution trace. Question id: <code>{judgeResult.id}</code>.
            </p>
          </div>
        )}
        {reply.handoff && (
          <div role="status" className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-4 text-sm text-amber-800 dark:text-amber-100">
            <p className="font-semibold">Stopped — contact a person</p>
            <p className="mt-1 text-amber-900/80 dark:text-amber-100/80">{trace?.handoff_reason ?? 'This request is outside the support assistant’s scope.'} No model was called, and no staffed human-transfer system is connected.</p>
            {reply.piiMasked > 0 && <p className="mt-1 text-amber-900/80 dark:text-amber-100/80">Masked {reply.piiMasked} email address or phone-like value before routing <Basis kind="measured" />.</p>}
          </div>
        )}
        {/* Answer text */}
        <div className="max-w-none text-slate-100"><Answer text={reply.answer} /></div>

        {/* Receipt summary bar */}
        <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-4 space-y-3">
          <div className="flex flex-wrap items-center gap-3 text-sm">
            {/* Confidence / Safety badge */}
            {!reply.handoff && <ConfidenceSafetyBadge breakIt={breakIt} trace={trace} />}

            {/* Latency */}
            {totals && (
              <span className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-slate-800">
                <span className="text-slate-400">Latency:</span>
                <span className="font-mono tabular-nums text-sm">{seconds(totals.latency_ms)}</span>
                <Basis kind="measured" />
              </span>
            )}

            {/* Tokens */}
            {totals && (
              <span className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-slate-800">
                <span className="text-slate-400">Tokens:</span>
                <span className="font-mono tabular-nums text-sm">
                  {totals.tokens_in.toLocaleString()} in / {totals.tokens_out.toLocaleString()} out
                </span>
                <Basis kind="measured" />
              </span>
            )}

            {/* Cost */}
            {totals && (
              <span className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-slate-800">
                <span className="text-slate-400">Cost:</span>
                <span className="font-mono tabular-nums text-sm">${totals.cost_usd.toFixed(6)}</span>
                <Basis kind="estimated" />
                <span className="text-slate-500">({inr(totals.cost_usd * 92.5)} <Basis kind="assumed" />)</span>
              </span>
            )}

            {/* Receipt link */}
            {trace && (
              <a
                href={`/trace/${trace.id}`}
                className="flex items-center gap-1.5 px-2.5 py-1 rounded border border-slate-600 text-sm text-slate-300 hover:border-accent hover:text-accent transition-colors"
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="shrink-0">
                  <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                  <polyline points="14 2 14 8 20 8" />
                  <line x1="16" y1="13" x2="8" y2="13" />
                  <line x1="16" y1="17" x2="8" y2="17" />
                  <polyline points="10 9 9 9 8 9" />
                </svg>
                Full receipt
              </a>
            )}
          </div>

          {/* Trace ID */}
          <p className="text-[10px] text-slate-500 font-mono break-all">
            Trace ID: {trace?.id ?? reply.traceId}
          </p>
        </div>
      </div>
      </Panel>
      <Panel id="answer-receipt" title="Receipt" subtitle="The plan and its cost, taken from the saved trace.">
        {trace?.receipt ? <div className="space-y-3"><ReceiptCard trace={trace} /><CostSplit trace={trace} /><WhyPanel trace={trace} /></div> : trace?.handoff ? <p className="text-sm text-slate-300">No provider was called, so this request has no model cost.</p> : trace ? <p className="text-sm text-slate-300">This fixed run has no adaptive routing receipt.</p> : <p className="text-sm text-slate-400">Loading the request receipt…</p>}
        {trace && <p className="mt-3 break-all font-mono text-[10px] text-slate-500">Trace ID: {trace.id}</p>}
      </Panel>
    </div>
  )
}

function PlaygroundProof() {
  const rows = [
    { name: 'NeuroRoute · balanced', config: NEUROROUTE, color: 'var(--color-accent)' },
    { name: 'Fixed large model + handbook', config: BASELINE, color: 'var(--color-violet-accent)' },
  ] as const
  const maxCost = Math.max(...rows.map(({ config }) => config.inr_per_1k.value ?? 0))
  return <Panel id="playground-proof" title="Proof from the benchmark" note="The same frozen test questions · see the full results on Benchmark.">
    <div className="space-y-4">{rows.map(({ name, config, color }) => {
      const accuracy = config.accuracy.value
      const cost = config.inr_per_1k.value
      return <div key={name} className="grid gap-2 sm:grid-cols-[13rem_minmax(0,1fr)_12rem] sm:items-center">
        <span className="text-sm font-medium">{name}</span>
        <div className="space-y-1.5">
          <div className="flex items-center gap-2 text-xs"><span className="w-16 text-slate-400">Accuracy</span><span className="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-800"><span className="block h-full rounded-full" style={{ width: `${(accuracy ?? 0) * 100}%`, backgroundColor: color }} /></span><strong className="w-14 text-right tabular-nums">{accuracy === null ? 'n/a' : `${(accuracy * 100).toFixed(1)}%`}</strong><Tag>{config.accuracy.label}</Tag></div>
          <div className="flex items-center gap-2 text-xs"><span className="w-16 text-slate-400">₹ / 1,000</span><span className="h-2.5 flex-1 overflow-hidden rounded-full bg-slate-800"><span className="block h-full rounded-full" style={{ width: `${cost === null || maxCost === 0 ? 0 : Math.min(cost / maxCost * 100, 100)}%`, backgroundColor: color }} /></span><strong className="w-14 text-right tabular-nums">{cost === null ? 'n/a' : inr(cost)}</strong><Tag>{config.inr_per_1k.label}</Tag></div>
        </div>
        <span className="text-xs text-slate-500">{config.n} questions <Basis kind="measured" /></span>
      </div>
    })}
      <div className="flex justify-end border-t border-slate-800 pt-3"><a href="/benchmark" className="btn-quiet text-accent">Explore benchmark <span aria-hidden="true">→</span></a></div>
    </div>
  </Panel>
}

function ConfidenceSafetyBadge({
  breakIt,
  trace,
}: {
  breakIt: boolean
  trace: Trace | null
}) {
  const finalRound = trace?.rounds[trace.rounds.length - 1]
  const pCorrect = finalRound?.p_correct
  const threshold = finalRound?.threshold
  const decision = finalRound?.decision

  if (breakIt) {
    // In break-it mode, show whether the corruption was caught
    const returnedRound = trace?.rounds[trace.answer_round]
    const returnedBrokenAnswer = returnedRound?.nodes.some((node) => node.sabotaged) ?? null
    const caught = returnedBrokenAnswer === null ? null : !returnedBrokenAnswer
    return (
      <span className={`
        flex items-center gap-1.5 px-2.5 py-1 rounded border text-sm font-medium
        ${caught === null ? 'border-slate-600 bg-slate-800 text-slate-300' : caught ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-400' : 'border-rose-500/30 bg-rose-500/10 text-rose-400'}
      `}>
      {caught ? (
        <>
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="shrink-0">
            <circle cx="12" cy="12" r="10" />
            <line x1="15" y1="9" x2="9" y2="15" />
            <line x1="9" y1="9" x2="15" y2="15" />
          </svg>
          Broken answer not returned
        </>
      ) : (
        <>
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="shrink-0">
            <circle cx="12" cy="12" r="10" />
            <path d="M12 8v4M12 16h.01" />
          </svg>
          {caught === null ? 'Waiting for the break-it result' : 'Broken answer returned'}
        </>
      )}
    </span>
    )
  }

  // Normal mode: show confidence status
  if (pCorrect !== null && pCorrect !== undefined && threshold !== null && threshold !== undefined) {
    const passed = pCorrect >= threshold
    return (
      <span className={`
        flex items-center gap-1.5 px-2.5 py-1 rounded border text-sm font-medium
        ${passed ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-400' : 'border-amber-500/30 bg-amber-500/10 text-amber-400'}
      `}>
        {passed ? (
          <>
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="shrink-0">
              <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
              <polyline points="22 4 12 14.01 9 11.01" />
            </svg>
            Confident: {Math.round(pCorrect * 100)}% ≥ {Math.round(threshold * 100)}%
          </>
        ) : (
          <>
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="shrink-0">
              <circle cx="12" cy="12" r="10" />
              <line x1="12" y1="8" x2="12" y2="12" />
              <line x1="12" y1="16" x2="12.01" y2="16" />
            </svg>
            Low confidence: {Math.round(pCorrect * 100)}% &lt; {Math.round(threshold * 100)}% &rarr; {decision}
          </>
        )}
      </span>
    )
  }

  // Fixed run (no confidence scoring)
  return (
    <span className="flex items-center gap-1.5 px-2.5 py-1 rounded border border-slate-600 bg-slate-800 text-sm font-medium text-slate-300">
      <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="shrink-0">
        <circle cx="12" cy="12" r="10" />
        <path d="M12 16v-4M12 8h.01" />
      </svg>
      Fixed run — no confidence scoring
    </span>
  )
}
