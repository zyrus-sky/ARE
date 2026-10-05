/**
 * Canvas (F3): build analysis pipelines from nodes and run them on the backend engine (/api/flow).
 * Everything shown comes from the engine: the node catalog, parameter forms, column lists, run status and outputs.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import {
  Background, Controls, MiniMap, ReactFlow, ReactFlowProvider, addEdge, useEdgesState, useNodesState, useReactFlow,
  type Connection, type Edge, type Node,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import {
  BookmarkPlus, Download, FilePlus2, FileText, FolderOpen, LayoutGrid, Loader2, MessageSquareText, Play, Save, Search, Square, Trash2, X,
} from 'lucide-react';
import type { ColumnInfo } from '../../../../../packages/types/src/dataset';
import { useDatasetStore } from '../../stores/DatasetStore';
import { sheets as sheetsApi } from '../../lib/api';
import { BORDER, MUTED, btn, errorBox, input } from '../data-sources/styles';
import { CategoryIcon } from './categoryIcons';
import { useResolvedTheme } from '../../lib/theme';
import { CATEGORY_COLORS, compatible, findConverter, flowApi, type Converter, type EngineGraph, type NodeSpec, type RunState } from './flowApi';
import { FlowNode, type FlowNodeData } from './FlowNode';
import { OutputView } from './OutputView';
import { ParamField } from './ParamField';
import { AssistPanel, type AssistHandle } from './AssistPanel';
import { looksLikePaper, type AssistChange, type PlanEdge, type PlanNode } from './assistApi';
import { PaperDropDialog, type DroppedPaper } from './PaperDropDialog';
import { SaveTemplateDialog } from './SaveTemplateDialog';
import { ReportDialog } from '../reports/ReportDialog';
import type { ReportFrom } from '../reports/reportsApi';
import { MethodDialog } from '../packs/MethodDialog';
import { packsApi } from '../packs/packsApi';
import { FindPanel } from '../find/FindPanel';
import { FIND_MIME, findApi, type DraggedDataset } from '../find/findApi';
import { Segmented } from '../ui/Segmented';

const NODE_MIME = 'application/x-are-flow-node';
const LAST_PIPELINE = 'are.flow.lastPipeline';
const nodeTypes = { flow: FlowNode };
type FNode = Node<FlowNodeData>;

type GraphNode = { id: string; type: string; position?: { x: number; y: number }; data: { params: Record<string, unknown>; label?: string } };
type GraphEdge = { id?: string; source: string; sourceHandle: string | null; target: string; targetHandle: string | null };

/** A pipeline handed over from another page: a sheet from Authoring, a graph (and its run) from Ask, or a saved pipeline. */
export interface IncomingPipeline {
  name: string;
  sheet?: { title: string; chartType: string; columns: string[]; rows: string[]; sheetId?: string; datasetId: string };
  graph?: { nodes: GraphNode[]; edges: GraphEdge[] };
  run?: RunState;
  pipelineId?: string;
  autorun?: boolean;   // run the whole graph once it is on the canvas (templates)
}

function toEngine(nodes: FNode[], edges: Edge[]): EngineGraph {
  return {
    nodes: nodes.map(n => ({ id: n.id, type: n.data.nodeType, data: { params: n.data.params, label: n.data.label } })),
    edges: edges.map(e => ({ source: e.source, sourceHandle: e.sourceHandle ?? null, target: e.target, targetHandle: e.targetHandle ?? null })),
  };
}

function descendants(id: string, edges: Edge[]): Set<string> {
  const out = new Set<string>([id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const e of edges) if (out.has(e.source) && !out.has(e.target)) { out.add(e.target); grew = true; }
  }
  return out;
}

type XY = { x: number; y: number };

/** Positions for an assistant's pipeline: nodes already on the canvas stay where they are; a new node goes right of
 *  its upstream nodes (left of its downstream ones), stepping down until the spot is free. On an empty canvas the
 *  backend's left-to-right layout is used as it is. */
function placeNodes(g: { nodes: PlanNode[]; edges: PlanEdge[] }, kept: Map<string, XY>): Map<string, XY> {
  const pos = new Map(kept);
  if (!kept.size) { g.nodes.forEach(n => pos.set(n.id, n.position ?? { x: 0, y: 0 })); return pos; }
  const fresh = g.nodes.filter(n => !pos.has(n.id))
    .sort((a, b) => (a.position?.x ?? 0) - (b.position?.x ?? 0) || (a.position?.y ?? 0) - (b.position?.y ?? 0));
  for (const n of fresh) {
    const ups = g.edges.filter(e => e.target === n.id).map(e => pos.get(e.source)).filter((p): p is XY => !!p);
    const downs = g.edges.filter(e => e.source === n.id).map(e => pos.get(e.target)).filter((p): p is XY => !!p);
    const all = [...pos.values()];
    let p: XY = ups.length ? { x: Math.max(...ups.map(u => u.x)) + 300, y: Math.min(...ups.map(u => u.y)) }
      : downs.length ? { x: Math.min(...downs.map(d => d.x)) - 300, y: Math.min(...downs.map(d => d.y)) }
        : { x: Math.min(...all.map(a => a.x)), y: Math.max(...all.map(a => a.y)) + 170 };
    while ([...pos.values()].some(t => Math.abs(t.x - p.x) < 200 && Math.abs(t.y - p.y) < 120)) p = { x: p.x, y: p.y + 140 };
    pos.set(n.id, p);
  }
  return pos;
}

type EditorProps = {
  incoming?: IncomingPipeline | null; onIncomingConsumed?: () => void; onOpenTemplates?: () => void;
  onOpenLibrary?: (jobId: string) => void;   // a dropped paper whose code should become a block
};

