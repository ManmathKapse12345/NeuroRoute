import '@xyflow/react/dist/style.css'
import { Background, Handle, Position, ReactFlow, type NodeProps } from '@xyflow/react'
import { useMemo } from 'react'
import type { Trace } from './api.ts'
import { STATUS_WORDS, buildGraph, phaseAt, traceEnd, type StepNode } from './traceGraph.ts'

/**
 * Graph replay (blueprint section 10): the steps NeuroRoute ran for one answer, replayed on the
 * trace's own clock. Steps light up as a clock passes them. This component receives clockMs from
 * the parent (Playground) and renders the graph at that moment. No internal animation loop.
 * With `onNodeClick`, clicking a step picks it (the inspector shows details).
 */

const TIER_COLOUR = { S: 'var(--tier-s)', M: 'var(--tier-m)', L: 'var(--tier-l)' } as const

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
  const { record, title, detail, tip, tier, phase, selected, escalated, untraced } = data
  const failed = record.status === 'error' || record.status === 'timeout'
  const skipped = record.status === 'skipped_budget'
  const border = failed || record.sabotaged
    ? 'border-rose-500'
    : phase === 'running'
      ? 'border-accent'
      : phase === 'done' && escalated
        ? 'border-violet-accent'
        : 'border-slate-700'
  const st = stateOf(failed, skipped, phase, escalated ?? false)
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
      <p className="flex justify-between gap-2 text-[11px] leading-tight text-slate-400">
        <span className="truncate">{detail}</span>
        <span className={`shrink-0 font-medium ${st.tone}`}>{st.word}</span>
      </p>
      {record.sabotaged && (
        <p
          className="mt-0.5 w-fit rounded bg-rose-600 px-1 text-[10px] leading-tight font-semibold text-white"
          title="The break-it demo corrupted this answer before the checks ran"
        >
          broken on purpose
        </p>
      )}
      {untraced && phase === 'done' && (
        <p
          className="mt-0.5 w-fit max-w-full truncate rounded bg-amber-500 px-1 text-[10px] leading-tight font-semibold text-slate-950"
          title={`Number check: ${untraced}, so this answer was not accepted`}
        >
          number from no source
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
  clockMs = traceEnd(trace),
  selectedId = null,
  onNodeClick,
}: {
  trace: Trace
  clockMs?: number
  selectedId?: string | null
  onNodeClick?: (id: string) => void
}) {
  const graph = useMemo(() => buildGraph(trace), [trace])
  // Compute phases for each node based on clock
  const nodes = useMemo(() => {
    return graph.nodes.map((n) => ({
      ...n,
      data: {
        ...n.data,
        phase: phaseAt(n.data.record, clockMs),
        selected: n.id === selectedId,
      },
    }))
  }, [graph, clockMs, selectedId])

  // Edges animate when target is running
  const edges = useMemo(() => {
    const phaseOf = new Map(nodes.map((n) => [n.id, n.data.phase]))
    return graph.edges.map((e) => ({
      ...e,
      animated: phaseOf.get(e.target) === 'running',
      style: { ...e.style, opacity: phaseOf.get(e.target) === 'waiting' ? 0.2 : 1 },
    }))
  }, [graph, nodes])

  return (
    <div className="h-full min-h-0 w-full" role="img" aria-label="Execution trace replay">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={NODE_TYPES}
        onNodeClick={onNodeClick ? (_, node) => onNodeClick(node.id) : undefined}
        className={onNodeClick ? '[&_.react-flow__node]:cursor-pointer' : undefined}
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

      {/* Screen reader: steps in start order */}
      <ol className="sr-only" aria-label="Steps, in the order they started">
        {graph.nodes
          .slice()
          .sort((a, b) => a.data.record.t_start_ms - b.data.record.t_start_ms)
          .map((n) => (
            <li key={n.id}>
              {n.data.title}
              {STATUS_WORDS[n.data.record.status]}: {n.data.detail}
            </li>
          ))}
      </ol>
    </div>
  )
}
