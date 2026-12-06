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
import { Panel, PageHeading } from './ui.tsx'
import { Basis } from './Explain.tsx'
import { BreakItResult } from './BreakIt.tsx'
import { inr, seconds } from './results.ts'

/**
 * The Playground: a three-panel experience (responsive).
 * Left: Chat + configuration. Center: Execution graph replay. Right: Step inspector.
 * On answer arrival: auto-fetch trace, auto-start replay at 4×, show answer + receipt below graph.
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
  const [showGraph, setShowGraph] = useState(true)
  const [examples, setExamples] = useState<Example[]>([])
  const [judgeResult, setJudgeResult] = useState<GradeResponse | null>(null)
  const [activeExampleId, setActiveExampleId] = useState<string | null>(null)
  const [examplesError, setExamplesError] = useState(false)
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
      setExamplesError(false)

      // Handle URL parameter for demo scenarios
      const params = new URLSearchParams(window.location.search)
      const exampleId = params.get('example')
      if (exampleId) {
        const example = ex.find((e) => e.id === exampleId)
        if (example) {
          setQuestion(example.question)
          setActiveExampleId(exampleId)
          submitExampleRef.current(example)
        }
      }
    }).catch(() => { if (!controller.signal.aborted) setExamplesError(true) })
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
    setActiveExampleId(null)
    lastFrameRef.current = 0

    try {
      const controller = new AbortController()
      const question = await fetchRandomQuestion(controller.signal)
      setQuestion(question.question)
      const result = await gradeQuestion(question.id, preference, controller.signal)
      const fullTrace = await fetchTrace(result.trace_id, controller.signal)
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
    setActiveExampleId(ex.id)
    void handleSubmit(ex.question)
  }

  submitExampleRef.current = (ex) => {
    setQuestion(ex.question)
    setActiveExampleId(ex.id)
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
    <div className="min-w-0 bg-slate-950 text-slate-100">
      <main className="max-w-full mx-auto px-4 sm:px-6 lg:px-8 py-6">
        {/* Page heading */}
        <PageHeading
          title="Right-sized answers, with a receipt"
          subtitle="Ask a support question. See the answer, the plan that produced it, and what happened at every step."
        />

        {/* Keep the customer request and the engineer's trace in two clear work areas. */}
        <div className={`
          grid min-w-0 gap-4
          ${layoutMode === 'desktop' ? 'grid-cols-[minmax(17rem,0.8fr)_minmax(0,1.7fr)]' : ''}
          ${layoutMode === 'tablet' ? 'grid-cols-[1fr_1fr]' : ''}
          ${layoutMode === 'mobile' ? 'grid-cols-1' : ''}
        `}>
          {/* LEFT PANEL: Chat + Config */}
          <aside className={`
            flex min-w-0 flex-col gap-4 min-h-0
            ${layoutMode === 'tablet' ? 'lg:col-span-1' : ''}
          `}>
            {/* Configuration Card */}
            <Panel id="config" title="Configuration" className="flex-shrink-0">
              <div className="space-y-4">
                <div>
                  <label className="block text-xs font-medium text-slate-400 mb-2">Preference</label>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-3" role="radiogroup" aria-label="Preference">
                    {(['cost', 'balanced', 'quality'] as const).map((p) => (
                      <button
                        key={p}
                        role="radio"
                        aria-checked={preference === p}
                        onClick={() => setPreference(p)}
                        className={`
                          flex min-w-0 flex-col items-start rounded-lg border px-3 py-2 text-left text-sm font-medium transition-all
                          ${preference === p
                            ? 'border-accent bg-accent/10 text-accent'
                            : 'border-slate-700 text-slate-300 hover:border-slate-500 hover:bg-slate-800'}
                        `}
                      >
                        {p === 'cost' ? 'Cost' : p.charAt(0).toUpperCase() + p.slice(1)}
                        <span className="mt-1 block min-w-0 whitespace-normal break-words text-left text-xs leading-4 opacity-70">
                          {p === 'cost' && 'cheapest likely answer'}
                          {p === 'balanced' && 'good answer, controlled cost'}
                          {p === 'quality' && 'best effort within caps'}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={breakIt}
                      onChange={(e) => setBreakIt(e.target.checked)}
                      className="w-4 h-4 rounded border-slate-600 text-accent focus:ring-accent bg-slate-800"
                    />
                    <span className="text-sm text-slate-300">Break-it mode (corrupts small-model answers)</span>
                  </label>
                  {breakIt && (
                    <p className="mt-2 text-xs text-rose-400">
                      The demo corrupts a small-model answer before checks run. In the balanced benchmark, 0 of 90 corruptions were caught; this control lets you inspect that failure.
                    </p>
                  )}
                </div>

                <div className="pt-2 border-t border-slate-800">
                  <p className="text-xs text-slate-500">
                    Cost cap: <strong className="text-slate-300">$0.02</strong> <Basis kind="assumed" />
                    <span className="mx-1">·</span>
                    Time cap: <strong className="text-slate-300">30 s</strong> <Basis kind="assumed" />
                    <span className="mx-1">·</span>
                    Model calls: <strong className="text-slate-300">6</strong> <Basis kind="assumed" />
                    <span className="mx-1">·</span>
                    Escalations: <strong className="text-slate-300">4</strong> <Basis kind="assumed" />
                  </p>
                </div>
              </div>
            </Panel>

            {/* Chat Input */}
            <Panel id="chat" title="Ask a question" className="flex-shrink-0">
              <div className="space-y-3">
                <textarea
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault()
                      handleSubmit()
                    }
                  }}
                  placeholder="Type your question… (Enter to send, Shift+Enter for newline)"
                  rows={4}
                  disabled={loading}
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent resize-none disabled:opacity-50"
                  aria-label="Your question"
                />

                <div className="flex items-center justify-between">
                  <button
                    onClick={() => void handleSubmit()}
                    disabled={!question.trim() || loading}
                    className="btn-primary"
                  >
                    {loading ? 'Running…' : 'Send'}
                  </button>

                  {activeExampleId && (
                    <button
                      onClick={() => {
                        setQuestion('')
                        setActiveExampleId(null)
                      }}
                      className="text-sm text-slate-400 hover:text-slate-200"
                    >
                      Clear example
                    </button>
                  )}
                </div>

                {error && (
                  <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-300" role="alert">
                    {error}
                  </div>
                )}
              </div>
            </Panel>

            {/* Example Questions */}
            <Panel id="examples" title="Example questions" note="Click any example to run it.">
              {examplesError && <p role="alert" className="mb-2 text-sm text-amber-300">The configured examples could not be loaded.</p>}
              <div className="mb-3 rounded-lg border border-accent/25 bg-accent/5 p-3">
                <button
                  type="button"
                  onClick={() => void handleJudgeQuestion()}
                  disabled={loading}
                  className="w-full rounded-md border border-accent/40 px-3 py-2 text-left text-sm font-medium text-accent hover:bg-accent/10 disabled:cursor-wait disabled:opacity-60"
                >
                  {loading ? 'Running the question…' : 'Try a question we didn’t choose'}
                </button>
                <p className="mt-1 text-xs text-slate-400">
                  One held-out test question. NeuroRoute answers it, then the benchmark rubric checks the result.
                </p>
              </div>
              <div className="space-y-2 max-h-64 overflow-y-auto">
                {examples.map((ex) => (
                  <button
                    key={ex.id}
                    onClick={() => handleExampleClick(ex)}
                    className={`
                      w-full text-left p-3 rounded-lg border transition-colors
                      ${activeExampleId === ex.id
                        ? 'border-accent bg-accent/10'
                        : 'border-slate-700 hover:border-slate-500 hover:bg-slate-800'}
                    `}
                  >
                    <p className="text-sm font-medium text-slate-100 truncate">{ex.question}</p>
                    <div className="mt-1 flex items-center gap-2">
                      <span
                        className={`
                          px-2 py-0.5 rounded text-xs font-medium
                          ${preference === 'cost'
                            ? 'bg-emerald-500/20 text-emerald-400 border-emerald-500/30'
                            : preference === 'balanced'
                            ? 'bg-violet-accent/20 text-violet-accent border-violet-accent/30'
                            : 'bg-amber-500/20 text-amber-400 border-amber-500/30'}
                        `}
                      >
                        {preference}
                      </span>
                      <span className="text-[10px] text-slate-500">{ex.label}</span>
                    </div>
                  </button>
                ))}
              </div>
            </Panel>

            {/* Mobile-only inspector toggle */}
            {layoutMode !== 'desktop' && (
              <div className="flex gap-2">
                <button
                  onClick={() => setShowGraph(!showGraph)}
                  className={`btn-quiet flex-1 ${showGraph ? 'border-accent text-accent' : ''}`}
                >
                  Graph
                </button>
                <button
                  onClick={() => setShowInspector(!showInspector)}
                  className={`btn-quiet flex-1 ${showInspector ? 'border-accent text-accent' : ''}`}
                >
                  Inspector
                </button>
              </div>
            )}
          </aside>

          <div className="grid min-w-0 content-start gap-4 xl:grid-cols-[minmax(0,1.55fr)_minmax(17rem,0.8fr)]">
          {/* CENTER PANEL: Execution Graph Replay */}
          {(layoutMode === 'desktop' || layoutMode === 'tablet' || showGraph) && (
            <section className="flex flex-col min-h-0" style={{ minWidth: 0 }}>
              <Panel
                id="graph"
                title="Execution replay"
                note={hasTrace
                  ? traceEnded
                    ? 'Replay complete. Drag the scrubber or click a step to inspect.'
                    : `Replaying at ${speed}× — ${playing ? 'playing' : 'paused'}`
                  : 'Run a question to see the execution graph'}
                className="flex-1 flex flex-col min-h-0"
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

              {/* Answer + Receipt Display (below graph) */}
              {reply && (
                <AnswerReceiptDisplay
                  reply={reply}
                  trace={trace}
                  breakIt={breakIt}
                  judgeResult={judgeResult}
                />
              )}
            </section>
          )}

          {/* The trace inspector belongs with the engineer's execution view. */}
          {(layoutMode === 'desktop' || showInspector) && (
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
        </div>

        {/* Break-It Result Banner (if break-it mode and we have a reply and a trace) */}
        {breakIt && reply && trace && !reply.handoff && (
          <BreakItResult trace={trace} />
        )}
      </main>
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
  const escalationCount = trace?.rounds.length ? trace.rounds.length - 1 : 0
  const finalTier = trace?.rounds[trace.rounds.length - 1]?.plan.tier ?? reply.tier ?? 'S'

  return (
    <Panel
      id="answer"
      title="Answer"
      subtitle={reply.handoff ? 'A refusal trace: no model call or provider cost.' : 'The final answer with its receipt. Every number is from the measured trace.'}
      className="mt-4"
    >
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
        <div className="prose prose-invert max-w-none text-slate-100">
          <p className="whitespace-pre-wrap">{reply.answer}</p>
        </div>

        {/* Receipt summary bar */}
        <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-4 space-y-3">
          <div className="flex flex-wrap items-center gap-3 text-sm">
            {/* Confidence / Safety badge */}
            {!reply.handoff && <ConfidenceSafetyBadge breakIt={breakIt} trace={trace} />}

            {/* Model tier */}
            {!reply.handoff && <span className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-slate-800">
              <span className="text-slate-400">Model:</span>
              <span className="font-mono text-xs font-medium" style={{ color: `var(--tier-${finalTier.toLowerCase()})` }}>
                {finalTier}
              </span>
            </span>}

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
              </span>
            )}

            {/* Cost */}
            {totals && (
              <span className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-slate-800">
                <span className="text-slate-400">Cost:</span>
                <span className="font-mono tabular-nums text-sm">${totals.cost_usd.toFixed(6)}</span>
                <Basis kind="estimated" />
                <span className="text-slate-500">({inr(totals.cost_usd * 92.5)})</span>
              </span>
            )}

            {/* Escalations */}
            {escalationCount > 0 && (
              <span className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-violet-accent/10 border border-violet-accent/30">
                <span className="text-violet-accent">Escalations:</span>
                <span className="font-mono tabular-nums text-sm font-medium text-violet-accent">{escalationCount}</span>
              </span>
            )}

            {/* Receipt link */}
            {trace && (
              <a
                href={`/trace/${trace.id}`}
                target="_blank"
                rel="noopener noreferrer"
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
  )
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
