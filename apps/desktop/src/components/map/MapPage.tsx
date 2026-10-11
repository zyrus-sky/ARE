/**
 * The workspace map (implementation_plan.md §20): every dataset, paper, pipeline and plugin reference placed by how alike their
 * descriptions are (local sentence embeddings, UMAP). A line joins two items above the threshold and names the words
 * they share. Similarity can be switched off (nothing is embedded) and any item can be left out.
 */
import { memo, useCallback, useEffect, useMemo, useState, type CSSProperties } from 'react';
import { Background, Controls, Handle, Position, ReactFlow, ReactFlowProvider, useReactFlow, type Edge, type Node, type NodeProps } from '@xyflow/react';
import { ArrowUpRight, EyeOff, Eye, Loader2, Power, RefreshCw, TriangleAlert, X } from 'lucide-react';
import type { RecentItem } from '../home/homeApi';
import { PageHeader } from '../shell/PageHeader';
import { btn, errorBox } from '../data-sources/styles';
import { mapApi, type MapItem, type MapKind, type WorkspaceMap } from './mapApi';

const KINDS: [MapKind, string, string][] = [
  ['dataset', 'Datasets', 'var(--viz-1)'], ['paper', 'Papers', 'var(--viz-3)'], ['pipeline', 'Pipelines', 'var(--viz-5)'],
  ['reference', 'References', 'var(--viz-2)'],
];
const COLOR = Object.fromEntries(KINDS.map(([k, , c]) => [k, c])) as Record<MapKind, string>;
const KIND_LABEL: Record<MapKind, string> = { dataset: 'Dataset', paper: 'Paper', pipeline: 'Pipeline', reference: 'Reference' };
const CARD_W = 190, CARD_H = 64, GAP = 18;

/**
 * Card positions from the projection. UMAP puts similar items almost on top of each other, which is right for points
 * but not for cards: the layout is scaled to give the cards room, then cards that still overlap are pushed apart along
 * the shorter overlap, so neighbours stay neighbours. Left-out items stand in a column on the left.
 */
function layout(items: MapItem[], projected: boolean): Map<string, { x: number; y: number }> {
  const out = new Map<string, { x: number; y: number }>();
  if (!projected) { items.forEach(i => out.set(i.id, { x: i.x, y: i.y })); return out; }   // the plain grid
  const active = items.filter(i => !i.skipped);
  const xs = active.map(i => i.x), ys = active.map(i => i.y);
  const x0 = Math.min(...xs), y0 = Math.min(...ys);
  const w = Math.max(...xs) - x0 || 1, h = Math.max(...ys) - y0 || 1;
  const side = Math.sqrt(active.length) * (CARD_W + GAP) * 1.2;
  const pos = active.map(i => ({ id: i.id, x: ((i.x - x0) / w) * side, y: ((i.y - y0) / h) * side * 0.55 }));
  for (let pass = 0; pass < 300; pass++) {
    let moved = false;
    for (let a = 0; a < pos.length; a++) {
      for (let b = a + 1; b < pos.length; b++) {
        const p = pos[a], q = pos[b];
        const dx = q.x - p.x, dy = q.y - p.y;
        const ox = CARD_W + GAP - Math.abs(dx), oy = CARD_H + GAP - Math.abs(dy);
        if (ox <= 0 || oy <= 0) continue;
        moved = true;
        if (ox / CARD_W < oy / CARD_H) { const s = (dx >= 0 ? 1 : -1) * ox / 2; p.x -= s; q.x += s; }
        else { const s = (dy >= 0 ? 1 : -1) * oy / 2; p.y -= s; q.y += s; }
      }
    }
    if (!moved) break;
  }
  pos.forEach(p => out.set(p.id, { x: p.x, y: p.y }));
  const left = Math.min(0, ...pos.map(p => p.x)) - CARD_W - 80;
  items.filter(i => i.skipped).forEach((i, k) => out.set(i.id, { x: left, y: k * (CARD_H + GAP) }));
  return out;
}

type ItemData = { item: MapItem; dim: boolean };
type ItemNode = Node<ItemData, 'item'>;