function Editor({ incoming, onIncomingConsumed, onOpenTemplates, onOpenLibrary }: EditorProps) {
  const [catalog, setCatalog] = useState<NodeSpec[]>([]);
  const specs = useMemo(() => Object.fromEntries(catalog.map(s => [s.id, s])), [catalog]);
  const [nodes, setNodes, onNodesChange] = useNodesState<FNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [pipeline, setPipeline] = useState<{ id?: string; name: string }>({ name: 'Untitled pipeline' });
  const [dirty, setDirty] = useState(false);
  const [saved, setSaved] = useState<{ id: string; name: string; nodes: number; updated_at: string }[]>([]);
  const [openList, setOpenList] = useState(false);
  const [run, setRun] = useState<RunState | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [schema, setSchema] = useState<{ nodeId: string; cols: Record<string, ColumnInfo[]>; loading: boolean; error?: string } | null>(null);
  const [search, setSearch] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [tab, setTab] = useState<string>('params');
  const { datasets, loaded, refresh: refreshDatasets, upsert: upsertDataset } = useDatasetStore();
  const [paletteTab, setPaletteTab] = useState<'nodes' | 'find'>('nodes');
  const rf = useReactFlow();
  const wrapper = useRef<HTMLDivElement>(null);
  const idCounter = useRef(0);
  // assistant, paper drops, templates
  const [assistOpen, setAssistOpen] = useState(false);
  const [rightTab, setRightTab] = useState<'assistant' | 'node'>('node');
  const [placing, setPlacing] = useState<{ turnId: string; done: number; total: number } | null>(null);
  const [undoable, setUndoable] = useState<Set<string>>(new Set());
  const [paperDrop, setPaperDrop] = useState<DroppedPaper | null>(null);
  const [fileOver, setFileOver] = useState(false);
  const [templateGraph, setTemplateGraph] = useState<{ nodes: unknown[]; edges: unknown[] } | null>(null);
  const [reportFrom, setReportFrom] = useState<ReportFrom | null>(null);
  const [methodJob, setMethodJob] = useState<string | null>(null);   // a paper's method being implemented as a node (§17)
  const [methodFromGap, setMethodFromGap] = useState(false);          // a missing step: the assistant places it (§18)
  const assistRef = useRef<AssistHandle>(null);
  const snapshots = useRef(new Map<string, { nodes: FNode[]; edges: Edge[] }>());
  const latest = useRef<{ nodes: FNode[]; edges: Edge[]; name: string }>({ nodes: [], edges: [], name: '' });

  useEffect(() => { flowApi.catalog().then(setCatalog).catch(e => setError((e as Error).message)); }, []);
  const [converters, setConverters] = useState<Converter[]>([]);
  useEffect(() => { flowApi.converters().then(setConverters).catch(() => undefined); }, [catalog.length]);
  useEffect(() => { if (!loaded) refreshDatasets(); }, [loaded, refreshDatasets]);
  const loadList = useCallback(() => flowApi.pipelines().then(setSaved).catch(() => undefined), []);
  useEffect(() => { loadList(); }, [loadList]);

  const runTo = useRef<(id: string | null) => void>(() => undefined);
  const pendingRun = useRef(false);

  const refreshCatalog = useCallback(() => flowApi.catalog().then(cat => {
    setCatalog(cat);
    const by = Object.fromEntries(cat.map(s => [s.id, s]));
    setNodes(ns => (ns.some(n => !n.data.spec && by[n.data.nodeType])
      ? ns.map(n => (!n.data.spec && by[n.data.nodeType] ? { ...n, data: { ...n.data, spec: by[n.data.nodeType] } } : n)) : ns));
    return cat;
  }), [setNodes]);
  useEffect(() => { if (incoming) refreshCatalog().catch(() => undefined); }, [incoming, refreshCatalog]);

  const decorate = useCallback((n: FNode): FNode => ({ ...n, type: 'flow', data: { ...n.data, spec: specs[n.data.nodeType], onRunTo: (id: string) => runTo.current(id) } }), [specs]);

  const showGraph = useCallback((g: { nodes: GraphNode[]; edges: GraphEdge[] }, run?: RunState) => {
    setNodes(g.nodes.map(n => decorate({ id: n.id, type: 'flow', position: n.position ?? { x: 0, y: 0 },
      data: { nodeType: n.type, label: n.data.label ?? specs[n.type]?.label ?? n.type, params: n.data.params ?? {},
        ...(run?.states[n.id] ? { state: run.states[n.id], stale: false } : {}) } })));
    setEdges(g.edges.map(e => ({ ...e, id: e.id ?? `${e.source}-${e.sourceHandle}-${e.target}-${e.targetHandle}` })));
    setRun(run ?? null); setSelectedId(null); setOpenList(false);
    setTimeout(() => rf.fitView({ padding: 0.2 }), 50);
  }, [decorate, rf, setEdges, setNodes, specs]);

  const loadPipeline = useCallback(async (id: string) => {
    try {
      const p = await flowApi.pipeline(id);
      showGraph(p.graph as { nodes: GraphNode[]; edges: GraphEdge[] });
      setPipeline({ id: p.id, name: p.name });
      setDirty(false);
      try { localStorage.setItem(LAST_PIPELINE, id); } catch { /* storage unavailable */ }
    } catch (e) { setError((e as Error).message); }
  }, [showGraph]);

  // Reopen the last pipeline once the catalog is known, unless another page is handing one over
  useEffect(() => {
    if (!catalog.length || incoming) return;
    let last: string | null = null;
    try { last = localStorage.getItem(LAST_PIPELINE); } catch { /* storage unavailable */ }
    if (last) loadPipeline(last);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [catalog.length]);

  // A graph from Ask (with its run's results) or a saved pipeline opened from Home
  useEffect(() => {
    if (!incoming || incoming.sheet || !catalog.length) return;
    if (incoming.pipelineId) loadPipeline(incoming.pipelineId);
    else if (incoming.graph) {
      showGraph(incoming.graph, incoming.run);
      setPipeline({ name: incoming.name }); setDirty(true);
      pendingRun.current = !!incoming.autorun;
    }
    onIncomingConsumed?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [incoming, catalog.length]);

  // A sheet sent from Authoring becomes Dataset → Chart with the sheet's fields and aggregation
  useEffect(() => {
    if (!incoming?.sheet || !catalog.length) return;
    const meta = incoming.sheet;
    (async () => {
      const sheet = meta.sheetId ? await sheetsApi.get(meta.sheetId).catch(() => null) : null;
      const x = sheet?.columns[0]?.field ?? meta.columns[0] ?? null;
      const ys = sheet?.rows.map(r => r.field) ?? meta.rows;
      const agg = sheet?.rows[0]?.agg ?? 'sum';
      const mark = ['bar', 'line', 'area', 'scatter', 'pie', 'histogram', 'table', 'kpi', 'map'].includes(meta.chartType) ? meta.chartType : 'auto';
      const src = decorate({ id: 'dataset_1', type: 'flow', position: { x: 0, y: 0 }, data: { nodeType: 'dataset_source', label: 'Dataset', params: { dataset: meta.datasetId } } });
      const chart = decorate({ id: 'chart_1', type: 'flow', position: { x: 320, y: 0 }, data: { nodeType: 'chart', label: meta.title,
        params: { mark, x, y: ys, agg: agg === 'none' ? 'none' : agg, color: sheet?.color?.field ?? null, title: meta.title } } });
      setNodes([src, chart]);
      setEdges([{ id: 'e1', source: 'dataset_1', sourceHandle: 'out', target: 'chart_1', targetHandle: 'in' }]);
      setPipeline({ name: incoming.name }); setDirty(true); setRun(null); setSelectedId('chart_1');
      setTimeout(() => rf.fitView({ padding: 0.3 }), 50);
      onIncomingConsumed?.();
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [incoming, catalog.length]);

  useEffect(() => { latest.current = { nodes, edges, name: pipeline.name }; });

  const markStale = useCallback((ids: Set<string>) => {
    setNodes(ns => ns.map(n => (ids.has(n.id) && n.data.state ? { ...n, data: { ...n.data, stale: true } } : n)));
  }, [setNodes]);

  const addNode = useCallback((type: string, position?: { x: number; y: number }, given?: NodeSpec,
                               init?: { params?: Record<string, unknown>; label?: string }) => {
    const spec = given ?? specs[type];
    if (!spec) return;
    const id = `${type}_${Date.now().toString(36)}${(idCounter.current++).toString(36)}`;
    const params = { ...Object.fromEntries(spec.params.map(p => [p.key, p.default])), ...(init?.params ?? {}) };
    const rect = wrapper.current?.getBoundingClientRect();
    setNodes(ns => {
      // Next to the selected node, else the view centre; then step down until the spot is free
      const sel = ns.find(n => n.selected);
      let pos = position ?? (sel ? { x: sel.position.x + 300, y: sel.position.y }
        : rf.screenToFlowPosition({ x: (rect?.left ?? 0) + (rect?.width ?? 800) / 2 - 100, y: (rect?.top ?? 0) + (rect?.height ?? 600) / 2 - 50 }));
      while (!position && ns.some(n => Math.abs(n.position.x - pos.x) < 200 && Math.abs(n.position.y - pos.y) < 110)) pos = { x: pos.x, y: pos.y + 130 };
      return [...ns.map(n => ({ ...n, selected: false })), decorate({ id, type: 'flow', position: pos, selected: true, data: { nodeType: type, label: init?.label ?? spec.label, params } })];
    });
    setSelectedId(id); setTab('params'); setDirty(true);
  }, [decorate, rf, setNodes, specs]);

  const portsOf = useCallback((c: Connection | Edge) => {
    const s = nodes.find(n => n.id === c.source), t = nodes.find(n => n.id === c.target);
    return { s, t, out: s && specs[s.data.nodeType]?.outputs.find(p => p.id === c.sourceHandle),
             inp: t && specs[t.data.nodeType]?.inputs.find(p => p.id === c.targetHandle) };
  }, [nodes, specs]);

  const onConnect = useCallback((c: Connection) => {
    const { s, t, out, inp } = portsOf(c);
    const conv = out && inp ? findConverter(out, inp, converters) : undefined;
    const keep = (es: Edge[]) => es.filter(e => !(e.target === c.target && e.targetHandle === c.targetHandle));
    if (conv && s && t && specs[conv.node]) {
      // Mismatched ports: put the converter in between, drawn as a small adapter chip
      const spec = specs[conv.node];
      const id = `${conv.node.replace(/[^a-z0-9]+/gi, '_')}_${Date.now().toString(36)}`;
      const position = { x: (s.position.x + t.position.x) / 2, y: (s.position.y + t.position.y) / 2 + 90 };
      setNodes(ns => [...ns, decorate({ id, type: 'flow', position,
        data: { nodeType: conv.node, label: conv.label, params: Object.fromEntries(spec.params.map(p => [p.key, p.default])), adapter: true } })]);
      setEdges(es => [...keep(es),
        { id: `e_${c.source}_${id}`, source: c.source!, sourceHandle: c.sourceHandle ?? null, target: id, targetHandle: conv.in_port, style: { strokeWidth: 1.8, strokeDasharray: '4 3' } },
        { id: `e_${id}_${c.target}`, source: id, sourceHandle: conv.out_port, target: c.target!, targetHandle: c.targetHandle ?? null, style: { strokeWidth: 1.8, strokeDasharray: '4 3' } }]);
      setStatus(`Inserted the adapter “${conv.label}” (${out?.data_type ?? out?.type} → ${inp?.data_type ?? inp?.type})`);
    } else {
      setEdges(es => addEdge({ ...c, animated: false, style: { strokeWidth: 1.8 } }, keep(es)));
    }
    markStale(descendants(c.target!, edges));
    setDirty(true);
  }, [converters, decorate, edges, markStale, portsOf, setEdges, setNodes, specs]);

  const isValidConnection = useCallback((c: Connection | Edge) => {
    if (c.source === c.target) return false;
    const { out, inp } = portsOf(c);
    if (!out || !inp || (!compatible(out, inp) && !findConverter(out, inp, converters))) return false;
    return !descendants(c.target, edges).has(c.source);   // no cycles
  }, [converters, edges, portsOf]);

  const updateNode = useCallback((id: string, patch: Partial<FlowNodeData>, staleDownstream = true) => {
    setNodes(ns => ns.map(n => (n.id === id ? { ...n, data: { ...n.data, ...patch } } : n)));
    if (staleDownstream) markStale(descendants(id, edges));
    setDirty(true);
  }, [edges, markStale, setNodes]);

  // ─── runs ───
  const applyRun = useCallback((r: RunState) => {
    setRun(r);
    setNodes(ns => ns.map(n => {
      const st = r.states[n.id];
      return st ? { ...n, data: { ...n.data, state: st, stale: false } } : n;
    }));
  }, [setNodes]);

  useEffect(() => {
    if (run?.status !== 'running') return;
    const t = setInterval(() => { flowApi.run(run.id).then(applyRun).catch(e => setError((e as Error).message)); }, 400);
    return () => clearInterval(t);
  }, [run?.id, run?.status, applyRun]);

  const start = useCallback(async (target: string | null, useCache = true) => {
    if (!nodes.length) return;
    setError(null); setStatus(null);
    try {
      const r = await flowApi.start(toEngine(nodes, edges), target, useCache);
      applyRun(r);
    } catch (e) { setError((e as Error).message); }
  }, [applyRun, edges, nodes]);
  runTo.current = (id: string | null) => { start(id); };
  // A template opened with "Open and run": start once its nodes are on the canvas
  useEffect(() => {
    if (pendingRun.current && nodes.length) { pendingRun.current = false; start(null); }
  }, [nodes, start]);

  useEffect(() => {
    if (run && run.status !== 'running') {
      const graphErr = run.states.__graph__?.error;
      if (graphErr) setError(graphErr);
      else if (run.status === 'done') setStatus(`Ran ${Object.keys(run.states).length} node(s) in ${((run.finished ?? run.started) - run.started).toFixed(1)} s`);
      else if (run.status === 'error') setStatus(null);
    }
  }, [run]);

  // ─── the assistant ───
  const getCanvas = useCallback(() => {
    const { nodes: ns, edges: es } = latest.current;
    const states = Object.fromEntries(ns.filter(n => n.data.state && !n.data.stale)
      .map(n => [n.id, { status: n.data.state!.status, error: n.data.state!.error, outputs: n.data.state!.outputs }]));
    return {
      graph: {
        nodes: ns.map(n => ({ id: n.id, type: n.data.nodeType, position: n.position, data: { label: n.data.label, params: n.data.params } })),
        edges: es.map(e => ({ id: e.id, source: e.source, sourceHandle: e.sourceHandle ?? null, target: e.target, targetHandle: e.targetHandle ?? null })),
      },
      states: Object.keys(states).length ? states : null,
    };
  }, []);

  /** Puts an assistant's pipeline on the canvas: removals and edits at once, then new nodes one at a time. */
  const applyChange = useCallback(async (turnId: string, change: AssistChange) => {
    // a node installed after the Canvas opened (a paper's missing step, §18): fetch the catalog for its ports first
    let byType: Record<string, NodeSpec> = specs;
    if (change.graph.nodes.some(n => !specs[n.type])) byType = Object.fromEntries((await refreshCatalog()).map(s => [s.id, s]));
    const before = { nodes: latest.current.nodes, edges: latest.current.edges };
    snapshots.current = new Map([[turnId, before]]);      // only the latest change can be undone
    setUndoable(new Set([turnId]));
    const g = change.graph;
    const keep = new Set(g.nodes.map(n => n.id));
    const kept = new Map(before.nodes.filter(n => keep.has(n.id)).map(n => [n.id, n.position]));
    const pos = placeNodes(g, kept);
    const byId = new Map(g.nodes.map(n => [n.id, n]));
    const changed = new Set(change.changed);
    const make = (n: PlanNode, flash: 'added' | 'changed'): FNode => {
      const node = decorate({ id: n.id, type: 'flow', position: pos.get(n.id) ?? { x: 0, y: 0 },
        data: { nodeType: n.type, label: n.data.label ?? byType[n.type]?.label ?? n.type, params: n.data.params ?? {}, flash } });
      return { ...node, data: { ...node.data, spec: byType[n.type] } };
    };
    const edgeOf = (e: PlanEdge): Edge => ({ ...e, id: e.id ?? `${e.source}-${e.sourceHandle}-${e.target}-${e.targetHandle}`, style: { strokeWidth: 1.8 } });
    setSelectedId(null);
    setNodes(before.nodes.filter(n => keep.has(n.id)).map(n => (changed.has(n.id) ? { ...make(byId.get(n.id)!, 'changed'), position: n.position } : n)));
    setEdges(g.edges.filter(e => kept.has(e.source) && kept.has(e.target)).map(edgeOf));
    const fresh = g.nodes.filter(n => !kept.has(n.id)).sort((a, b) => pos.get(a.id)!.x - pos.get(b.id)!.x || pos.get(a.id)!.y - pos.get(b.id)!.y);
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    const present = new Set(kept.keys());
    for (let i = 0; i < fresh.length; i++) {
      if (!reduce) await new Promise(r => setTimeout(r, 220));
      present.add(fresh[i].id);
      setNodes(ns => [...ns, make(fresh[i], 'added')]);
      setEdges(g.edges.filter(e => present.has(e.source) && present.has(e.target)).map(edgeOf));
      setPlacing({ turnId, done: i + 1, total: fresh.length });
      if (i === 0 && !kept.size) setTimeout(() => rf.fitView({ padding: 0.3, maxZoom: 1 }), 30);
    }
    setPlacing(null);
    setDirty(true);
    if (change.title && latest.current.name === 'Untitled pipeline') setPipeline(p => ({ ...p, name: change.title }));
    // fit again once React Flow has measured the new nodes (the first fit only knows their positions)
    setTimeout(() => rf.fitView({ padding: 0.2, maxZoom: 1, duration: reduce ? 0 : 300 }), 60);
    setTimeout(() => rf.fitView({ padding: 0.2, maxZoom: 1, duration: reduce ? 0 : 250 }), 450);
    if (change.run_id) flowApi.run(change.run_id).then(applyRun).catch(() => undefined);   // the assistant's test run
    setTimeout(() => setNodes(ns => ns.map(n => (n.data.flash ? { ...n, data: { ...n.data, flash: undefined } } : n))), 1800);
  }, [applyRun, decorate, refreshCatalog, rf, setEdges, setNodes, specs]);

  /** Implement a paper's method as a node and show its progress and review. */
  const implementMethod = useCallback((paperJob: string, focus: string) => {
    packsApi.implement(paperJob, focus).then(j => { setMethodFromGap(false); setMethodJob(j.id); }).catch(e => setError((e as Error).message));
  }, []);

  /** A tool installed a moment ago: reload the catalog, then place its node. */
  const addInstalled = useCallback((type: string) => {
    refreshCatalog().then(cat => {
      const spec = cat.find(s => s.id === type);
      if (spec) addNode(type, undefined, spec);
      else setError(`The new node ${type} is not in the catalog yet: reopen the Canvas`);
    }).catch(e => setError((e as Error).message));
    setMethodJob(null);
  }, [addNode, refreshCatalog]);

  const undoChange = useCallback((turnId: string) => {
    const snap = snapshots.current.get(turnId);
    if (!snap) return;
    setNodes(snap.nodes); setEdges(snap.edges); setDirty(true); setSelectedId(null);
    snapshots.current.delete(turnId);
    setUndoable(new Set());
  }, [setEdges, setNodes]);

  // ─── selection & schema ───
  const selected = nodes.find(n => n.id === selectedId) ?? null;
  const selectedSpec = selected ? specs[selected.data.nodeType] : undefined;
  const nodePanel = !!(selected && selectedSpec);
  const showAssist = assistOpen && (!nodePanel || rightTab === 'assistant');
  const showNode = nodePanel && (!assistOpen || rightTab === 'node');
  const rightOpen = showAssist || showNode;
  const needsColumns = !!selectedSpec?.params.some(p => ['column', 'columns', 'conditions', 'aggregations', 'mapping'].includes(p.type));

  const loadSchema = useCallback(async (id: string) => {
    setSchema({ nodeId: id, cols: {}, loading: true });
    try {
      const r = await flowApi.schema(toEngine(nodes, edges), id);
      const errs = Object.values(r.states).filter(s => s.error).map(s => s.error);
      setSchema({ nodeId: id, cols: r.columns, loading: false, error: errs[0] ?? undefined });
    } catch (e) { setSchema({ nodeId: id, cols: {}, loading: false, error: (e as Error).message }); }
  }, [edges, nodes]);

  const incomingKey = selected ? edges.filter(e => e.target === selected.id).map(e => `${e.source}:${e.sourceHandle}:${e.targetHandle}`).sort().join('|') : '';
  useEffect(() => {
    if (selected && needsColumns && incomingKey) loadSchema(selected.id);
    else if (selected) setSchema({ nodeId: selected.id, cols: {}, loading: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected?.id, incomingKey, needsColumns]);

  // ─── pipelines ───
  const save = useCallback(async () => {
    const graph = { nodes: nodes.map(n => ({ id: n.id, type: n.data.nodeType, position: n.position, data: { params: n.data.params, label: n.data.label } })),
      edges: edges.map(e => ({ id: e.id, source: e.source, sourceHandle: e.sourceHandle, target: e.target, targetHandle: e.targetHandle })) };
    try {
      const p = await flowApi.savePipeline({ id: pipeline.id, name: pipeline.name.trim() || 'Untitled pipeline', graph });
      setPipeline({ id: p.id, name: p.name }); setDirty(false); setStatus('Saved');
      try { localStorage.setItem(LAST_PIPELINE, p.id!); } catch { /* storage unavailable */ }
      loadList();
    } catch (e) { setError((e as Error).message); }
  }, [edges, loadList, nodes, pipeline]);

  const newPipeline = () => {
    if (dirty && !window.confirm('Discard unsaved changes?')) return;
    setNodes([]); setEdges([]); setPipeline({ name: 'Untitled pipeline' }); setDirty(false); setRun(null); setSelectedId(null);
    try { localStorage.removeItem(LAST_PIPELINE); } catch { /* storage unavailable */ }
  };

  const removePipeline = async () => {
    if (!pipeline.id || !window.confirm(`Delete the pipeline “${pipeline.name}”?`)) return;
    try { await flowApi.deletePipeline(pipeline.id); newPipeline(); loadList(); } catch (e) { setError((e as Error).message); }
  };

  // The last run describes the canvas only while every node ran in it and none has changed since; otherwise the
  // report runs the pipeline itself (cached results are reused).
  const openReport = () => {
    const fresh = run && run.status !== 'running' && nodes.every(n => run.states[n.id] && !n.data.stale);
    setReportFrom({ kind: 'canvas', graph: toEngine(nodes, edges), runId: fresh ? run.id : undefined, pipelineId: pipeline.id, pipelineName: pipeline.name });
  };

  const exportPy = async () => {
    try {
      const text = await flowApi.exportScript(toEngine(nodes, edges), pipeline.name, run?.id);
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([text], { type: 'text/x-python' }));
      a.download = `${pipeline.name.replace(/[^A-Za-z0-9_-]+/g, '_') || 'pipeline'}.py`;
      a.click();
      URL.revokeObjectURL(a.href);
    } catch (e) { setError((e as Error).message); }
  };

  const autoLayout = () => {
    const depth: Record<string, number> = {};
    const order = [...nodes];
    for (let pass = 0; pass < nodes.length; pass++) {
      for (const e of edges) depth[e.target] = Math.max(depth[e.target] ?? 0, (depth[e.source] ?? 0) + 1);
    }
    const perCol: Record<number, number> = {};
    setNodes(order.map(n => {
      const d = depth[n.id] ?? 0;
      const row = perCol[d] = (perCol[d] ?? -1) + 1;
      return { ...n, position: { x: d * 300, y: row * 170 } };
    }));
    setDirty(true);
    setTimeout(() => rf.fitView({ padding: 0.2 }), 50);
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setFileOver(false);
    const type = e.dataTransfer.getData(NODE_MIME);
    if (type) { addNode(type, rf.screenToFlowPosition({ x: e.clientX, y: e.clientY })); return; }
    const found = e.dataTransfer.getData(FIND_MIME);          // a dataset from "Find online" (§19): import it, then a Dataset node
    if (found) { addFoundDataset(JSON.parse(found) as DraggedDataset, rf.screenToFlowPosition({ x: e.clientX, y: e.clientY })); return; }
    const pdf = Array.from(e.dataTransfer.files).find(f => f.type === 'application/pdf' || /\.pdf$/i.test(f.name));
    if (pdf) { setPaperDrop({ file: pdf }); return; }
    const link = (e.dataTransfer.getData('text/uri-list') || e.dataTransfer.getData('text/plain')).trim().split(/\s+/)[0] ?? '';
    if (link && looksLikePaper(link)) setPaperDrop({ query: link });
    else if (e.dataTransfer.files.length) setError('Drop a paper as a PDF, or an arXiv, DOI or GitHub link. Data files go on the Data page.');
  };
  /** Adds a dataset "Find online" found to the data catalog and puts a Dataset node for it on the canvas. */
  const addFoundDataset = (d: DraggedDataset, position?: { x: number; y: number }) => {
    setStatus(`Adding “${d.title}” to ARE…`); setError(null);
    findApi.importResult(d.job, d.index).then(added => {
      added.forEach(upsertDataset);
      added.forEach((info, k) => addNode('dataset_source', position && { x: position.x, y: position.y + k * 130 }, undefined,
        { params: { dataset: info.id }, label: info.name.slice(0, 60) }));
      setStatus(`Added “${d.title}” (${added.map(a => `${a.row_count.toLocaleString()} rows`).join(', ')})`);
    }).catch(err => { setStatus(null); setError((err as Error).message); });
  };

  const onDragOver = (e: DragEvent) => {
    e.preventDefault();
    const types = Array.from(e.dataTransfer.types);
    if (!types.includes(NODE_MIME) && !types.includes(FIND_MIME) && (types.includes('Files') || types.includes('text/uri-list'))) setFileOver(true);
  };

  const categories = useMemo(() => {
    const q = search.trim().toLowerCase();
    const groups: Record<string, NodeSpec[]> = {};
    catalog.filter(s => !q || s.label.toLowerCase().includes(q) || s.description.toLowerCase().includes(q) || s.category.toLowerCase().includes(q))
      .forEach(s => { (groups[s.category] ??= []).push(s); });
    const rank = (c: string) => { const i = Object.keys(CATEGORY_COLORS).indexOf(c); return i < 0 ? 99 : i; };
    return Object.entries(groups).sort((a, b) => rank(a[0]) - rank(b[0]));
  }, [catalog, search]);

  const theme = useResolvedTheme();
  const running = run?.status === 'running';
  const st = selected?.data.state;

  return (
    <div style={{ height: '100%', display: 'flex', flexDirection: 'column', background: 'var(--bg)', color: 'var(--text)' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '8px 12px', borderBottom: '1px solid var(--line-strong)', background: 'var(--surface)', flexWrap: 'wrap' }}>
        <input name="floweditor-name" style={{ ...input, width: 220, fontWeight: 600 }} value={pipeline.name} onChange={e => { setPipeline(p => ({ ...p, name: e.target.value })); setDirty(true); }} />
        {dirty && <span style={{ fontSize: 11, color: 'var(--warning)' }}>● unsaved</span>}
        <button style={btn('primary', !dirty)} disabled={!dirty} onClick={save}><Save size={13} /> Save</button>
        <span style={{ position: 'relative' }}>
          <button style={btn()} onClick={() => { loadList(); setOpenList(o => !o); }}><FolderOpen size={13} /> Open</button>
          {openList && (
            <div onMouseLeave={() => setOpenList(false)} style={{ position: 'absolute', top: '110%', left: 0, zIndex: 40, minWidth: 260, maxHeight: 340, overflowY: 'auto', background: 'var(--surface)', border: `1px solid ${BORDER}`, borderRadius: 'var(--radius-panel)', padding: 4 }}>
              {saved.length === 0 && <div style={{ padding: 8, fontSize: 12, color: MUTED }}>No saved pipelines yet.</div>}
              {saved.map(p => (
                <button key={p.id} onClick={() => { if (!dirty || window.confirm('Discard unsaved changes?')) loadPipeline(p.id); }}
                  style={{ display: 'block', width: '100%', textAlign: 'left', padding: '6px 8px', border: 'none', background: 'transparent', color: 'var(--text)', cursor: 'pointer', borderRadius: 'var(--radius-control)' }}>
                  <div style={{ fontSize: 12.5 }}>{p.name}</div><div style={{ fontSize: 11, color: MUTED }}>{p.nodes} nodes · {new Date(p.updated_at).toLocaleString()}</div>
                </button>
              ))}
            </div>
          )}
        </span>
        <button style={btn()} onClick={newPipeline} title="New pipeline"><FilePlus2 size={13} /></button>
        {onOpenTemplates && <button style={btn()} onClick={onOpenTemplates} title="Start from a ready-made pipeline">Templates</button>}
        <button style={{ ...btn('ghost', !nodes.length), width: 28, padding: 0 }} disabled={!nodes.length} onClick={() => setTemplateGraph(getCanvas().graph)}
          title="Save as a template others can fill in" aria-label="Save as template"><BookmarkPlus size={13} /></button>
        {pipeline.id && <button style={btn('danger')} onClick={removePipeline} title="Delete pipeline"><Trash2 size={13} /></button>}
        <span style={{ width: 1, height: 22, background: BORDER, margin: '0 4px' }} />
        {running ? (
          <button style={btn('danger')} onClick={() => run && flowApi.cancel(run.id).catch(e => setError((e as Error).message))}><Square size={12} /> Cancel</button>
        ) : (
          <>
            <button style={btn('primary', !nodes.length)} disabled={!nodes.length} onClick={() => start(null)}><Play size={13} /> Run</button>
            <button style={btn('ghost', !selected)} disabled={!selected} onClick={() => selected && start(selected.id)} title="Run the selected node and what it needs">Run to selected</button>
            <button style={btn('ghost', !nodes.length)} disabled={!nodes.length} onClick={() => start(null, false)} title="Ignore cached results">Run fresh</button>
          </>
        )}
        {running && <Loader2 size={14} className="spin" />}
        <span style={{ marginLeft: 'auto', display: 'flex', gap: 6, alignItems: 'center' }}>
          {status && <span style={{ fontSize: 12, color: 'var(--success)' }}>{status}</span>}
          <button style={btn()} onClick={autoLayout} disabled={!nodes.length} title="Arrange nodes left to right" aria-label="Arrange nodes left to right"><LayoutGrid size={13} /></button>
          <button style={btn('ghost', !nodes.length || running)} disabled={!nodes.length || running} onClick={openReport}
            title="A report of the data, steps, results and sources, as Word, HTML or Markdown"><FileText size={13} /> Report</button>
          <button style={btn('ghost', !nodes.length)} disabled={!nodes.length} onClick={exportPy} title="Download a script that re-runs this pipeline"><Download size={13} /> Python</button>
          <button style={{ ...btn(), ...(assistOpen ? { background: 'var(--surface-3)' } : {}) }} aria-pressed={assistOpen}
            onClick={() => { setAssistOpen(o => !o); setRightTab('assistant'); }} title="Build or change the pipeline by describing it">
            <MessageSquareText size={13} /> Assistant
          </button>
        </span>
      </div>
      {error && <div style={{ ...errorBox, margin: '8px 12px 0', display: 'flex' }}><span style={{ flex: 1 }}>{error}</span><button style={{ ...btn(), padding: 2 }} onClick={() => setError(null)}><X size={12} /></button></div>}

      <div className="flow-body" style={{ flex: 1, minHeight: 0, display: 'flex' }}>
        {/* Palette (hidden while a side panel is open in a narrow window: see .flow-palette in index.css) */}
        <div className={`flow-palette${rightOpen ? ' crowded' : ''}`} style={{ width: paletteTab === 'find' ? 330 : 230, flexShrink: 0, borderRight: '1px solid var(--line-strong)', background: 'var(--surface)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
          <div style={{ padding: '8px 8px 0' }}>
            <Segmented label="Palette" value={paletteTab} onChange={setPaletteTab} options={[['nodes', 'Nodes'], ['find', 'Find online']]} />
          </div>
          {paletteTab === 'find' ? (
            <div style={{ flex: 1, minHeight: 0, padding: 8, display: 'flex', flexDirection: 'column' }}>
              <FindPanel kind="datasets" allowKindSwitch compact draggable
                onImported={added => { added.forEach(upsertDataset); added.forEach(info => addNode('dataset_source', undefined, undefined, { params: { dataset: info.id }, label: info.name.slice(0, 60) })); }}
                onOpenPaper={url => setPaperDrop({ query: url })} />
              <div style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 6 }}>Drag a result onto the canvas: a dataset becomes a Dataset node, a paper opens the paper choices.</div>
            </div>
          ) : (<>
          <div style={{ padding: 8 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, ...input, padding: '5px 8px' }}>
              <Search size={12} color={MUTED} />
              <input name="floweditor-search-nodes" value={search} onChange={e => setSearch(e.target.value)} placeholder={`Search ${catalog.length} nodes`} style={{ flex: 1, background: 'transparent', border: 'none', outline: 'none', color: 'var(--text)', fontSize: 12 }} />
            </div>
          </div>
          <div style={{ flex: 1, overflowY: 'auto', padding: '0 6px 10px' }}>
            {categories.map(([cat, list]) => (
              <div key={cat}>
                <div className="label-caps" style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '12px 6px 4px' }}>
                  <span style={{ width: 8, height: 8, borderRadius: 2, background: CATEGORY_COLORS[cat] ?? 'var(--text-3)' }} />{cat}
                </div>
                {list.map(s => (
                  <div key={s.id} draggable onDragStart={e => e.dataTransfer.setData(NODE_MIME, s.id)} onClick={() => addNode(s.id)} title={s.description}
                    style={{ display: 'flex', gap: 8, alignItems: 'center', height: 28, padding: '0 7px', borderRadius: 'var(--radius-control)', cursor: 'grab', fontSize: 12.5 }}
                    onMouseEnter={e => (e.currentTarget.style.background = 'var(--surface-2)')} onMouseLeave={e => (e.currentTarget.style.background = 'transparent')}>
                    <CategoryIcon category={s.category} /><span>{s.label}</span>
                  </div>
                ))}
              </div>
            ))}
          </div>
          </>)}
        </div>

        {/* Canvas */}
        <div ref={wrapper} style={{ position: 'relative', flex: 1, minWidth: 0 }} onDragOver={onDragOver} onDrop={onDrop}
          onDragLeave={e => { if (!e.currentTarget.contains(e.relatedTarget as globalThis.Node | null)) setFileOver(false); }}>
          <div className={`drop-overlay${fileOver ? ' active' : ''}`}><span className="drop-overlay-text">Drop the paper to build its analysis or use its code</span></div>
          <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes}
            onNodesChange={changes => { onNodesChange(changes); if (changes.some(c => c.type === 'remove' || (c.type === 'position' && !c.dragging))) setDirty(true); }}
            onEdgesChange={changes => {
              const removed = changes.filter(c => c.type === 'remove').map(c => edges.find(e => e.id === c.id)?.target).filter(Boolean) as string[];
              onEdgesChange(changes);
              if (removed.length) { removed.forEach(t => markStale(descendants(t, edges))); setDirty(true); }
            }}
            onConnect={onConnect} isValidConnection={isValidConnection}
            onSelectionChange={({ nodes: sel }) => { const id = sel[0]?.id ?? null; if (id !== selectedId) { setSelectedId(id); setTab('params'); if (id) setRightTab('node'); } }}
            deleteKeyCode={['Delete', 'Backspace']} fitView fitViewOptions={{ maxZoom: 1, padding: 0.2 }} colorMode={theme}
            defaultEdgeOptions={{ style: { strokeWidth: 1.5, stroke: 'var(--line-control)' } }}>
            <Background gap={20} size={1.2} color="var(--line-strong)" />
            <Controls showInteractive={false} />
            <MiniMap pannable zoomable style={{ background: 'var(--surface)' }} nodeColor={n => CATEGORY_COLORS[specs[(n.data as FlowNodeData).nodeType]?.category ?? ''] ?? 'var(--text-3)'} />
          </ReactFlow>
          {!nodes.length && catalog.length > 0 && (
            <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', pointerEvents: 'none' }}>
              <div style={{ color: MUTED, fontSize: 13, textAlign: 'center', lineHeight: 1.7 }}>
                Drag nodes from the left (or click them) to build a pipeline.<br />Start with <b style={{ color: 'var(--text)' }}>Dataset</b> under Input / output, then connect transforms, analyses and charts.
                <br />Or describe it to the <b style={{ color: 'var(--text)' }}>Assistant</b>, or drop a paper's PDF or link here.
              </div>
            </div>
          )}
        </div>

        {/* Right column: the assistant and the node inspector (a switch when both are open) */}
        <div style={{ display: rightOpen ? 'flex' : 'none', flexDirection: 'column', minHeight: 0, width: showAssist ? 380 : 370, maxWidth: '55%', flexShrink: 0, borderLeft: '1px solid var(--line-strong)', background: 'var(--surface)' }}>
        {assistOpen && nodePanel && (
          <div style={{ padding: '8px 12px', borderBottom: '1px solid var(--line)' }}>
            <Segmented label="Right panel" value={showAssist ? 'assistant' : 'node'} onChange={setRightTab} options={[['assistant', 'Assistant'], ['node', 'Node settings']]} />
          </div>
        )}
        <div style={{ display: showAssist ? 'flex' : 'none', flexDirection: 'column', flex: 1, minHeight: 0 }}>
          <AssistPanel ref={assistRef} datasets={datasets} getCanvas={getCanvas} onApply={applyChange} onUndo={undoChange}
            undoable={undoable} placing={placing} onClose={() => setAssistOpen(false)} onImplement={implementMethod}
            onReview={jobId => { setMethodFromGap(true); setMethodJob(jobId); }} />
        </div>
        {showNode && selected && selectedSpec && (
          <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0 }}>
            <div style={{ padding: '10px 12px', borderBottom: '1px solid var(--line-strong)' }}>
              <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                <CategoryIcon category={selectedSpec.category} size={15} />
                <input name="floweditor-label" style={{ ...input, fontWeight: 600 }} value={selected.data.label} onChange={e => updateNode(selected.id, { label: e.target.value }, false)} />
                <button style={{ ...btn(), padding: 4 }} onClick={() => setSelectedId(null)} aria-label="Close"><X size={13} /></button>
              </div>
              <div style={{ fontSize: 12, color: MUTED, marginTop: 6 }}>{selectedSpec.category} · {selectedSpec.description}</div>
              <div style={{ display: 'flex', gap: 4, marginTop: 8, flexWrap: 'wrap' }}>
                {['params', ...(st?.key ? Object.keys(st.outputs ?? {}).map(p => `out:${p}`) : []), ...(st && (st.logs.length || st.queries.length) ? ['log'] : [])].map(t => (
                  <button key={t} onClick={() => setTab(t)} style={{ ...btn(), padding: '3px 9px', fontSize: 12, ...(tab === t ? { color: 'var(--accent)', border: '1px solid color-mix(in srgb, var(--accent) 40%, transparent)' } : {}) }}>
                    {t === 'params' ? 'Settings' : t === 'log' ? 'Log & SQL' : selectedSpec.outputs.find(p => `out:${p.id}` === t)?.label ?? t.slice(4)}
                  </button>
                ))}
              </div>
            </div>
            <div style={{ flex: 1, overflowY: 'auto', padding: 12, display: 'grid', gap: 12, alignContent: 'start' }}>
              {st?.status === 'error' && <div style={errorBox}>{st.error}</div>}
              {selected.data.stale && <div style={{ fontSize: 12, color: 'var(--warning)' }}>Settings or inputs changed since the last run — run again to update the outputs.</div>}
              {tab === 'params' && (
                <>
                  {needsColumns && (
                    <div style={{ fontSize: 12, color: MUTED, display: 'flex', gap: 6, alignItems: 'center' }}>
                      {schema?.loading ? <><Loader2 size={11} className="spin" /> Reading input columns…</>
                        : schema?.error ? <span style={{ color: 'var(--danger)' }}>Upstream: {schema.error}</span>
                          : !edges.some(e => e.target === selected.id) && selectedSpec.inputs.length ? 'Connect an input to choose columns.' : null}
                    </div>
                  )}
                  {selectedSpec.params.length === 0 && <div style={{ fontSize: 12, color: MUTED }}>No settings.</div>}
                  {selectedSpec.params.map(p => (
                    <ParamField key={p.key} spec={p} value={selected.data.params[p.key]} datasets={datasets}
                      columns={schema?.nodeId === selected.id && !schema.loading ? schema.cols[p.port] : undefined}
                      onChange={v => updateNode(selected.id, { params: { ...selected.data.params, [p.key]: v } })} />
                  ))}
                  <button style={btn('primary')} onClick={() => start(selected.id)} disabled={running}><Play size={12} /> Run to here</button>
                </>
              )}
              {tab.startsWith('out:') && st?.key && st.outputs[tab.slice(4)] && (
                <OutputView key={`${st.key}:${tab}`} cacheKey={st.key} port={tab.slice(4)} summary={st.outputs[tab.slice(4)]} />
              )}
              {tab === 'log' && st && (
                <div style={{ display: 'grid', gap: 8 }}>
                  {st.logs.map((l, i) => <pre key={i} style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap', color: 'var(--text-2)' }}>{l}</pre>)}
                  {st.queries.map((q, i) => <pre key={`q${i}`} style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap', color: 'var(--text)', background: 'var(--surface-2)', border: '1px solid var(--line)', padding: 8, borderRadius: 'var(--radius-control)' }}>{q}</pre>)}
                </div>
              )}
            </div>
          </div>
        )}
        </div>
      </div>
      {paperDrop && (
        <PaperDropDialog paper={paperDrop} datasets={datasets} onClose={() => setPaperDrop(null)}
          onBuild={(paper, message, ids) => { setPaperDrop(null); setAssistOpen(true); setRightTab('assistant'); assistRef.current?.sendPaper(paper, message, ids); }}
          onUseCode={jobId => { setPaperDrop(null); onOpenLibrary?.(jobId); }}
          onImplement={(jobId, focus) => { setPaperDrop(null); implementMethod(jobId, focus); }} />
      )}
      {methodJob && <MethodDialog jobId={methodJob} onClose={() => setMethodJob(null)} onAddToCanvas={addInstalled} placedByAssistant={methodFromGap} />}
      {reportFrom && <ReportDialog from={reportFrom} onClose={() => setReportFrom(null)} />}
      {templateGraph && (
        <SaveTemplateDialog graph={templateGraph} defaultName={pipeline.name} onClose={() => setTemplateGraph(null)}
          onSaved={t => { setTemplateGraph(null); setStatus(`Saved the template “${t.name}”: find it under Templates`); }} />
      )}
    </div>
  );
}

export function FlowEditor(props: EditorProps) {
  return <ReactFlowProvider><Editor {...props} /></ReactFlowProvider>;
}
