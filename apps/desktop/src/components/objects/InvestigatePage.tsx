/**
 * Investigate (implementation_plan.md §5, §22.1): the things you study as objects. Every property says where it came
 * from (you, an import, a block run) and keeps its history; objects link to each other; each object offers the paper
 * blocks and pack tools its data can feed, and their results come back onto it. Lenses: properties, graph, table,
 * timeline.
 */
import { Suspense, lazy, memo, useCallback, useEffect, useMemo, useState } from 'react';
import { Background, Controls, Handle, Position, ReactFlow, ReactFlowProvider, type Edge, type Node, type NodeProps } from '@xyflow/react';
import { ChevronDown, History, Link2, Loader2, Play, Plus, Trash2, X } from 'lucide-react';
import type { RecentItem } from '../home/homeApi';
import { useDatasetStore } from '../../stores/DatasetStore';
import { DatasetPicker } from '../data-sources/DatasetPicker';
import { btn, errorBox, input } from '../data-sources/styles';
import { TRUST_STYLE, flowApi, type NodeSpec } from '../flow/flowApi';
import { ActionDialog } from './ActionDialog';
import { PageHeader } from '../shell/PageHeader';
import { Segmented } from '../ui/Segmented';
import { FromDatasetDialog, FromFolderDialog, FromPaperDialog, NewObjectDialog } from './ObjectDialogs';
import {
  FILE_TYPES, locate, objectsApi, parseValue, provenanceText, type HistoryEntry, type ObjAction, type ObjDetail, type ObjProperty, type ObjTypeDef, type ResearchObj,
} from './objectsApi';

type Lens = 'properties' | 'graph' | 'table' | 'timeline' | 'globe' | 'scan' | 'molecule';
// the lenses with large libraries load only when opened
const ObjectsGlobe = lazy(() => import('./ObjectsGlobe'));
const ScanViewer = lazy(() => import('./ScanViewer'));
const MoleculeViewer = lazy(() => import('./MoleculeViewer'));
type DialogKind = null | 'new' | 'dataset' | 'paper' | 'folder' | 'add-files';

const muted: React.CSSProperties = { fontSize: 12, color: 'var(--text-3)' };
const section: React.CSSProperties = { fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--text-3)', margin: '14px 0 6px' };

function short(v: unknown): string {
  if (v == null) return '';
  if (typeof v === 'string') return v;
  if (typeof v === 'number') return Number.isInteger(v) ? String(v) : String(Number(v.toPrecision(6)));
  if (typeof v === 'boolean') return v ? 'yes' : 'no';
  const s = JSON.stringify(v);
  return s.length > 120 ? `${s.slice(0, 120)}…` : s;
}