const ItemCard = memo(function ItemCard({ data, selected }: NodeProps<ItemNode>) {
  const { item, dim } = data;
  return (
    <div title={item.skipped ? 'Left out of the map: not embedded' : undefined}
      style={{ width: 190, padding: '7px 10px 7px 12px', background: 'var(--surface)', borderRadius: 'var(--radius-control)',
               border: `1px ${item.skipped ? 'dashed' : 'solid'} ${selected ? 'var(--accent)' : 'var(--line-strong)'}`,
               boxShadow: selected ? '0 0 0 1px var(--accent)' : 'none', opacity: dim ? 0.35 : item.skipped ? 0.6 : 1,
               position: 'relative', overflow: 'hidden', cursor: 'pointer', transition: 'opacity 120ms' }}>
      <span style={{ position: 'absolute', left: 0, top: 0, bottom: 0, width: 3, background: COLOR[item.kind] }} />
      {/* links join card centres; the handles are only anchors, never for connecting */}
      <Handle type="source" position={Position.Top} isConnectable={false} style={anchor} />
      <Handle type="target" position={Position.Top} isConnectable={false} style={anchor} />
      <div className="label-caps" style={{ fontSize: 10, color: 'var(--text-3)' }}>{KIND_LABEL[item.kind]}{item.skipped ? ' · left out' : ''}</div>
      <div style={{ fontSize: 12.5, fontWeight: 600, lineHeight: 1.3, display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}>{item.label}</div>
      {item.sublabel && <div className="num" style={{ fontSize: 11.5, color: 'var(--text-3)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{item.sublabel}</div>}
    </div>
  );
});
const anchor: CSSProperties = { top: '50%', left: '50%', width: 1, height: 1, minWidth: 0, minHeight: 0, opacity: 0, border: 0, pointerEvents: 'none' };
const nodeTypes = { item: ItemCard };

export function MapPage(props: { onOpenItem: (item: RecentItem) => void }) {
  return <ReactFlowProvider><MapView {...props} /></ReactFlowProvider>;
}

function MapView({ onOpenItem }: { onOpenItem: (item: RecentItem) => void }) {
  const rf = useReactFlow();
  const [threshold, setThreshold] = useState(0.5);
  const [map, setMap] = useState<WorkspaceMap | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState<Record<MapKind, boolean>>({ dataset: true, paper: true, pipeline: true, reference: true });
  const [selected, setSelected] = useState<string | null>(null);
  const [hoverEdge, setHoverEdge] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      setLoading(true);
      mapApi.get(threshold)
        .then(m => { if (live) { setMap(m); setError(null); } })
        .catch(e => { if (live) setError((e as Error).message); })
        .finally(() => { if (live) setLoading(false); });
    }, 200);                                              // the slider asks once it settles
    return () => { live = false; clearTimeout(t); };
  }, [threshold, reload]);

  const byId = useMemo(() => new Map((map?.items ?? []).map(i => [i.id, i])), [map]);
  const positions = useMemo(() => layout(map?.items ?? [], !!map?.enabled), [map]);
  const visible = useCallback((id: string) => { const i = byId.get(id); return !!i && shown[i.kind]; }, [byId, shown]);
  const linked = useMemo(() => {
    if (!selected || !map) return null;
    const s = new Set([selected]);
    for (const e of map.edges) { if (e.from === selected) s.add(e.to); if (e.to === selected) s.add(e.from); }
    return s;
  }, [selected, map]);

  const nodes: ItemNode[] = useMemo(() => (map?.items ?? []).filter(i => shown[i.kind]).map(i => ({
    id: i.id, type: 'item', position: positions.get(i.id) ?? { x: 0, y: 0 }, selected: i.id === selected,
    data: { item: i, dim: !!linked && !linked.has(i.id) },
  })), [map, shown, selected, linked, positions]);

  const edges: Edge[] = useMemo(() => {
    if (!map) return [];
    const span = Math.max(1 - map.threshold, 0.01);
    return map.edges.filter(e => visible(e.from) && visible(e.to)).map(e => {
      const id = `${e.from}|${e.to}`;
      const touches = selected === e.from || selected === e.to;
      const strong = (e.similarity - map.threshold) / span;
      const showLabel = touches || hoverEdge === id;
      return {
        id, source: e.from, target: e.to, type: 'straight', selectable: false, focusable: false,
        style: { stroke: touches ? 'var(--accent)' : 'var(--text-3)', strokeWidth: 1 + strong * 3,
                 opacity: selected && !touches ? 0.15 : 0.35 + strong * 0.5 },
        label: showLabel ? `${e.similarity.toFixed(2)}${e.terms.length ? ` · ${e.terms.join(', ')}` : ''}` : undefined,
        labelStyle: { fontSize: 11, fill: 'var(--text-2)' }, labelBgStyle: { fill: 'var(--surface)' }, labelBgPadding: [4, 2] as [number, number],
      };
    });
  }, [map, visible, selected, hoverEdge]);

  const item = selected ? byId.get(selected) ?? null : null;
  const fallback = map && /fallback/i.test(map.backend);

  const toggleEnabled = async () => {
    if (!map) return;
    setBusy(true);
    try { await mapApi.setEnabled(!map.enabled); setReload(r => r + 1); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  const toggleSkip = async (it: MapItem) => {
    setBusy(true);
    try { await mapApi.setSkipped(it.id, !it.skipped); setReload(r => r + 1); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  const focusOn = (id: string, zoomIn = true) => {
    const i = byId.get(id);
    if (!i) return;
    setSelected(id);
    if (!shown[i.kind]) setShown(s => ({ ...s, [i.kind]: true }));
    const p = positions.get(id) ?? { x: 0, y: 0 };
    rf.setCenter(p.x + CARD_W / 2, p.y + CARD_H / 2, { zoom: zoomIn ? Math.max(rf.getZoom(), 0.9) : rf.getZoom(), duration: 300 });
  };
  const open = (it: MapItem) => onOpenItem({ kind: it.kind, id: it.ref, title: it.label, subtitle: it.sublabel, updated_at: '', status: null, ref: {} });

  const counts = KINDS.map(([k]) => (map?.items ?? []).filter(i => i.kind === k).length);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', background: 'var(--bg)' }}>
      <PageHeader title="Map"
        context={map ? `Datasets, papers, pipelines and plugin references placed by how alike their descriptions are · ${map.backend}` : 'Datasets, papers, pipelines and plugin references placed by how alike their descriptions are'}
        actions={<>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5, color: 'var(--text-2)' }} title="Join two items when their similarity is at least this">
            Link at
            <input name="mappage-similarity-needed-for-a" type="range" min={0.2} max={0.95} step={0.05} value={threshold} disabled={!map?.enabled}
              onChange={e => setThreshold(Number(e.target.value))} aria-label="Similarity needed for a link" style={{ width: 110, accentColor: 'var(--accent)' }} />
            <span className="num" style={{ width: 30 }}>{threshold.toFixed(2)}</span>
          </label>
          <button style={btn('ghost', loading)} disabled={loading} onClick={() => setReload(r => r + 1)} title="Place items again"><RefreshCw size={13} /> Refresh</button>
          <button style={btn('ghost', busy || !map)} disabled={busy || !map} onClick={toggleEnabled}
            title={map?.enabled ? 'Stop embedding: items are shown in a grid' : 'Embed items and place them by similarity'}>
            <Power size={13} /> {map?.enabled === false ? 'Turn similarity on' : 'Turn similarity off'}
          </button>
        </>}>
        <div style={{ display: 'flex', gap: 6, padding: '0 20px 8px', alignItems: 'center', flexWrap: 'wrap' }}>
          {KINDS.map(([k, label, color], n) => (
            <button key={k} onClick={() => setShown(s => ({ ...s, [k]: !s[k] }))} aria-pressed={shown[k]}
              style={{ ...btn('ghost'), height: 24, gap: 6, opacity: shown[k] ? 1 : 0.5 }}>
              <span style={{ width: 8, height: 8, borderRadius: 2, background: shown[k] ? color : 'transparent', border: `1px solid ${color}` }} />
              {label} <span className="num" style={{ color: 'var(--text-3)' }}>{counts[n]}</span>
            </button>
          ))}
          {loading && map && <span style={{ fontSize: 12, color: 'var(--text-3)', display: 'inline-flex', gap: 5, alignItems: 'center' }}><Loader2 size={12} className="spin" /> Updating…</span>}
        </div>
      </PageHeader>

      {error && <div style={{ ...errorBox, margin: '10px 20px 0' }}>{error}</div>}
      {map && !map.enabled && (
        <div style={notice}>Similarity is off: nothing is embedded, so items are shown in a plain grid.</div>
      )}
      {map?.enabled && fallback && (
        <div style={{ ...notice, display: 'flex', gap: 6, alignItems: 'baseline' }}>
          <TriangleAlert size={13} color="var(--warning)" style={{ flexShrink: 0, transform: 'translateY(2px)' }} />
          The local embedding model (all-MiniLM-L6-v2) isn&rsquo;t available, so items are placed by shared words, not by meaning.
        </div>
      )}

      <div style={{ flex: 1, minHeight: 0, display: 'flex' }}>
        <div style={{ flex: 1, minWidth: 0, position: 'relative' }}>
          {!map && loading && (
            <div style={centre}><Loader2 size={16} className="spin" /> Placing your items. The first map loads the embedding model and can take up to a minute.</div>
          )}
          {map && !map.items.length && (
            <div style={centre}>Nothing to place yet. Import a dataset, add a paper in the Library or save a pipeline on the Canvas.</div>
          )}
          {map && map.items.length > 0 && (
            <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.15 }} minZoom={0.1}
              nodesDraggable={false} nodesConnectable={false} edgesFocusable={false} elementsSelectable
              onNodeClick={(_, n) => focusOn(n.id, false)} onPaneClick={() => setSelected(null)}
              onEdgeMouseEnter={(_, e) => setHoverEdge(e.id)} onEdgeMouseLeave={() => setHoverEdge(null)}>
              <Background gap={24} size={1} color="var(--line)" />
              <Controls showInteractive={false} />
            </ReactFlow>
          )}
        </div>

        {item && map && (
          <aside style={{ width: 320, flexShrink: 0, borderLeft: '1px solid var(--line-strong)', background: 'var(--surface)', overflowY: 'auto', padding: 16, display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 12, alignContent: 'start' }}>
            <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="label-caps" style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <span style={{ width: 8, height: 8, borderRadius: 2, background: COLOR[item.kind] }} />{KIND_LABEL[item.kind]}
                </div>
                <div style={{ fontSize: 15, fontWeight: 600, lineHeight: 1.35, marginTop: 4 }}>{item.label}</div>
                {item.sublabel && <div className="num" style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 2 }}>{item.sublabel}</div>}
              </div>
              <button style={{ ...btn('ghost'), width: 28, padding: 0 }} onClick={() => setSelected(null)} aria-label="Close"><X size={14} /></button>
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              <button style={btn('primary')} onClick={() => open(item)}><ArrowUpRight size={13} /> Open</button>
              <button style={btn('ghost', busy)} disabled={busy} onClick={() => toggleSkip(item)}
                title={item.skipped ? 'Embed it and place it by similarity again' : 'Never embed it; its vector is removed'}>
                {item.skipped ? <><Eye size={13} /> Include</> : <><EyeOff size={13} /> Leave out</>}
              </button>
            </div>
            {item.skipped && <div style={{ fontSize: 12.5, color: 'var(--text-3)', lineHeight: 1.5 }}>Left out: it isn&rsquo;t embedded and has no place or links on the map.</div>}
            {!item.skipped && map.enabled && (
              <div>
                <div className="label-caps" style={{ marginBottom: 4 }}>Most alike</div>
                <div className="list-rows">
                  {(map.neighbours[item.id] ?? []).map(n => {
                    const other = byId.get(n.id);
                    if (!other) return null;
                    const edge = map.edges.find(e => (e.from === item.id && e.to === n.id) || (e.to === item.id && e.from === n.id));
                    return (
                      <button key={n.id} className="row-hover" onClick={() => focusOn(n.id)}
                        style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 2, width: '100%', textAlign: 'left', padding: '7px 10px', border: 'none', background: 'transparent', color: 'inherit', cursor: 'pointer', font: 'inherit' }}>
                        <span style={{ display: 'flex', gap: 8, alignItems: 'baseline' }}>
                          <span style={{ width: 7, height: 7, borderRadius: 2, background: COLOR[other.kind], flexShrink: 0 }} />
                          <span style={{ flex: 1, minWidth: 0, fontSize: 12.5, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{other.label}</span>
                          <span className="num" style={{ fontSize: 12, color: edge ? 'var(--text)' : 'var(--text-3)' }}>{n.similarity.toFixed(2)}</span>
                        </span>
                        {edge && edge.terms.length > 0 && <span style={{ fontSize: 11.5, color: 'var(--text-3)', paddingLeft: 15 }}>shares: {edge.terms.join(', ')}</span>}
                      </button>
                    );
                  })}
                </div>
                <div style={{ fontSize: 11.5, color: 'var(--text-3)', marginTop: 6, lineHeight: 1.45 }}>
                  Cosine similarity of the two descriptions (1 = the same meaning). Linked on the map at {map.threshold.toFixed(2)} or more.
                </div>
              </div>
            )}
          </aside>
        )}
      </div>
    </div>
  );
}

const notice: CSSProperties = { margin: '10px 20px 0', padding: '8px 12px', fontSize: 12.5, color: 'var(--text-2)', border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)', background: 'var(--surface)' };
const centre: CSSProperties = { position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 8, padding: 24, textAlign: 'center', fontSize: 13, color: 'var(--text-3)' };
