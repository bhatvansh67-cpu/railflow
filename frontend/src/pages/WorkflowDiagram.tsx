import { useMemo } from 'react'
import { Link } from 'react-router-dom'
import { Printer, ArrowLeft } from 'lucide-react'
import {
  Activity, BadgeCheck, ClipboardCheck, Cpu, Database, FileText, Gauge, GitMerge,
  Globe, History, LayoutGrid, Lock, Octagon, RefreshCcw, Route, ShieldCheck,
  Sparkles, TrainFront, AlertTriangle, Wrench, Play, CheckSquare,
} from 'lucide-react'
import {
  BANDS, EDGES, NODES, NODE_H, NODE_W, PHASE_OF,
  type GraphEdge, type GraphNode,
} from '../lib/workflowTopology'

const ICONS: Record<string, any> = {
  start: Play, validate: ClipboardCheck, maintenance: Wrench, traffic: TrainFront,
  priority: Gauge, merge: GitMerge, historical: History, rag: Database,
  web_research: Globe, evidence: ShieldCheck, candidate: LayoutGrid,
  optimize: Cpu, simulate: Activity, routing: Route, route_optimize: RefreshCcw,
  gate: Lock, validate_constraints: BadgeCheck, risk: AlertTriangle,
  fusion: Sparkles, report: FileText, fail: Octagon, end: CheckSquare,
}

// Static, print-friendly palette (light theme)
const NODE_STYLE: Record<'normal' | 'fail', { fill: string; stroke: string; text: string }> = {
  normal: { fill: 'rgba(29,95,167,0.08)', stroke: '#1D5FA7', text: '#123B66' },
  fail:   { fill: 'rgba(179,38,30,0.08)', stroke: '#B3261E', text: '#8C1F1A' },
}

// main flow / fan-out / feedback loop / failure sink
const EDGE_COLOR: Record<'flow' | 'fanout' | 'loop' | 'fail', { stroke: string; dash: string | undefined; alpha: number }> = {
  flow:   { stroke: '#1D5FA7', dash: undefined, alpha: 0.85 },
  fanout: { stroke: '#64748B', dash: '6 6', alpha: 0.75 },
  loop:   { stroke: '#A15C00', dash: '6 6', alpha: 0.9 },
  fail:   { stroke: '#B3261E', dash: '6 6', alpha: 0.85 },
}

function edgeType(e: GraphEdge): keyof typeof EDGE_COLOR {
  if (e.to === 'fail' || e.from === 'fail') return 'fail'
  if (e.loop) return 'loop'
  if (e.dashed) return 'fanout'
  return 'flow'
}

function edgePath(e: GraphEdge, byId: Record<string, GraphNode>): string {
  const a = byId[e.from]
  const b = byId[e.to]
  if (!a || !b) return ''
  if (e.loop) {
    const x = Math.min(a.x, b.x) - NODE_W / 2 - 84
    return `M ${a.x - NODE_W / 2} ${a.y + 12} H ${x} V ${b.y - NODE_H / 2 + 10} H ${b.x + NODE_W / 2}`
  }
  if (e.to === 'fail' || e.from === 'fail') {
    const fx = byId.fail.x
    const x = a.x
    return `M ${x} ${a.y + NODE_H / 2} C ${(x + fx) / 2} ${a.y + 70}, ${(x + fx) / 2} ${b.y - 70}, ${fx - NODE_W / 2} ${b.y}`
  }
  if (a.y === b.y) {
    const x1 = a.x + NODE_W / 2
    const x2 = b.x - NODE_W / 2
    return `M ${x1} ${a.y} C ${x1 + (x2 - x1) / 2} ${a.y}, ${x2 - (x2 - x1) / 2} ${b.y}, ${x2} ${b.y}`
  }
  return `M ${a.x} ${a.y + NODE_H / 2} C ${a.x} ${a.y + 46}, ${b.x} ${b.y - 46}, ${b.x} ${b.y - NODE_H / 2}`
}

