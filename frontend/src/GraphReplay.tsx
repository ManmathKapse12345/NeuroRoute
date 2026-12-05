import '@xyflow/react/dist/style.css'
import { Background, Handle, Position, ReactFlow, type NodeProps } from '@xyflow/react'
import { useEffect, useMemo, useState } from 'react'
import type { Trace } from './api.ts'
import { STATUS_WORDS, buildGraph, phaseAt, traceEnd, type StepNode } from './traceGraph.ts'

/**
 * Graph replay (blueprint section 10): the steps NeuroRoute ran for one answer, replayed on the
 * trace's own clock. Steps are sorted by when they started (t_start_ms) and light up as a
 * requestAnimationFrame clock passes them, at 1x or 4x. Mount it with key={trace.id}: a new trace
 * starts a new replay. With `onSelect`, clicking a step picks it (the Trace page's inspector).
 */

const TIER_COLOUR = { S: 'var(--tier-s)', M: 'var(--tier-m)', L: 'var(--tier-l)' } as const

function prefersReducedMotion(): boolean {
  return window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
}

/** A step's state at the replay's clock: pending, running, completed, escalated or failed. */
function stateOf(failed: boolean, skipped: boolean, phase: StepNode['data']['phase'], escalated: boolean) {
  if (phase === 'waiting') return { word: 'Pending', tone: 'text-slate-400' }
  if (phase === 'running') return { word: 'Running', tone: 'text-accent' }
  if (failed) return { word: 'Failed', tone: 'text-rose-300' }
  if (skipped) return { word: 'Skipped', tone: 'text-amber-300' }
  if (escalated) return { word: 'Escalated', tone: 'text-violet-accent' }
  return { word: 'Completed', tone: 'text-emerald-300' }
}

function Step({ data }: NodeProps<StepNode>) {
  const { record, title, detail, tip, tier, phase, selected, escalated } = data
  const failed = record.status === 'error' || record.status === 'timeout'
  const skipped = record.status === 'skipped_budget'
  const border = failed || record.sabotaged
    ? 'border-rose-500'
    : phase === 'running'
      ? 'border-accent'
      : phase === 'done' && escalated
        ? 'border-violet-accent'
        : 'border-slate-700'
  const state = stateOf(failed, skipped, phase, escalated ?? false)
  return (
    <div
      title={tip}
      className={[
        'flex h-full w-full flex-col justify-center rounded-lg border bg-white px-3 shadow-sm transition-opacity duration-300 motion-reduce:transition-none dark:bg-slate-900',
        border,
        skipped ? 'border-dashed' : '',
        phase === 'waiting' ? 'opacity-50' : '',
        phase === 'running' ? 'animate-pulse motion-reduce:animate-none' : '',
        selected ? 'ring-2 ring-slate-900 ring-offset-2 dark:ring-white dark:ring-offset-slate-950' : '',
      ].join(' ')}
      style={tier ? { borderLeft: `5px solid ${TIER_COLOUR[tier]}` } : undefined}
    >
      <Handle type="target" position={Position.Top} id="top" isConnectable={false} className="opacity-0!" />
      <Handle type="target" position={Position.Left} id="left" isConnectable={false} className="opacity-0!" />
      <p className="truncate text-[13px] leading-tight font-medium">
        {title}
        {STATUS_WORDS[record.status]}
      </p>
      <p className="flex justify-between gap-2 text-[11px] leading-tight text-slate-500 dark:text-slate-400">
        <span className="truncate">{detail}</span>
        <span className={`shrink-0 font-medium ${state.tone}`}>{state.word}</span>
      </p>
      {record.sabotaged && (
        <p
          className="mt-0.5 w-fit rounded bg-rose-600 px-1 text-[10px] leading-tight font-semibold text-white"
          title="The break-it demo corrupted this answer before the checks ran"
        >
          broken on purpose
        </p>
      )}
      <Handle type="source" position={Position.Bottom} id="bottom" isConnectable={false} className="opacity-0!" />
      <Handle type="source" position={Position.Right} id="right" isConnectable={false} className="opacity-0!" />
    </div>
  )
}

const NODE_TYPES = { step: Step } // stable: React Flow warns when this object changes

