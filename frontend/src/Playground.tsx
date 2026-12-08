import { useState, useEffect, useCallback, useRef, type CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import streamCheck from './data/stream_check.json'
import {
  API_URL,
  fetchExamples,
  fetchRandomQuestion,
  gradeQuestion,
  fetchTrace,
  askFixedPipeline,
  streamRoute,
  type Trace,
  type ChatReply,
  type Example,
  type GradeResponse,
  type Turn,
} from './api.ts'
import GraphReplay from './GraphReplay.tsx'
import { ExecutionInspector } from './ExecutionInspector.tsx'
import { Panel, Tag } from './ui.tsx'
import { CostSplit } from './Receipt.tsx'
import { Answer, Basis, ReceiptCard, WhyPanel } from './Explain.tsx'
import { BreakItResult } from './BreakIt.tsx'
import { CompareCard, type FixedView } from './Compare.tsx'
import { ImageAttach, MAX_IMAGE_BYTES, SAMPLE_INVOICE, SAMPLE_INVOICE_QUESTION, loadSample } from './ImageAttach.tsx'
import { AudioRecord, SAMPLE_AUDIO } from './AudioRecord.tsx'
import { applyEvent, startLive, type Live } from './liveTrace.ts'
import { inr, seconds } from './results.ts'
import { remember } from './history.ts'
import { BASELINE, NEUROROUTE } from './evidence.ts'

/**
 * The example whose recorded run fills the first screen before anyone asks a question. Chosen
 * because it shows the most: a handbook search, the calculator, a step up and a second-model check.
 * This only picks which existing recording to display; it changes no answer, route or threshold.
 */
const PREVIEW_EXAMPLE_ID = 'billing'

/** A trace shown as an answer: used for the judge's question and the recorded preview. */
function replyFromTrace(trace: Trace): ChatReply {
  return {
    answer: trace.answer,
    traceId: trace.id,
    tier: trace.rounds[trace.answer_round]?.plan.tier ?? null,
    costUsd: trace.totals.cost_usd,
    singleTurn: true,
    recorded: trace.recorded,
    sabotaged: trace.sabotaged,
    handoff: trace.handoff,
    piiMasked: trace.pii_masked,
    transcript: trace.transcript ?? null,
  }
}

/**
 * The Playground: a three-panel experience (responsive).
 * Left: Chat + configuration. Center: Execution graph replay. Right: Step inspector.
 * On answer arrival: auto-fetch the trace and replay the actual execution graph.
 */
/** Replay speeds: slow ones for walking a judge through each step, 4× to skim. */
type Speed = 0.25 | 0.5 | 1 | 4
const SPEEDS: [Speed, string][] = [
  [0.25, '0.25× (slow)'],
  [0.5, '0.5×'],
  [1, '1× (real time)'],
  [4, '4× (fast)'],
]

export default function Playground() {
  const [question, setQuestion] = useState('')
  const [preference, setPreference] = useState<'cost' | 'balanced' | 'quality'>('balanced')
  const [breakIt, setBreakIt] = useState(false)
  // Side by side (added 7 Dec): also ask the large model + handbook. Off by default, because it
  // spends a second, larger model call; it is off during break-it, which corrupts only NeuroRoute.
  const [compare, setCompare] = useState(false)
  const [fixedView, setFixedView] = useState<FixedView>({ kind: 'off' })
  // An image question (added 7 Dec): the picture as a data URL, sent with the next question.
  const [image, setImage] = useState<string | null>(null)
  // A spoken question (added 8 Dec): the recording as a data URL; it replaces the typed question.
  const [audio, setAudio] = useState<string | null>(null)
  const [reply, setReply] = useState<ChatReply | null>(null)
  const [trace, setTrace] = useState<Trace | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [showInspector, setShowInspector] = useState(true)
  const [graphFullscreen, setGraphFullscreen] = useState(false)
  const [examples, setExamples] = useState<Example[]>([])
  const [judgeResult, setJudgeResult] = useState<GradeResponse | null>(null)
  const [preview, setPreview] = useState(false) // showing the recorded example run, not a live answer
  const touchedRef = useRef(false) // the visitor has run something, so the preview must not appear
  const submitExampleRef = useRef<(example: Example) => void>(() => {})

  // Replay clock state
  const [clockMs, setClockMs] = useState(0)
  const [speed, setSpeed] = useState<Speed>(4)
  const [playing, setPlaying] = useState(false)
  const animationRef = useRef<number | null>(null)
  const lastFrameRef = useRef(0)
  const traceEndRef = useRef(0)
  // Live streaming (added 8 Dec): the graph while the request runs, built from its events. When it
  // ends, the saved trace replaces it and is shown finished, since it was just watched live.
  const [live, setLive] = useState<Live | null>(null)
  const watchedLiveRef = useRef(false)
  // The conversation so far (added 8 Dec): each answered question and its answer. A new question
  // is sent with them, so a follow-up like "and with GST?" can be read on its own.
  const [thread, setThread] = useState<Turn[]>([])
  const [pending, setPending] = useState<string | null>(null) // the sent question, shown while it is answered
  // The chat runs down to "Proof from the benchmark" and keeps one height: the row is as tall as
  // the tallest the graph-and-receipt column has been, so it doesn't shrink while the receipt is
  // gone during an answer (8 Dec). A window resize measures again.
  const rightRef = useRef<HTMLDivElement>(null)
  const [rowMin, setRowMin] = useState(0)
  useEffect(() => {
    const el = rightRef.current
    if (!el) return
    const grow = () => setRowMin((m) => Math.max(m, el.offsetHeight))
    const remeasure = () => setRowMin(el.offsetHeight)
    const observer = new ResizeObserver(grow)
    observer.observe(el)
    window.addEventListener('resize', remeasure)
    return () => { observer.disconnect(); window.removeEventListener('resize', remeasure) }
  }, [])
  // The chat scrolls inside its own panel; each new message, answer or comparison scrolls it to
  // the newest one (8 Dec).
  const chatRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = chatRef.current
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
  }, [thread.length, reply, loading, fixedView])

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
        return
      }
      // No question asked yet: show a recorded run (no model call) instead of an empty graph.
      const recordedId = ex.find((e) => e.id === PREVIEW_EXAMPLE_ID)?.recorded.balanced
      if (!recordedId) return
      fetchTrace(recordedId, controller.signal).then((recordedTrace) => {
        if (touchedRef.current || !recordedTrace.recorded) return
        setReply(replyFromTrace(recordedTrace))
        setTrace(recordedTrace)
        setPreview(true)
      }).catch(() => { /* The preview is optional; the empty state stays. */ })
    }).catch(() => { /* Examples are optional; users can still ask their own question. */ })
    return () => controller.abort()
  }, [])

  // Animation loop for replay
  useEffect(() => {
    if (!playing || !trace) return
    // Start timing afresh, so time spent paused (or before a speed change) is not replayed as a jump.
    lastFrameRef.current = 0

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
      if (watchedLiveRef.current) {
        // Just watched live: show it finished; Replay plays it again.
        watchedLiveRef.current = false
        setClockMs(traceEndRef.current)
        setPlaying(false)
        return
      }
      // Reset and start replay at 4x
      setClockMs(0)
      setSpeed(4)
      setPlaying(true)
      lastFrameRef.current = 0
    }
  }, [trace])

  const handleSubmit = useCallback(async (questionToRun = question, preferenceToRun = preference, audioToRun = audio, historyToRun = thread) => {
    if ((!audioToRun && !questionToRun.trim()) || loading) return
    touchedRef.current = true
    setPreview(false)
    setLoading(true)
    setError(null)
    setReply(null)
    // The box empties as soon as the question is sent; the question shows in the chat instead.
    setPending(audioToRun ? null : questionToRun)
    setQuestion('')
    setJudgeResult(null)
    setTrace(null)
    setSelectedNodeId(null)
    setClockMs(0)
    setPlaying(false)
    lastFrameRef.current = 0

    // The side-by-side compare is for single questions: Priya's pipeline has no rewrite step to show.
    const comparing = compare && !breakIt && historyToRun.length === 0
    setFixedView(comparing ? { kind: 'loading' } : { kind: 'off' })
    if (comparing) {
      // Sent next to the normal request, not after it, so neither waits for the other.
      const fixedController = new AbortController()
      askFixedPipeline(questionToRun, fixedController.signal, image, audioToRun)
        .then((fixedReply) => fetchTrace(fixedReply.trace_id, fixedController.signal))
        .then((fixedTrace) => setFixedView({ kind: 'ok', trace: fixedTrace }))
        .catch((err: unknown) => setFixedView({ kind: 'error', reason: err instanceof Error ? err.message : 'request failed' }))
    }

    try {
      const controller = new AbortController()
      watchedLiveRef.current = false
      setLive(startLive(questionToRun, preferenceToRun, image !== null))
      const asked = audioToRun ? { audio_b64: audioToRun } : { query: questionToRun }
      const response = await streamRoute(
        { ...asked, preference: preferenceToRun, ...(image ? { image_b64: image } : {}), ...(historyToRun.length > 0 ? { history: historyToRun } : {}) },
        controller.signal,
        (name, data) => {
          watchedLiveRef.current = true
          setLive((current) => (current ? applyEvent(current, { name, data }) : current))
        },
        breakIt,
      )
      setReply(response)
      const typed = audioToRun ? (response.transcript ?? '') : questionToRun
      setThread([...historyToRun, { role: 'user', content: typed }, { role: 'assistant', content: response.answer }])
      if (audioToRun) setAudio(null) // what was heard shows in the answer ("Heard: …")

      // Fetch full trace for replay
      if (response.traceId) {
        const fullTrace = await fetchTrace(response.traceId, controller.signal)
        remember(fullTrace)
        setTrace(fullTrace)
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Request failed')
      if (!audioToRun) setQuestion(questionToRun) // put it back, so it can be sent again
    } finally {
      setLive(null)
      setLoading(false)
      setPending(null)
    }
  }, [question, preference, breakIt, compare, image, audio, loading, thread])

  const handleJudgeQuestion = useCallback(async () => {
    if (loading) return
    touchedRef.current = true
    setPreview(false)
    setLoading(true)
    setError(null)
    setReply(null)
    setTrace(null)
    setJudgeResult(null)
    setFixedView({ kind: 'off' })
    setSelectedNodeId(null)
    setClockMs(0)
    setPlaying(false)
    setBreakIt(false)
    setThread([]) // a benchmark question starts a new conversation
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
      setReply(replyFromTrace(fullTrace))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The held-out question could not be graded')
    } finally {
      setLoading(false)
    }
  }, [loading, preference])

  // An example starts a new conversation, so it is answered exactly as recorded.
  const handleExampleClick = (ex: Example) => {
    setQuestion(ex.question)
    setAudio(null)
    setThread([])
    void handleSubmit(ex.question, preference, null, [])
  }

  submitExampleRef.current = (ex) => {
    setQuestion(ex.question)
    setAudio(null)
    setThread([])
    void handleSubmit(ex.question, preference, null, [])
  }

  const handleGraphNodeClick = (nodeId: string | null) => {
    setSelectedNodeId(nodeId)
    if (nodeId) setShowInspector(true)
  }

  const handleScrubberChange = (value: number) => {
    setPlaying(false)
    setClockMs(value)
  }

  // Full-screen graph: Esc closes it, and the page behind it does not scroll while it is open.
  useEffect(() => {
    if (!graphFullscreen) return
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setGraphFullscreen(false) }
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    window.addEventListener('keydown', onKey)
    return () => {
      document.body.style.overflow = overflow
      window.removeEventListener('keydown', onKey)
    }
  }, [graphFullscreen])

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

  const graphCanvas = (
    hasTrace && trace?.handoff ? (
                    <div className="flex h-full flex-col items-center justify-center gap-2 text-center text-amber-800 dark:text-amber-200">
                      <p className="font-medium">Stopped — contact a person</p>
                      <p className="max-w-md text-sm text-slate-400">{trace?.transcript ? 'NeuroRoute stopped after turning the recording into text, before any model answered.' : 'NeuroRoute stopped before a provider call.'} This demo has no staffed transfer integration.</p>
                    </div>
                  ) : hasTrace ? (
                    <GraphReplay
                      trace={trace}
                      clockMs={clockMs}
                      selectedId={selectedNodeId}
                      onNodeClick={handleGraphNodeClick}
                    />
                  ) : live && live.trace.rounds.length > 0 ? (
                    <div className="relative h-full">
                      <span title="Each step appears as it starts and turns done as it ends, sent by the server while the question is answered." className="absolute right-2 top-2 z-10 flex items-center gap-1.5 rounded-full border border-rose-500/40 bg-rose-500/10 px-2 py-0.5 text-[10px] font-semibold tracking-wide text-rose-700 dark:text-rose-300">
                        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-rose-500" aria-hidden="true" />LIVE
                      </span>
                      <GraphReplay
                        trace={live.trace}
                        clockMs={live.clock}
                        selectedId={selectedNodeId}
                        onNodeClick={handleGraphNodeClick}
                      />
                    </div>
                  ) : live ? (
                    <div className="flex h-full items-center justify-center text-slate-500">
                      <p className="text-center">Starting…</p>
                    </div>
                  ) : (
                    <div className="flex h-full items-center justify-center text-slate-500">
                      <p className="text-center">No execution yet. Send a question to see the live trace.</p>
                    </div>
                  )
  )

  const playback = hasTrace && (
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
                        onChange={(e) => setSpeed(Number(e.target.value) as Speed)}
                        className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-sm text-slate-100 focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent"
                      >
                        {SPEEDS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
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
                )

  const headerSlot = document.getElementById('header-slot')
  // The thread holds the answered turns, the newest pair last: earlier ones are drawn as bubbles,
  // the newest question beside its answer.
  const earlier = reply && thread.length >= 2 ? thread.slice(0, -2) : thread
  const asked = reply ? (thread.length >= 2 ? thread[thread.length - 2].content : reply.question ?? trace?.query) : null

  return (
    <div className="workspace-page min-w-0">
      {headerSlot && createPortal(<PreferenceSwitch value={preference} onChange={setPreference} />, headerSlot)}
      <div className="mx-auto flex max-w-full flex-col gap-5">
        <SdkBanner />

        {/* Layout from the Stitch Playground (8 Dec): the support chat on the left, the live graph
            and the receipt on the right; stacked below xl. */}
        <div className="grid min-w-0 grid-cols-1 gap-5 xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        <div className="relative min-w-0 xl:min-h-[max(34rem,var(--row-min))]" style={{ '--row-min': `${rowMin}px` } as CSSProperties}>
        <section id="question" aria-labelledby="chat-title" className="panel question-composer flex h-[calc(100dvh-13rem)] min-h-[34rem] min-w-0 flex-col xl:absolute xl:inset-0 xl:h-auto xl:min-h-0">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-800 pb-4">
            <div>
              <h2 id="chat-title" className="card-title">Acme Cloud support</h2>
              <p className="card-note" title="The Playground streams each step from POST /v1/route/stream, so the graph is drawn while the question is answered.">Live streaming · side-by-side compare</p>
            </div>
            <label title={thread.length > 0 ? 'Compare works on single questions: start a new conversation to use it.' : "Also asks the large model + handbook, Priya's pipeline today, and shows both answers side by side. Costs one more large-model call."} className={`flex min-h-10 items-center gap-2 rounded-full border border-slate-700 px-3 text-xs font-medium text-slate-200 ${breakIt || thread.length > 0 ? 'opacity-50' : ''}`}><input type="checkbox" checked={compare && !breakIt && thread.length === 0} disabled={breakIt || thread.length > 0} onChange={(e) => setCompare(e.target.checked)} className="accent-accent" /> Compare with large model + handbook</label>
          </div>

          <div ref={chatRef} tabIndex={0} aria-label="Conversation" className="-mx-2 flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-2 py-5" aria-live="polite">
            {earlier.map((turn, i) => turn.role === 'user'
              ? <CustomerBubble key={i} text={turn.content} />
              : <p key={i} className="max-w-[90%] rounded-xl border border-slate-800 px-4 py-3 text-sm text-slate-300">{turn.content}</p>)}
            {asked && <CustomerBubble text={asked} />}
            {reply && preview && <PreviewBanner />}
            {reply && <div className="min-w-0"><p className="mb-1.5 text-xs font-semibold text-slate-400">Acme Cloud Assistant (NeuroRoute)</p><AnswerReceiptDisplay part="answer" reply={reply} trace={trace} breakIt={breakIt} judgeResult={judgeResult} /></div>}
            {loading && !reply && pending && <CustomerBubble text={pending} />}
            {loading && <p role="status" className="text-sm text-slate-400">Answering… each step appears in the graph as it runs.</p>}
            {!reply && !loading && <p className="m-auto text-sm text-slate-400">Ask a support question below, or pick an example.</p>}
            {!preview && <CompareCard mine={trace} fixed={fixedView} />}
          </div>

          <div className="flex shrink-0 flex-col gap-3 border-t border-slate-800 pt-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <button type="button" onClick={() => void handleJudgeQuestion()} disabled={loading} className="flex min-h-10 items-center gap-2 rounded-lg bg-accent/15 px-3 text-xs font-semibold text-accent hover:bg-accent/25">
                <svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><path d="M16 3h5v5M4 20 21 3M21 16v5h-5M15 15l6 6M4 4l5 5" /></svg>
                Try a question we didn't choose
              </button>
              <div className="flex flex-wrap items-center gap-2">
                {thread.length > 0 && <button type="button" onClick={() => { setThread([]); setQuestion('') }} disabled={loading} className="min-h-10 text-xs text-accent underline underline-offset-4">New conversation</button>}
                <label className="flex min-h-10 items-center gap-2 rounded-full border border-slate-700 px-3 text-xs font-medium text-slate-200"><input type="checkbox" checked={breakIt} onChange={(e) => setBreakIt(e.target.checked)} className="accent-accent" /> Break it: make the small model wrong</label>
              </div>
            </div>
            {thread.length > 0 && <ConversationSoFar thread={thread} disabled={loading} onReset={() => { setThread([]); setQuestion('') }} />}
            {examples.length > 0 && <div className="flex gap-2 overflow-x-auto [scrollbar-width:thin]">{examples.slice(0, 4).map((ex) => <button key={ex.id} type="button" onClick={() => handleExampleClick(ex)} disabled={loading} className="max-w-[18rem] shrink-0 truncate rounded-full border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:border-accent hover:text-accent">{ex.question}</button>)}</div>}
            <form className="flex items-end gap-2" onSubmit={(event) => { event.preventDefault(); void handleSubmit() }}>
              <ImageAttach image={image} onChange={setImage} disabled={loading} maxBytes={MAX_IMAGE_BYTES} />
              <AudioRecord audio={audio} onChange={(next) => { setAudio(next); if (next) setQuestion('') }} disabled={loading} />
              <textarea value={question} onChange={(e) => setQuestion(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); void handleSubmit() } }} placeholder={audio ? 'Spoken question attached: what was heard will appear here' : thread.length > 0 ? 'Ask a follow-up, or start a new conversation…' : 'Ask a question or upload an invoice…'} rows={1} disabled={loading || audio !== null} className="min-h-11 min-w-0 flex-1 resize-y rounded-lg border border-slate-700 bg-slate-950 px-4 py-2.5 text-sm text-slate-100 placeholder-slate-500 transition focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/15" aria-label="Your question" />
              <button type="submit" disabled={(!audio && !question.trim()) || loading} className="btn-primary min-h-11 rounded-lg px-5">{loading ? 'Running…' : 'Send'}</button>
            </form>
            {/* What the icons can't say: what an attachment does, and the samples for a judge without a mic. */}
            <p className="text-[11px] leading-4 text-slate-500">
              {image ? 'Image attached: the large model reads it. Emails and phone numbers inside a picture are not masked.'
                : audio ? 'Spoken question attached: the recording goes to Groq for speech-to-text before anything is masked.'
                : <>Try a sample: <button type="button" disabled={loading} className="text-accent underline underline-offset-2" onClick={() => void loadSample(SAMPLE_INVOICE).then((url) => { setImage(url); setQuestion(SAMPLE_INVOICE_QUESTION) }).catch(() => setError('Could not load the sample invoice.'))}>an invoice</button> · <button type="button" disabled={loading} className="text-accent underline underline-offset-2" onClick={() => void loadSample(SAMPLE_AUDIO).then((url) => { setAudio(url); setQuestion('') }).catch(() => setError('Could not load the spoken sample.'))}>a spoken question</button></>}
            </p>
            {error && <div role="alert" className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-300">{error}</div>}
          </div>
        </section>
        </div>

        <div ref={rightRef} className="grid min-w-0 grid-cols-1 gap-5">
          {/* CENTER PANEL: Execution Graph Replay */}
          {(layoutMode === 'desktop' || layoutMode === 'tablet' || layoutMode === 'mobile') && (
            <section className="flex flex-col min-h-0" style={{ minWidth: 0 }}>
              <Panel
                id="graph"
                title={<span className="flex flex-wrap items-center gap-2">Live graph &amp; receipt{trace && <span className="rounded border border-slate-700 px-2 py-0.5 font-mono text-[11px] font-normal text-slate-300">{trace.id.slice(0, 12)}</span>}</span>}
                note={hasTrace
                  ? traceEnded
                    ? 'Replay complete. Drag the scrubber or click a step to inspect.'
                    : `Replaying at ${speed}× — ${playing ? 'playing' : 'paused'}`
                  : 'Run a question to see the execution graph'}
                className="trace-panel flex-1 flex flex-col min-h-0"
              >
                <div className="relative h-96 min-h-[20rem] w-full">
                  {graphFullscreen ? (
                    <div className="flex h-full items-center justify-center text-sm text-slate-500">Showing in full screen. Press Esc to come back.</div>
                  ) : graphCanvas}
                  {hasTrace && !trace?.handoff && !graphFullscreen && (
                    <button type="button" onClick={() => setGraphFullscreen(true)} className="btn-quiet absolute right-2 top-2 z-10 bg-slate-900 px-2.5 py-1 text-xs" aria-label="Open the graph in full screen">
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true" className="mr-1.5"><path d="M8 3H5a2 2 0 0 0-2 2v3M21 8V5a2 2 0 0 0-2-2h-3M3 16v3a2 2 0 0 0 2 2h3M16 21h3a2 2 0 0 0 2-2v-3" /></svg>
                      Full screen
                    </button>
                  )}
                </div>

                {!graphFullscreen && playback}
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
          {reply && <AnswerReceiptDisplay part="receipt" reply={reply} trace={trace} breakIt={breakIt} judgeResult={judgeResult} />}
        </div>
        </div>

        {/* Break-It Result Banner (if break-it mode and we have a reply and a trace) */}
        {breakIt && reply && trace && !reply.handoff && (
          <BreakItResult trace={trace} />
        )}
        <PlaygroundProof />
      </div>

      {/* Full-screen graph: the same replay, larger, with the step inspector sliding in on the right
          once a step is clicked (below the graph on a phone, where side by side leaves neither
          readable). Esc or the Close button returns to the page. */}
      {graphFullscreen && trace && (
        <div role="dialog" aria-modal="true" aria-labelledby="graph-fullscreen-title" className="fixed inset-0 z-50 flex flex-col gap-4 overflow-y-auto bg-[var(--surface)] p-3 sm:p-5 md:overflow-hidden">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 id="graph-fullscreen-title" className="card-title">How this ran</h2>
              <p className="card-note">
                {selectedNodeId ? 'Click another step, or close its details.' : 'Click a step to see its details.'}
                <span className="md:hidden"> Pinch to zoom the graph.</span>
              </p>
            </div>
            <button type="button" onClick={() => setGraphFullscreen(false)} className="btn-quiet" autoFocus>
              Close <span className="ml-1.5 text-xs text-slate-500">Esc</span>
            </button>
          </div>
          <div className="flex min-h-0 flex-1 flex-col gap-3 md:flex-row md:gap-5">
            <div className="panel flex min-h-[65vh] min-w-0 flex-1 flex-col md:min-h-0">
              <div className="relative min-h-0 flex-1">{graphCanvas}</div>
              {playback}
            </div>
            {selectedNodeId && (
              <aside aria-label="Step inspector" className="panel inspector-slide max-h-[60vh] w-full shrink-0 overflow-y-auto md:max-h-none md:w-[26rem] md:max-w-[45vw]">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h2 className="card-title">Step inspector</h2>
                    <p className="card-note">Details for the selected step</p>
                  </div>
                  <button type="button" onClick={() => setSelectedNodeId(null)} className="btn-quiet px-2 py-0.5 text-xs" aria-label="Close the step details">✕</button>
                </div>
                <div className="card-body">
                  <ExecutionInspector trace={trace} selectedId={selectedNodeId} clock={clockMs} />
                </div>
              </aside>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

/**
 * Answer and receipt display shown below the graph.
 * Shows confidence/safety status, model used, latency, tokens, cost, escalation count, receipt link.
 */
/** The conversation so far (added 8 Dec): what a follow-up is read with, and a way to start over. */
function ConversationSoFar({ thread, disabled, onReset }: { thread: Turn[]; disabled: boolean; onReset: () => void }) {
  const asked = thread.filter((turn) => turn.role === 'user').length
  return (
    <div className="mt-3 flex flex-wrap items-start justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/40 px-3 py-2 text-xs text-slate-400">
      <details className="min-w-0 flex-1">
        <summary className="cursor-pointer" title="The next question is sent with these messages. The small model first rewrites it as a standalone question, then it is answered like any other.">
          Follow-ups on: {asked} earlier {asked === 1 ? 'question' : 'questions'} in this conversation
        </summary>
        <ol className="mt-2 space-y-1">
          {thread.map((turn, i) => (
            <li key={i} className="truncate"><span className="text-slate-500">{turn.role === 'user' ? 'Customer' : 'Assistant'}:</span> {turn.content}</li>
          ))}
        </ol>
      </details>
      <button type="button" onClick={onReset} disabled={disabled} className="text-accent underline underline-offset-4">New conversation</button>
    </div>
  )
}

function AnswerReceiptDisplay({
  part,
  reply,
  trace,
  breakIt,
  judgeResult,
}: {
  part: 'answer' | 'receipt'
  reply: ChatReply
  trace: Trace | null
  breakIt: boolean
  judgeResult: GradeResponse | null
}) {
  const totals = trace?.totals
  return (
    <div className="grid min-w-0 gap-5">
      {part === 'answer' && <Panel id="answer" title="Answer" subtitle={reply.handoff ? (reply.askedAs ? 'Stopped after reading the conversation, before any model answered.' : reply.transcript ? 'Stopped after speech-to-text, before any model answered.' : 'Stopped before a provider call.') : 'The final answer from this request.'}>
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
            <p className="mt-1 text-amber-900/80 dark:text-amber-100/80">{trace?.handoff_reason ?? 'This request is outside the support assistant’s scope.'} {reply.askedAs ? 'The conversation was only read to understand the question; no model answered' : reply.transcript ? 'Only the recording was turned into text; no model answered' : 'No model was called'}, and no staffed human-transfer system is connected.</p>
            {reply.piiMasked > 0 && <p className="mt-1 text-amber-900/80 dark:text-amber-100/80">Masked {reply.piiMasked} email address or phone-like value before routing <Basis kind="measured" />.</p>}
          </div>
        )}
        {reply.askedAs && reply.question && reply.question !== reply.askedAs.trim().split(/\s+/).join(' ') && (
          <p className="text-sm text-slate-400" title="A follow-up: the small model rewrote it as a standalone question from the earlier messages, and that question was answered. How often the rewrite keeps the meaning is not measured (UNVERIFIED).">
            Read as: <span className="text-slate-200">“{reply.question}”</span>
          </p>
        )}
        {(() => {
          // A follow-up whose rewrite came back unchanged although it seems to point back (8 Dec):
          // say so, rather than let the answer look like it understood the conversation.
          const unresolved = trace?.rounds[0]?.nodes.find((n) => n.type === 'rewrite' && n.summary.startsWith('couldn'))
          return unresolved ? (
            <p className="text-sm text-amber-700 dark:text-amber-300" title="The small model was asked to rewrite this follow-up as a standalone question and returned it unchanged. A word in it seems to point back to an earlier message, so the answer may not know what it refers to.">
              Not sure what this refers to: {unresolved.summary.replace(', so the message was answered as sent', '')}. Try naming it in the question.
            </p>
          ) : null
        })()}
        {reply.transcript && (
          <p className="text-sm text-slate-400">
            Heard: <span className="text-slate-200">“{reply.transcript}”</span>
          </p>
        )}
        {/* Answer text */}
        <div className="max-w-none text-slate-100"><Answer text={reply.answer} /></div>

        {/* Receipt summary bar */}
        <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-4 space-y-3">
          <div className="flex flex-wrap items-center gap-3 text-sm">
            {/* Confidence / Safety badge */}
            {!reply.handoff && <ConfidenceSafetyBadge breakIt={breakIt} trace={trace} />}
            {reply.transcript && !reply.handoff && (
              <span title="Whisper turned the recording into text, and a mis-heard word changes the question. The benchmark has no spoken questions, so speech-to-text accuracy is not measured." className="rounded border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 text-xs text-amber-700 dark:text-amber-300">
                Spoken question: check what was heard
              </span>
            )}
            {trace?.analysis.modality === 'image' && (
              <span title="The confidence model learned from text questions only, so this score is less reliable for a picture; the second model's check looked at the picture too." className="rounded border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 text-xs text-amber-700 dark:text-amber-300">
                Image question: confidence not tuned for pictures
              </span>
            )}
            {trace?.rounds.some((round) => round.nodes.some((node) => node.type === 'web_search' && node.status === 'ok')) && (
              <span title="The confidence model learned from handbook and general questions, never from answers written from web results, so this score is less reliable here; the web results are listed in the graph's web step." className="rounded border border-amber-500/30 bg-amber-500/10 px-2.5 py-1 text-xs text-amber-700 dark:text-amber-300">
                Searched the web: confidence not tuned for web answers
              </span>
            )}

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
      </Panel>}
      {part === 'receipt' && <Panel id="answer-receipt" title="Receipt" subtitle="The plan and its cost, taken from the saved trace.">
        {trace?.receipt ? <div className="grid items-stretch gap-4 lg:grid-cols-3 xl:grid-cols-2 [&>*]:h-full [&>*]:mt-0"><ReceiptCard trace={trace} /><CostSplit trace={trace} /><WhyPanel trace={trace} /></div> : trace?.handoff ? <p className="text-sm text-slate-300">No provider was called, so this request has no model cost.</p> : trace ? <p className="text-sm text-slate-300">This fixed run has no adaptive routing receipt.</p> : <p className="text-sm text-slate-400">Loading the request receipt…</p>}
      </Panel>}
    </div>
  )
}

/** Says plainly that the answer below is a saved recording, not a live answer. */
function PreviewBanner() {
  return (
    <p role="status" className="rounded-lg border border-amber-400/40 bg-amber-400/10 px-4 py-2.5 text-sm text-amber-300">
      <strong className="font-semibold">Recorded run of an example question.</strong> Nothing was sent to a model just now. Ask your own question below to run it live.
    </p>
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

/** A customer's message, as a bubble on the right (Stitch Playground, 8 Dec). */
function CustomerBubble({ text }: { text: string }) {
  return (
    <div className="flex flex-col items-end gap-1">
      <p className="text-xs font-semibold text-slate-400">Customer</p>
      <p className="max-w-[90%] rounded-xl bg-accent px-4 py-3 text-sm leading-6 text-[var(--color-accent-ink)]">{text}</p>
    </div>
  )
}

/** The three preferences, shown in the top bar while the Playground is open (Stitch, 8 Dec). */
function PreferenceSwitch({ value, onChange }: { value: 'cost' | 'balanced' | 'quality'; onChange: (p: 'cost' | 'balanced' | 'quality') => void }) {
  const names = { cost: 'Lowest cost', balanced: 'Balanced', quality: 'Best quality' } as const
  return (
    <div role="radiogroup" aria-label="What matters most" className="flex rounded-full border border-slate-700 p-1">
      {(['cost', 'balanced', 'quality'] as const).map((p) => (
        <button key={p} type="button" role="radio" aria-checked={value === p} onClick={() => onChange(p)} className={`rounded-full px-3 py-1 text-xs font-medium whitespace-nowrap transition ${value === p ? 'bg-accent text-[var(--color-accent-ink)]' : 'text-slate-300 hover:text-slate-50'}`}>{names[p]}</button>
      ))}
    </div>
  )
}

/** The one-line switch, measured (Stitch's banner): the endpoint Priya points her app at. */
function SdkBanner() {
  const { same, n } = streamCheck.chat_stream
  return (
    <section aria-labelledby="sdk-title" className="panel flex flex-wrap items-center justify-between gap-4">
      <div className="flex min-w-0 items-start gap-3">
        <span aria-hidden="true" className="mt-0.5 font-mono text-sm font-bold text-accent">&lt;/&gt;</span>
        <div className="min-w-0">
          <h2 id="sdk-title" className="flex flex-wrap items-center gap-2 font-display text-base font-semibold text-slate-50">One-line OpenAI SDK switch
            <span className="rounded border border-slate-700 px-2 py-0.5 font-mono text-[11px] font-normal text-slate-300" title="bench/results/stream_check.json, measured">stream=true · {same}/{n} the same</span>
          </h2>
          <p className="text-sm text-slate-400">Point an existing OpenAI client at NeuroRoute; send earlier messages for follow-ups. <a href="/developers" className="text-accent underline underline-offset-2">Developer guide</a></p>
        </div>
      </div>
      <code className="max-w-full overflow-x-auto rounded-lg border border-slate-700 px-3 py-2 font-mono text-xs whitespace-nowrap text-accent">client = OpenAI(base_url="{API_URL}/v1", api_key="demo")</code>
    </section>
  )
}