function Value({ prop, datasetName, onOpenDataset }: { prop: ObjProperty; datasetName: (id: string) => string | undefined; onOpenDataset: (id: string) => void }) {
  const v = prop.value;
  if (prop.type === 'Dataset' && typeof v === 'string') {
    return <button style={{ ...btn('ghost'), height: 22, padding: '0 6px' }} onClick={() => onOpenDataset(v)} title={v}>{datasetName(v) ?? v}</button>;
  }
  if (prop.type && FILE_TYPES.includes(prop.type) && typeof v === 'string') {
    return <span title={v} style={{ fontFamily: '"IBM Plex Mono", Consolas, monospace', fontSize: 11.5 }}>{v.split(/[\\/]/).slice(-2).join('/')}</span>;
  }
  if (prop.type === 'url' && typeof v === 'string' && /^https?:\/\//.test(v)) {
    return <a href={v} target="_blank" rel="noreferrer" style={{ color: 'var(--accent)' }}>{v.replace(/^https?:\/\//, '')}</a>;
  }
  return <span className={typeof v === 'number' ? 'num' : undefined}>{short(v)}</span>;
}

// ─── graph lens ───
const ObjNode = memo(function ObjNode({ data }: NodeProps) {
  const d = data as { label: string; type: string; center: boolean };
  return (
    <div style={{ padding: '8px 12px', background: 'var(--surface)', border: `1px solid ${d.center ? 'var(--accent)' : 'var(--line-control)'}`,
      borderRadius: 'var(--radius-panel)', minWidth: 140, maxWidth: 220, cursor: 'pointer' }}>
      <Handle type="target" position={Position.Top} style={{ opacity: 0, left: '50%', top: '50%' }} />
      <Handle type="source" position={Position.Top} style={{ opacity: 0, left: '50%', top: '50%' }} />
      <div className="label-caps" style={{ fontSize: 10, color: 'var(--text-3)' }}>{d.type}</div>
      <div style={{ fontSize: 12.5, fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{d.label}</div>
    </div>
  );
});
const nodeTypes = { obj: ObjNode };

function GraphLens({ detail, onSelect }: { detail: ObjDetail; onSelect: (id: string) => void }) {
  const { nodes, edges } = useMemo(() => {
    const others = detail.links.filter(l => l.other);
    const n: Node[] = [{ id: detail.id, type: 'obj', position: { x: 0, y: 0 }, data: { label: detail.label, type: detail.type, center: true } }];
    const seen = new Set([detail.id]);
    others.forEach((l, k) => {
      const o = l.other!;
      if (!seen.has(o.id)) {
        seen.add(o.id);
        const a = (2 * Math.PI * k) / Math.max(others.length, 1);
        n.push({ id: o.id, type: 'obj', position: { x: Math.cos(a) * 280, y: Math.sin(a) * 200 }, data: { label: o.label, type: o.type, center: false } });
      }
    });
    const e: Edge[] = others.map(l => ({ id: l.id, source: l.from, target: l.to, label: l.type, labelStyle: { fontSize: 11 },
      style: { stroke: 'var(--line-strong)' }, labelBgStyle: { fill: 'var(--surface)' } }));
    return { nodes: n, edges: e };
  }, [detail]);
  if (!detail.links.length) return <div style={muted}>No links yet. Link this object to others under Properties → Links.</div>;
  return (
    <div style={{ height: 460, border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)' }}>
      <ReactFlowProvider>
        <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView nodesDraggable={false} nodesConnectable={false}
          onNodeClick={(_, n) => { if (n.id !== detail.id) onSelect(n.id); }} proOptions={{ hideAttribution: true }}>
          <Background color="var(--line)" gap={20} />
          <Controls showInteractive={false} />
        </ReactFlow>
      </ReactFlowProvider>
    </div>
  );
}

function TableLens({ objects, current, onSelect }: { objects: ResearchObj[]; current: ObjDetail; onSelect: (id: string) => void }) {
  const same = objects.filter(o => o.type === current.type);
  const cols = [...new Set(same.flatMap(o => Object.keys(o.properties)))].slice(0, 14);
  return (
    <div style={{ overflow: 'auto', border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
        <thead><tr>{['name', ...cols].map(c => <th key={c} style={{ textAlign: 'left', padding: '6px 8px', borderBottom: '1px solid var(--line)', color: 'var(--text-2)', whiteSpace: 'nowrap', position: 'sticky', top: 0, background: 'var(--surface)' }}>{c}</th>)}</tr></thead>
        <tbody>
          {same.map(o => (
            <tr key={o.id} className="row-hover" onClick={() => onSelect(o.id)} style={{ cursor: 'pointer', background: o.id === current.id ? 'var(--accent-soft)' : undefined }}>
              <td style={{ padding: '5px 8px', borderBottom: '1px solid var(--line)', fontWeight: 600 }}>{o.label}</td>
              {cols.map(c => <td key={c} style={{ padding: '5px 8px', borderBottom: '1px solid var(--line)', whiteSpace: 'nowrap', maxWidth: 220, overflow: 'hidden', textOverflow: 'ellipsis' }}>{short(o.properties[c]?.value)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function TimelineLens({ detail }: { detail: ObjDetail }) {
  const [history, setHistory] = useState<HistoryEntry[] | null>(null);
  useEffect(() => { objectsApi.history(detail.id).then(setHistory).catch(() => setHistory([])); }, [detail.id, detail.updated_at]);
  const events = useMemo(() => [
    ...(history ?? []).map(h => ({ at: h.at, text: `${h.name} = ${short(h.value)}`, by: provenanceText(h.provenance) })),
    ...detail.runs.map(r => ({ at: r.started, text: `ran ${r.label}: ${r.status}${r.written.length ? ` (wrote ${r.written.join(', ')})` : ''}`, by: r.run_id ? `run ${r.run_id}` : '' })),
    { at: detail.created_at, text: 'object made', by: '' },
  ].sort((a, b) => b.at.localeCompare(a.at)), [history, detail]);
  if (!history) return <div style={muted}><Loader2 size={12} className="spin" /> Loading…</div>;
  return (
    <ol style={{ listStyle: 'none', margin: 0, padding: 0, display: 'grid', gap: 2 }}>
      {events.map((e, k) => (
        <li key={k} style={{ display: 'grid', gridTemplateColumns: '150px 1fr', gap: 10, fontSize: 12.5, padding: '5px 0', borderBottom: '1px solid var(--line)' }}>
          <span className="num" style={{ color: 'var(--text-3)' }}>{e.at.replace('T', ' ').slice(0, 16)}</span>
          <span>{e.text}{e.by && <span style={{ color: 'var(--text-3)' }}> · {e.by}</span>}</span>
        </li>
      ))}
    </ol>
  );
}

// ─── the page ───
export function InvestigatePage({ onOpenItem }: { onOpenItem: (item: RecentItem) => void }) {
  const [types, setTypes] = useState<ObjTypeDef[]>([]);
  const [objects, setObjects] = useState<ResearchObj[] | null>(null);
  const [typeFilter, setTypeFilter] = useState('');
  const [q, setQ] = useState('');
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<ObjDetail | null>(null);
  const [lens, setLens] = useState<Lens>('properties');
  const [dialog, setDialog] = useState<DialogKind>(null);
  const [menu, setMenu] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [historyOf, setHistoryOf] = useState<{ name: string; rows: HistoryEntry[] } | null>(null);
  const [newProp, setNewProp] = useState({ name: '', value: '' });
  const [newLink, setNewLink] = useState({ type: '', to: '' });
  const [actionQuery, setActionQuery] = useState('');
  const [attach, setAttach] = useState({ name: 'data', dataset: '' });
  const [catalog, setCatalog] = useState<NodeSpec[] | null>(null);
  const [pending, setPending] = useState<ObjAction | null>(null);
  // a block or tool with settings asks for them first; one without runs at once
  const startAction = async (a: ObjAction) => {
    let specs = catalog;
    if (!specs) {
      try { specs = await flowApi.catalog(); setCatalog(specs); } catch (e) { setError((e as Error).message); return; }
    }
    const spec = specs.find(s => s.id === a.node);
    if (spec && spec.params.length) setPending(a);
    else act(() => objectsApi.run(detail!.id, a.node));
  };
  const { datasets, loaded, refresh } = useDatasetStore();
  useEffect(() => { if (!loaded) refresh(); }, [loaded, refresh]);
  const datasetName = useCallback((id: string) => datasets.find(d => d.id === id)?.name, [datasets]);

  const loadList = useCallback(() => objectsApi.list(typeFilter || undefined, q || undefined)
    .then(list => { setObjects(list); setSelected(s => s ?? list[0]?.id ?? null); })
    .catch(e => { setObjects([]); setError((e as Error).message); }), [typeFilter, q]);
  useEffect(() => { objectsApi.types().then(setTypes).catch(() => undefined); }, []);
  useEffect(() => { loadList(); }, [loadList]);
  const loadDetail = useCallback((id: string) => objectsApi.get(id).then(setDetail).catch(e => setError((e as Error).message)), []);
  useEffect(() => { if (selected) loadDetail(selected); }, [selected, loadDetail]);
  // follow running actions until they finish
  const running = !!detail?.runs.some(r => r.status === 'running');
  useEffect(() => {
    if (!running || !selected) return;
    const t = setInterval(() => { loadDetail(selected); loadList(); }, 2000);
    return () => clearInterval(t);
  }, [running, selected, loadDetail, loadList]);

  const act = async (fn: () => Promise<unknown>) => {
    setError(null);
    try { await fn(); if (selected) await loadDetail(selected); await loadList(); } catch (e) { setError((e as Error).message); }
  };
  const made = (list: ResearchObj[]) => { setDialog(null); loadList(); if (list[0]) setSelected(list[0].id); };
  const typeLabel = (t: string) => types.find(x => x.name === t)?.label ?? t;
  const linkTypes = types.find(t => t.name === detail?.type)?.links ?? [];
  // lenses this object can use: a place on the globe, scans, a molecule
  const props = Object.values(detail?.properties ?? {});
  const lenses: [Lens, string][] = [['properties', 'Properties'], ['graph', 'Graph'], ['table', 'Table'], ['timeline', 'Timeline'],
    ...((objects ?? []).some(o => locate(o)) ? [['globe', 'Globe'] as [Lens, string]] : []),
    ...(props.some(p => p.type === 'Volume') ? [['scan', 'Scan'] as [Lens, string]] : []),
    ...(props.some(p => p.type === 'Structure') || detail?.properties.pdb_id ? [['molecule', 'Molecule'] as [Lens, string]] : [])];
  const lensShown: Lens = lenses.some(([k]) => k === lens) ? lens : 'properties';
  const actions = (detail?.actions ?? []).filter(a => !actionQuery || `${a.label} ${a.category} ${a.description}`.toLowerCase().includes(actionQuery.toLowerCase()));

  return (
    <div style={{ height: '100%', display: 'flex', flexDirection: 'column', background: 'var(--bg)', color: 'var(--text)' }}>
      <PageHeader title="Investigate" context="The things you study, what is known about each and where it came from, and what can run on them"
        actions={<>
          <button style={btn()} onClick={() => setDialog('new')}><Plus size={13} /> New object</button>
          <span style={{ position: 'relative' }}>
            <button style={btn()} onClick={() => setMenu(m => !m)} aria-expanded={menu}>From data <ChevronDown size={12} /></button>
            {menu && (
              <div role="menu" onMouseLeave={() => setMenu(false)} style={{ position: 'absolute', right: 0, top: '110%', zIndex: 30, background: 'var(--surface)',
                border: '1px solid var(--line-strong)', borderRadius: 'var(--radius-panel)', boxShadow: 'var(--shadow-float)', padding: 4, minWidth: 220 }}>
                {([['dataset', "A dataset's rows"], ['paper', 'A Library paper'], ['folder', 'Uploaded files (scans, images…)']] as [DialogKind, string][]).map(([k, t]) => (
                  <button key={k} role="menuitem" onClick={() => { setMenu(false); setDialog(k); }}
                    style={{ display: 'block', width: '100%', textAlign: 'left', padding: '6px 10px', fontSize: 12.5, border: 'none', background: 'transparent', color: 'var(--text)', cursor: 'pointer' }}>{t}</button>
                ))}
              </div>
            )}
          </span>
        </>} />
      {error && <div style={{ ...errorBox, margin: '8px 16px 0', display: 'flex' }}><span style={{ flex: 1 }}>{error}</span><button style={{ ...btn('ghost'), height: 'auto', padding: 2 }} onClick={() => setError(null)} aria-label="Dismiss"><X size={12} /></button></div>}
      <div style={{ flex: 1, minHeight: 0, display: 'grid', gridTemplateColumns: '280px 1fr' }}>
        <aside style={{ borderRight: '1px solid var(--line)', background: 'var(--surface)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
          <div style={{ padding: 10, display: 'grid', gap: 6, borderBottom: '1px solid var(--line)' }}>
            <select name="investigate-type" style={input} value={typeFilter} onChange={e => setTypeFilter(e.target.value)} aria-label="Type">
              <option value="">Every type</option>
              {types.map(t => <option key={t.name} value={t.name}>{t.label}</option>)}
            </select>
            <input name="investigate-search" style={input} value={q} onChange={e => setQ(e.target.value)} placeholder="Search names and values" aria-label="Search objects" />
          </div>
          <div style={{ flex: 1, overflowY: 'auto' }}>
            {objects === null && <div style={{ ...muted, padding: 12 }}><Loader2 size={12} className="spin" /> Loading…</div>}
            {objects?.length === 0 && <div style={{ ...muted, padding: 12, lineHeight: 1.5 }}>No objects yet. Make one, or turn a dataset's rows, a Library paper or uploaded scans into objects (From data).</div>}
            {objects?.map(o => (
              <button key={o.id} onClick={() => setSelected(o.id)} aria-current={o.id === selected || undefined}
                style={{ display: 'block', width: '100%', textAlign: 'left', padding: '8px 12px', border: 'none', borderBottom: '1px solid var(--line)', cursor: 'pointer',
                  borderLeft: `2px solid ${o.id === selected ? 'var(--accent)' : 'transparent'}`, background: o.id === selected ? 'var(--accent-soft)' : 'transparent', color: 'var(--text)' }}>
                <div style={{ fontSize: 13, fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{o.label}</div>
                <div style={muted}>{typeLabel(o.type)} · {Object.keys(o.properties).length} properties</div>
              </button>
            ))}
          </div>
        </aside>

        <main style={{ overflow: 'auto', padding: '14px 20px', minWidth: 0 }}>
          {!detail ? null : (
            <>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <div>
                  <div className="label-caps" style={{ fontSize: 10.5, color: 'var(--text-3)' }}>{typeLabel(detail.type)}</div>
                  <h2 className="serif" style={{ fontSize: 19, fontWeight: 600, margin: 0 }}>{detail.label}</h2>
                </div>
                <span style={{ marginLeft: 'auto', display: 'flex', gap: 8, alignItems: 'center' }}>
                  <button style={btn()} onClick={() => setDialog('add-files')} title="Add scans, images, outlines or other files to this object">Add files…</button>
                  <Segmented value={lensShown} options={lenses} onChange={setLens} />
                  <button style={{ ...btn(), width: 28, padding: 0, color: 'var(--danger)' }} aria-label="Delete object" title="Delete object"
                    onClick={() => { if (window.confirm(`Delete “${detail.label}” with its properties, links and files?`)) act(async () => { await objectsApi.remove(detail.id); setSelected(null); setDetail(null); }); }}><Trash2 size={13} /></button>
                </span>
              </div>

              {lensShown === 'globe' && <div style={{ marginTop: 12 }}><Suspense fallback={<div style={muted}><Loader2 size={12} className="spin" /> Loading the globe…</div>}><ObjectsGlobe objects={objects ?? []} currentId={detail.id} onSelect={setSelected} /></Suspense></div>}
              {lensShown === 'scan' && <div style={{ marginTop: 12 }}><Suspense fallback={<div style={muted}><Loader2 size={12} className="spin" /> Loading the scan viewer…</div>}><ScanViewer key={detail.id} detail={detail} /></Suspense></div>}
              {lensShown === 'molecule' && <div style={{ marginTop: 12 }}><Suspense fallback={<div style={muted}><Loader2 size={12} className="spin" /> Loading Mol*…</div>}><MoleculeViewer key={detail.id} detail={detail} /></Suspense></div>}
              {lensShown === 'graph' && <div style={{ marginTop: 12 }}><GraphLens detail={detail} onSelect={setSelected} /></div>}
              {lensShown === 'table' && <div style={{ marginTop: 12 }}><TableLens objects={objects ?? []} current={detail} onSelect={setSelected} /></div>}
              {lensShown === 'timeline' && <div style={{ marginTop: 12 }}><TimelineLens detail={detail} /></div>}
              {lensShown === 'properties' && (
                <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1.4fr) minmax(280px, 1fr)', gap: 20, alignItems: 'start' }}>
                  <div>
                    <div style={section}>Properties</div>
                    <div style={{ border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)' }}>
                      {Object.entries(detail.properties).map(([name, p]) => (
                        <div key={name} style={{ display: 'grid', gridTemplateColumns: '150px 1fr auto', gap: 10, padding: '7px 10px', borderBottom: '1px solid var(--line)', fontSize: 12.5, alignItems: 'baseline' }}>
                          <span style={{ color: 'var(--text-2)', overflow: 'hidden', textOverflow: 'ellipsis' }} title={name}>{name}</span>
                          <span style={{ minWidth: 0, overflowWrap: 'anywhere' }}>
                            <Value prop={p} datasetName={datasetName} onOpenDataset={id => onOpenItem({ kind: 'dataset', id, title: datasetName(id) ?? id, subtitle: '', updated_at: '', status: null, ref: {} })} />
                            {p.type && !['string', 'number'].includes(p.type) && <span style={{ ...muted, marginLeft: 6 }}>{p.type}</span>}
                            <div style={{ fontSize: 11.5, color: 'var(--text-3)' }}>{provenanceText(p.provenance)}</div>
                          </span>
                          {p.versions > 1 ? (
                            <button style={{ ...btn('ghost'), height: 22, padding: '0 6px', fontSize: 11.5 }} title="Earlier values"
                              onClick={() => objectsApi.history(detail.id, name).then(rows => setHistoryOf({ name, rows })).catch(e => setError((e as Error).message))}>
                              <History size={11} /> {p.versions}
                            </button>
                          ) : <span />}
                        </div>
                      ))}
                      <div style={{ display: 'grid', gridTemplateColumns: '150px 1fr auto', gap: 8, padding: 8 }}>
                        <input name="investigate-prop-name" style={{ ...input, height: 28 }} value={newProp.name} onChange={e => setNewProp(p => ({ ...p, name: e.target.value }))} placeholder="property" />
                        <input name="investigate-prop-value" style={{ ...input, height: 28 }} value={newProp.value} onChange={e => setNewProp(p => ({ ...p, value: e.target.value }))} placeholder="value"
                          onKeyDown={e => { if (e.key === 'Enter' && newProp.name.trim()) act(async () => { await objectsApi.edit(detail.id, { properties: { [newProp.name.trim()]: parseValue(newProp.value) } }); setNewProp({ name: '', value: '' }); }); }} />
                        <button style={btn('ghost', !newProp.name.trim())} disabled={!newProp.name.trim()}
                          onClick={() => act(async () => { await objectsApi.edit(detail.id, { properties: { [newProp.name.trim()]: parseValue(newProp.value) } }); setNewProp({ name: '', value: '' }); })}>Set</button>
                      </div>
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: '150px 1fr auto', gap: 8, padding: '6px 0 0' }}>
                      <input name="investigate-attach-name" style={{ ...input, height: 28 }} value={attach.name} onChange={e => setAttach(a => ({ ...a, name: e.target.value }))} placeholder="property" aria-label="Property name for the dataset" />
                      <DatasetPicker name="investigate-attach-dataset" datasets={datasets} value={attach.dataset} onChange={id => setAttach(a => ({ ...a, dataset: id }))} width="100%" align="left" />
                      <button style={btn('ghost', !attach.dataset || !attach.name.trim())} disabled={!attach.dataset || !attach.name.trim()} title="Attach a dataset as a property: tools that take a table are then offered"
                        onClick={() => act(async () => { await objectsApi.edit(detail.id, { properties: { [attach.name.trim()]: { value: attach.dataset, type: 'Dataset' } } }); setAttach({ name: 'data', dataset: '' }); })}>Attach</button>
                    </div>
                    {historyOf && (
                      <div style={{ marginTop: 8, border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)', padding: 8 }}>
                        <div style={{ display: 'flex', alignItems: 'center', fontSize: 12.5, fontWeight: 600, marginBottom: 4 }}>
                          <span style={{ flex: 1 }}>Values of {historyOf.name}, newest first</span>
                          <button style={{ ...btn('ghost'), height: 22, padding: 2 }} onClick={() => setHistoryOf(null)} aria-label="Close"><X size={12} /></button>
                        </div>
                        {historyOf.rows.map((h, k) => <div key={k} style={{ fontSize: 12, padding: '3px 0', borderTop: k ? '1px solid var(--line)' : undefined }}>{short(h.value)} <span style={muted}>· {provenanceText(h.provenance)}</span></div>)}
                      </div>
                    )}

                    <div style={section}>Links</div>
                    {detail.links.map(l => (
                      <div key={l.id} style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 12.5, padding: '3px 0' }}>
                        <Link2 size={12} color="var(--text-3)" />
                        <span style={muted}>{l.direction === 'out' ? l.type : `${l.type} (from)`}</span>
                        {l.other ? <button style={{ ...btn('ghost'), height: 22, padding: '0 6px' }} onClick={() => setSelected(l.other!.id)}>{l.other.label}</button> : <span style={muted}>(deleted)</span>}
                        <button style={{ ...btn('ghost'), height: 22, width: 22, padding: 0, marginLeft: 'auto' }} aria-label="Remove link" onClick={() => act(() => objectsApi.unlink(l.id))}><X size={11} /></button>
                      </div>
                    ))}
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr auto', gap: 6, marginTop: 4 }}>
                      <input name="investigate-link-type" style={{ ...input, height: 28 }} list="investigate-link-types" value={newLink.type} onChange={e => setNewLink(x => ({ ...x, type: e.target.value }))} placeholder="link, e.g. located_at" />
                      <datalist id="investigate-link-types">{linkTypes.map(l => <option key={l.name} value={l.name}>{`to a ${l.to_type}`}</option>)}</datalist>
                      <select name="investigate-link-to" style={{ ...input, height: 28 }} value={newLink.to} onChange={e => setNewLink(x => ({ ...x, to: e.target.value }))}>
                        <option value="">to…</option>
                        {(objects ?? []).filter(o => o.id !== detail.id).map(o => <option key={o.id} value={o.id}>{o.label} ({typeLabel(o.type)})</option>)}
                      </select>
                      <button style={btn('ghost', !newLink.type || !newLink.to)} disabled={!newLink.type || !newLink.to}
                        onClick={() => act(async () => { await objectsApi.link(detail.id, newLink.type.trim(), newLink.to); setNewLink({ type: '', to: '' }); })}>Link</button>
                    </div>
                  </div>

                  <div>
                    <div style={section}>What can run on it</div>
                    {detail.actions.length > 6 && <input name="investigate-action-search" style={{ ...input, height: 28, marginBottom: 6 }} value={actionQuery} onChange={e => setActionQuery(e.target.value)} placeholder="Search blocks and tools" />}
                    {detail.actions.length === 0 && <div style={{ ...muted, lineHeight: 1.5 }}>Nothing yet: blocks and tools are offered when the object has data they take (scans, images, a dataset…). Add it with From data → Uploaded files, or set a dataset as a property.</div>}
                    <div style={{ display: 'grid', gap: 6, maxHeight: 420, overflowY: 'auto' }}>
                      {actions.map(a => {
                        const t = a.kind === 'connector' ? { label: 'Connector', color: 'var(--accent)', hint: 'brings data in for this object from a public source' }
                          : TRUST_STYLE[a.trust] ?? TRUST_STYLE.unverified;
                        const busy = detail.runs.some(r => r.node === a.node && r.status === 'running');
                        return (
                          <div key={a.node} style={{ border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)', padding: '7px 10px' }}>
                            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                              <span style={{ fontSize: 12.5, fontWeight: 600, flex: 1, minWidth: 0 }}>{a.label}</span>
                              <span title={t.hint} style={{ fontSize: 11, color: t.color, border: `1px solid color-mix(in srgb, ${t.color} 40%, transparent)`, borderRadius: 'var(--radius-tag)', padding: '0 5px' }}>{t.label}</span>
                              <button style={btn('ghost', busy)} disabled={busy} onClick={() => startAction(a)}>
                                {busy ? <Loader2 size={12} className="spin" /> : <Play size={12} />} Run
                              </button>
                            </div>
                            <div style={muted}>{a.category} · {[...Object.entries(a.inputs).map(([port, how]) => `${how.property} → ${port}${how.converter_label ? ` (via ${how.converter_label})` : ''}`),
                              ...Object.entries(a.fills ?? {}).map(([param, prop]) => `${prop} → ${param}`)].join(', ')}</div>
                          </div>
                        );
                      })}
                    </div>
                    {detail.runs.length > 0 && (
                      <>
                        <div style={section}>Runs</div>
                        {detail.runs.slice(0, 12).map(r => (
                          <div key={r.id} style={{ fontSize: 12, padding: '4px 0', borderBottom: '1px solid var(--line)' }}>
                            <span style={{ fontWeight: 600 }}>{r.label}</span>{' '}
                            <span style={{ color: r.status === 'failed' ? 'var(--danger)' : r.status === 'done' ? 'var(--success)' : 'var(--text-2)' }}>
                              {r.status === 'running' ? <><Loader2 size={11} className="spin" /> running</> : r.status}
                            </span>
                            <span style={muted}> · {r.started.replace('T', ' ').slice(0, 16)}</span>
                            {r.written.length > 0 && <div style={muted}>wrote {r.written.join(', ')}</div>}
                            {r.error && <div style={{ fontSize: 11.5, color: 'var(--danger)', overflowWrap: 'anywhere' }}>{r.error.slice(0, 300)}</div>}
                          </div>
                        ))}
                      </>
                    )}
                  </div>
                </div>
              )}
            </>
          )}
        </main>
      </div>
      {pending && detail && catalog && (
        <ActionDialog action={pending} spec={catalog.find(s => s.id === pending.node)!} detail={detail} datasets={datasets}
          onClose={() => setPending(null)} onRun={async params => { await objectsApi.run(detail.id, pending.node, params); await loadDetail(detail.id); }} />
      )}
      {dialog === 'new' && types.length > 0 && <NewObjectDialog types={types} onClose={() => setDialog(null)} onDone={made} />}
      {dialog === 'dataset' && <FromDatasetDialog types={types} onClose={() => setDialog(null)} onDone={made} />}
      {dialog === 'paper' && <FromPaperDialog onClose={() => setDialog(null)} onDone={made} />}
      {dialog === 'folder' && <FromFolderDialog types={types} onClose={() => setDialog(null)} onDone={made} />}
      {dialog === 'add-files' && detail && <FromFolderDialog types={types} target={detail} onClose={() => setDialog(null)} onDone={made} />}
    </div>
  );
}