export default function WorkflowDiagram() {
  const byId = useMemo(() => {
    const m: Record<string, GraphNode> = {}
    NODES.forEach(n => (m[n.id] = n))
    return m
  }, [])

  return (
    <div className="min-h-screen bg-gray-100 print:bg-white">
      <style>{`
        @page { size: A4; margin: 12mm; }
        @media print {
          body { background: #fff !important; }
          .no-print { display: none !important; }
          .diagram-card { box-shadow: none !important; border: none !important; padding: 0 !important; }
          .diagram-svg { width: 100% !important; height: auto !important; }
          .diagram-legend { width: 100% !important; box-shadow: none !important; }
        }
      `}</style>

      {/* screen-only top bar */}
      <div className="no-print max-w-6xl mx-auto px-4 py-5 flex items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <Link to="/" className="btn-ghost inline-flex items-center gap-1.5 h-9 text-sm">
            <ArrowLeft className="w-4 h-4" /> Back
          </Link>
          <div>
            <h1 className="text-lg font-extrabold text-gray-900">RailLink AI — Agentic Workflow</h1>
            <p className="text-xs text-gray-500">Full pipeline architecture · 21 stages · 7 phases</p>
          </div>
        </div>
        <button onClick={() => window.print()} className="btn-rail inline-flex items-center gap-2 px-5 py-2.5 text-sm">
          <Printer className="w-4 h-4" /> Print / Save as PDF
        </button>
      </div>

      {/* printable diagram */}
      <div className="max-w-[1400px] mx-auto px-4 sm:px-6 pb-10 print:max-w-none print:px-0 print:pb-0">
        <div className="bg-white rounded-2xl border border-gray-200 p-4 sm:p-6 shadow-sm diagram-card">
          {/* legend */}
          <div className="diagram-legend flex flex-wrap items-center gap-x-5 gap-y-2 mb-5 px-1">
            <span className="text-xs font-bold text-gray-700 mr-1">KEY</span>
            <LegendLine color="#1D5FA7" label="Main flow" />
            <LegendLine color="#64748B" label="Perception fan-out" dashed />
            <LegendLine color="#A15C00" label="Optimization feedback (≤3 retries)" dashed />
            <LegendLine color="#B3261E" label="Failure sink" dashed />
            <span className="inline-flex items-center gap-1.5">
              <span className="w-3.5 h-3.5 rounded bg-blue-50 border border-railway-accent" />
              <span className="text-[11px] text-gray-600">Pipeline stage</span>
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-3.5 h-3.5 rounded bg-red-50 border border-red-600" />
              <span className="text-[11px] text-gray-600">Terminal failure</span>
            </span>
            <span className="ml-auto hidden sm:inline text-[11px] text-gray-400">
              Full resolution — zoom or print to see detail
            </span>
          </div>

          <svg viewBox="0 0 1120 1710" className="diagram-svg w-full h-auto select-none" style={{ display: 'block' }}>
            {/* phase bands */}
            {BANDS.map(b => {
              const inBand = NODES.filter(n => PHASE_OF[n.id] === b.id)
              const xs = inBand.map(n => n.x - NODE_W / 2)
              const xe = inBand.map(n => n.x + (n.width || NODE_W) / 2)
              const x0 = Math.min(...xs) - 16
              const x1 = Math.max(...xe) + 16
              return (
                <g key={b.id}>
                  <rect x={x0} y={b.y0} width={x1 - x0} height={b.y1 - b.y0} rx={14} fill={b.accent}
                    fillOpacity="0.045" stroke={b.accent} strokeOpacity="0.22" strokeDasharray="5 7" />
                  <text x={x0 + 12} y={b.y0 + 17} fontSize="11" fontWeight="700" letterSpacing="1.5"
                    fill={b.accent} fillOpacity="0.9" fontFamily="Inter, sans-serif">
                    {b.label.toUpperCase()}
                  </text>
                </g>
              )
            })}

            {/* edges */}
            {EDGES.map((e, i) => {
              const t = edgeType(e)
              const c = EDGE_COLOR[t]
              const label = e.label
              const labelColor = t === 'loop' ? '#A15C00' : t === 'fail' ? '#B3261E' : '#4B5563'
              return (
                <g key={i}>
                  <path d={edgePath(e, byId)} fill="none" stroke={c.stroke} strokeWidth={t === 'fanout' ? 2 : 2.2}
                    strokeOpacity={c.alpha} strokeDasharray={c.dash} strokeLinecap="round" />
                  {label && (
                    <text x={(byId[e.to].x + byId[e.from].x) / 2} y={Math.min(byId[e.to].y, byId[e.from].y) - 26}
                      textAnchor="middle" fontSize="10" fontWeight="700" letterSpacing="0.5"
                      fill={labelColor} fontFamily="Inter, sans-serif">
                      {label}
                    </text>
                  )}
                </g>
              )
            })}

            {/* nodes */}
            {NODES.map(n => {
              const isFail = n.kind === 'fail'
              const c = NODE_STYLE[isFail ? 'fail' : 'normal']
              const Icon = ICONS[n.id]
              const isTerminal = n.kind === 'start' || n.kind === 'end'
              const w = n.width || NODE_W
              const h = isTerminal ? 32 : NODE_H
              return (
                <g key={n.id} transform={`translate(${n.x - w / 2}, ${n.y - h / 2})`}>
                  <rect width={w} height={h} rx={isTerminal ? 16 : 13}
                    fill={c.fill} stroke={c.stroke} strokeWidth={isTerminal ? 1.6 : 1.7} />
                  <g transform={`translate(${isTerminal ? 14 : 48}, ${h / 2})`}>
                    <circle r={12} fill="rgba(255,255,255,0.9)" stroke={c.stroke} strokeOpacity={0.55} strokeWidth={1} />
                    <Icon x={-6.5} y={-6.5} width={13} height={13} color={c.text} strokeWidth={2} />
                  </g>
                  <text x={isTerminal ? 40 : 70} y={h / 2 + 4} fontSize={isTerminal ? 12.5 : 11.5}
                    fontWeight={700} fill={c.text} fontFamily="Inter, sans-serif">
                    {n.label}
                  </text>
                </g>
              )
            })}
          </svg>
        </div>

        <p className="text-center text-xs text-gray-400 mt-4 print:hidden">
          Tip: use “Print / Save as PDF”, choose A4, and enable background graphics for best fidelity.
        </p>
      </div>
    </div>
  )
}

function LegendLine({ color, label, dashed = false }: { color: string; label: string; dashed?: boolean }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <svg width="28" height="8" aria-hidden="true">
        <line x1="0" y1="4" x2="28" y2="4" stroke={color} strokeWidth={2.5}
          strokeDasharray={dashed ? '5 4' : undefined} strokeLinecap="round" />
      </svg>
      <span className="text-[11px] text-gray-600">{label}</span>
    </span>
  )
}