export default function GraphReplay({
  trace,
  selectedId = null,
  onSelect,
}: {
  trace: Trace
  selectedId?: string | null
  onSelect?: (id: string) => void
}) {
  const graph = useMemo(() => buildGraph(trace), [trace])
  const end = useMemo(() => traceEnd(trace), [trace])
  const [still] = useState(prefersReducedMotion)
  const [clock, setClock] = useState(still ? end : 0)
  const [playing, setPlaying] = useState(!still)
  const [speed, setSpeed] = useState<1 | 4>(1)

  useEffect(() => {
    if (!playing) return
    let frame = 0
    let last = performance.now()
    const tick = (now: number) => {
      const step = (now - last) * speed
      last = now
      setClock((c) => Math.min(c + step, end))
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [playing, speed, end])

  useEffect(() => {
    if (clock >= end) setPlaying(false)
  }, [clock, end])

  // Nodes and edges change only when a step changes phase, not on every frame.
  const phases = graph.nodes.map((n) => phaseAt(n.data.record, clock)).join(',')
  const nodes = useMemo(() => {
    const list = phases.split(',')
    return graph.nodes.map((n, i) => ({
      ...n,
      data: { ...n.data, phase: list[i] as StepNode['data']['phase'], selected: n.id === selectedId },
    }))
  }, [graph, phases, selectedId])
  const edges = useMemo(() => {
    const phaseOf = new Map(nodes.map((n) => [n.id, n.data.phase]))
    return graph.edges.map((e) => ({
      ...e,
      animated: phaseOf.get(e.target) === 'running',
      style: { ...e.style, opacity: phaseOf.get(e.target) === 'waiting' ? 0.2 : 1 },
    }))
  }, [graph, nodes])

  const done = clock >= end
  function play() {
    if (done) setClock(0)
    setPlaying(true)
  }

  const ordered = [...graph.nodes].sort((a, b) => a.data.record.t_start_ms - b.data.record.t_start_ms)

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex flex-wrap items-center gap-2 px-4 pt-2 text-xs">
        <button
          type="button"
          onClick={() => (playing ? setPlaying(false) : play())}
          className="rounded-md border border-slate-300 px-2 py-1 font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          {playing ? 'Pause' : done ? 'Replay' : 'Play'}
        </button>
        <div role="group" aria-label="Replay speed" className="flex">
          {([1, 4] as const).map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed={speed === s}
              onClick={() => setSpeed(s)}
              className="border border-slate-300 px-2 py-1 first:rounded-l-md last:rounded-r-md aria-pressed:bg-slate-900 aria-pressed:text-white dark:border-slate-700 dark:aria-pressed:bg-white dark:aria-pressed:text-slate-900"
            >
              {s}×
            </button>
          ))}
        </div>
        <label className="flex min-w-32 flex-1 items-center gap-2">
          <span className="sr-only">Replay position</span>
          <input
            type="range"
            min={0}
            max={end}
            step={end / 200 || 1}
            value={clock}
            onChange={(event) => {
              setPlaying(false)
              setClock(Number(event.target.value))
            }}
            className="flex-1"
          />
        </label>
        <span className="tabular-nums text-slate-500 dark:text-slate-400" title="A replay of the timings this run measured, not a live view">
          Replay:{' '}
          {(clock / 1000).toFixed(1)} s of {(end / 1000).toFixed(1)} s
        </span>
      </div>

      <div className="relative m-2 min-h-56 flex-1 rounded-lg border border-slate-200 dark:border-slate-800" aria-hidden="true">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={NODE_TYPES}
          onNodeClick={onSelect ? (_, node) => onSelect(node.id) : undefined}
          className={onSelect ? '[&_.react-flow__node]:cursor-pointer' : undefined}
          fitView
          fitViewOptions={{ padding: 0.12 }}
          minZoom={0.2}
          maxZoom={1.25}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable={false}
          nodesFocusable={false}
          edgesFocusable={false}
          disableKeyboardA11y
          zoomOnScroll={false}
          preventScrolling={false}
        >
          <Background gap={18} size={1} />
        </ReactFlow>
      </div>

      <ol className="sr-only" aria-label="Steps, in the order they started">
        {ordered.map((n) => (
          <li key={n.id}>
            {n.data.title}
            {STATUS_WORDS[n.data.record.status]}: {n.data.detail}
          </li>
        ))}
      </ol>
    </div>
  )
}
