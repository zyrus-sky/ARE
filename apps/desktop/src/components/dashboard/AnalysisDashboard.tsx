/**
 * Dashboards (F2): saved, named boards of widgets. A sheet widget re-runs its saved sheet on every refresh, with the
 * dashboard's filters applied to every widget whose dataset has that field. Text widgets hold notes.
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { FileText, Filter as FilterIcon, LayoutDashboard, Loader2, Pencil, Plus, Printer, RefreshCw, Save, Trash2, X } from 'lucide-react';
import type { DashboardSpec, DashboardWidget, DatasetInfo, QueryFilter, SheetSpec } from '../../../../../packages/types/src/dataset';
import { dashboards as dashApi, datasets as datasetsApi, sheets as sheetsApi } from '../../lib/api';
import { useDatasetStore } from '../../stores/DatasetStore';
import { FilterEditor } from '../authoring/FilterEditor';
import { BORDER, MUTED, btn, errorBox, input } from '../data-sources/styles';
import { WidgetCard } from './WidgetCard';

const ROW_PX = 64;
const newId = () => crypto.randomUUID().replace(/-/g, '').slice(0, 12);

/** Remove overlaps: walk widgets top-to-bottom and push each one below anything it collides with. */
export function compact(widgets: DashboardWidget[]): DashboardWidget[] {
  const placed: DashboardWidget[] = [];
  const order = [...widgets].sort((a, b) => a.y - b.y || a.x - b.x);
  for (const w of order) {
    let y = 0;
    const overlaps = (yy: number) => placed.some(p => p.x < w.x + w.w && w.x < p.x + p.w && p.y < yy + w.h && yy < p.y + p.h);
    while (overlaps(y)) y++;
    placed.push({ ...w, y });
  }
  return placed;
}

interface Props { onOpenSheet?: (sheetId: string) => void; initialDashboardId?: string }

export function AnalysisDashboard({ onOpenSheet, initialDashboardId }: Props) {
  const { datasets, loaded, refresh: refreshDatasets } = useDatasetStore();
  const [list, setList] = useState<DashboardSpec[] | null>(null);
  const [current, setCurrent] = useState<DashboardSpec | null>(null);
  const [dirty, setDirty] = useState(false);
  const [editing, setEditing] = useState(false);
  const [sheets, setSheets] = useState<SheetSpec[]>([]);
  const [refreshKey, setRefreshKey] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [filterPick, setFilterPick] = useState<{ field: string; datasetId: string; kind: 'text' | 'number' | 'date'; index?: number } | null>(null);
  const [fieldMenu, setFieldMenu] = useState(false);
  const [infos, setInfos] = useState<Record<string, DatasetInfo>>({});

  useEffect(() => { if (!loaded) refreshDatasets(); }, [loaded, refreshDatasets]);
  const loadAll = useCallback(async () => {
    try {
      const [ds, sh] = await Promise.all([dashApi.list(), sheetsApi.list()]);
      setList(ds); setSheets(sh);
      setCurrent(c => (c ? ds.find(d => d.id === c.id) ?? ds[0] ?? null : ds.find(d => d.id === initialDashboardId) ?? ds[0] ?? null));
      setDirty(false);
    } catch (e) { setError((e as Error).message); setList([]); }
  }, [initialDashboardId]);
  useEffect(() => { loadAll(); }, [loadAll]);

  const sheetById = useMemo(() => Object.fromEntries(sheets.map(s => [s.id!, s])), [sheets]);
  const usedDatasets = useMemo(() => [...new Set((current?.widgets ?? []).map(w => sheetById[w.sheet_id ?? '']?.dataset_id).filter(Boolean) as string[])], [current, sheetById]);

  // Column info for the datasets on this dashboard (for the dashboard-filter field picker)
  useEffect(() => {
    usedDatasets.filter(id => !infos[id]).forEach(id => datasetsApi.get(id).then(d => setInfos(m => ({ ...m, [id]: d }))).catch(() => undefined));
  }, [usedDatasets, infos]);

  const change = (d: DashboardSpec) => { setCurrent(d); setDirty(true); };
  const setWidgets = (widgets: DashboardWidget[]) => current && change({ ...current, widgets: compact(widgets) });

  const save = async () => {
    if (!current) return;
    try {
      const s = await dashApi.save(current);
      setCurrent(s); setDirty(false); setEditing(false);
      setList(l => [s, ...(l ?? []).filter(x => x.id !== s.id)]);
    } catch (e) { setError((e as Error).message); }
  };

  const create = async () => {
    const name = window.prompt('Name of the new dashboard', 'New dashboard');
    if (!name?.trim()) return;
    try {
      const s = await dashApi.save({ name: name.trim(), widgets: [], filters: [] });
      setList(l => [s, ...(l ?? [])]); setCurrent(s); setDirty(false); setEditing(true);
    } catch (e) { setError((e as Error).message); }
  };

  const remove = async () => {
    if (!current?.id || !window.confirm(`Delete the dashboard “${current.name}”? Its sheets are kept.`)) return;
    try {
      await dashApi.remove(current.id);
      const rest = (list ?? []).filter(d => d.id !== current.id);
      setList(rest); setCurrent(rest[0] ?? null); setDirty(false);
    } catch (e) { setError((e as Error).message); }
  };

  const select = (d: DashboardSpec) => {
    if (dirty && !window.confirm('Discard unsaved changes to this dashboard?')) return;
    setCurrent(d); setDirty(false); setEditing(false);
  };

  const moveWidget = (id: string, dir: 'up' | 'down') => {
    if (!current) return;
    const sorted = [...current.widgets].sort((a, b) => a.y - b.y || a.x - b.x);
    const i = sorted.findIndex(w => w.id === id);
    const j = dir === 'up' ? i - 1 : i + 1;
    if (j < 0 || j >= sorted.length) return;
    const a = sorted[i], b = sorted[j];
    setWidgets(current.widgets.map(w => (w.id === a.id ? { ...w, y: b.y, x: b.x } : w.id === b.id ? { ...w, y: a.y, x: a.x } : w)));
  };

  const addWidgets = (picked: SheetSpec[], text: boolean) => {
    if (!current) return;
    const bottom = current.widgets.reduce((m, w) => Math.max(m, w.y + w.h), 0);
    const added: DashboardWidget[] = picked.map((s, i) => ({ id: newId(), kind: 'sheet', sheet_id: s.id!, title: s.name, x: (i % 2) * 6, y: bottom + Math.floor(i / 2) * 5, w: 6, h: 5 }));
    if (text) added.push({ id: newId(), kind: 'text', text: '# Notes\n- ', x: 0, y: bottom + Math.ceil(picked.length / 2) * 5, w: 12, h: 2 });
    setWidgets([...current.widgets, ...added]);
    setAdding(false);
  };

  const fieldsForFilters = useMemo(() => {
    const out: { field: string; datasetId: string; kind: 'text' | 'number' | 'date' }[] = [];
    const seen = new Set<string>();
    usedDatasets.forEach(id => infos[id]?.columns.forEach(c => {
      if (seen.has(c.name)) return;
      seen.add(c.name);
      out.push({ field: c.name, datasetId: id, kind: /^(DATE|TIMESTAMP)/i.test(c.type) ? 'date' : c.role === 'measure' ? 'number' : 'text' });
    }));
    return out;
  }, [usedDatasets, infos]);

  return (
    <div className="dash-root" style={{ height: '100%', display: 'grid', gridTemplateColumns: '220px 1fr', background: '#07090e', color: '#fff' }}>
      <style>{`@media print { .no-print, .dash-sidebar { display: none !important; } .dash-root { display: block !important; } .dash-widget { break-inside: avoid; } }`}</style>
      <div className="dash-sidebar" style={{ borderRight: `1px solid ${BORDER}`, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '14px 12px', borderBottom: `1px solid ${BORDER}` }}>
          <LayoutDashboard size={16} color="#60a5fa" />
          <div style={{ fontSize: 15, fontWeight: 800, flex: 1 }}>Dashboards</div>
          <button style={{ ...btn(), padding: 5 }} onClick={create} title="New dashboard"><Plus size={13} /></button>
        </div>
        <div style={{ flex: 1, overflowY: 'auto' }}>
          {list === null && <div style={{ padding: 12, fontSize: 12, color: MUTED }}><Loader2 size={12} className="spin" /> Loading…</div>}
          {list?.length === 0 && <div style={{ padding: 12, fontSize: 12, color: MUTED, lineHeight: 1.5 }}>No dashboards yet. Create one here, or pin a chart from Authoring.</div>}
          {list?.map(d => (
            <button key={d.id} onClick={() => select(d)}
              style={{ display: 'block', width: '100%', textAlign: 'left', padding: '9px 12px', border: 'none', cursor: 'pointer', borderLeft: `2px solid ${current?.id === d.id ? '#60a5fa' : 'transparent'}`,
                background: current?.id === d.id ? 'rgba(96,165,250,0.08)' : 'transparent', color: '#fff' }}>
              <div style={{ fontSize: 12.5, fontWeight: 600 }}>{d.name}</div>
              <div style={{ fontSize: 10.5, color: MUTED }}>{d.widgets.length} widget{d.widgets.length === 1 ? '' : 's'}</div>
            </button>
          ))}
        </div>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', minWidth: 0, minHeight: 0 }}>
        {!current ? (
          <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', color: MUTED, fontSize: 13 }}>
            {list ? 'Create a dashboard to get started.' : ''}
          </div>
        ) : (
          <>
            <div className="no-print" style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '10px 16px', borderBottom: `1px solid ${BORDER}`, flexWrap: 'wrap' }}>
              {editing ? (
                <input style={{ ...input, width: 260, fontWeight: 700 }} value={current.name} onChange={e => change({ ...current, name: e.target.value })} />
              ) : <div style={{ fontSize: 16, fontWeight: 800 }}>{current.name}</div>}
              {dirty && <span style={{ fontSize: 10, color: '#fbbf24' }}>● unsaved</span>}
              <span style={{ marginLeft: 'auto', display: 'flex', gap: 6 }}>
                <button style={btn()} onClick={() => setRefreshKey(k => k + 1)} title="Re-run every widget"><RefreshCw size={13} /> Refresh</button>
                <button style={btn()} onClick={() => setAdding(true)}><Plus size={13} /> Add widget</button>
                <button style={{ ...btn(), ...(editing ? { color: '#38bdf8', border: '1px solid #38bdf866' } : {}) }} onClick={() => setEditing(e => !e)}><Pencil size={13} /> {editing ? 'Done editing' : 'Edit layout'}</button>
                <button style={btn('primary', !dirty)} disabled={!dirty} onClick={save}><Save size={13} /> Save</button>
                <button style={btn()} onClick={() => window.print()} title="Print or save as PDF"><Printer size={13} /></button>
                <button style={btn('danger')} onClick={remove} title="Delete dashboard"><Trash2 size={13} /></button>
              </span>
            </div>
            <div className="no-print" style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '6px 16px', borderBottom: `1px solid ${BORDER}`, flexWrap: 'wrap', minHeight: 36 }}>
              <span style={{ fontSize: 11, fontWeight: 700, color: MUTED }}><FilterIcon size={11} /> Filters</span>
              {current.filters.map((f, i) => (
                <span key={i} style={{ display: 'inline-flex', alignItems: 'center', gap: 4, padding: '2px 8px', borderRadius: 12, fontSize: 11, background: '#f472b61f', border: '1px solid #f472b655', color: '#f472b6' }}>
                  {f.field} {f.op === 'in' ? `= ${(f.value as unknown[]).slice(0, 3).join(', ')}` : f.op === 'between' ? `${(f.value as unknown[])[0]}–${(f.value as unknown[])[1]}` : `${f.op} ${f.value ?? ''}`}
                  <span role="button" onClick={() => change({ ...current, filters: current.filters.filter((_, j) => j !== i) })}><X size={10} /></span>
                </span>
              ))}
              <span style={{ position: 'relative' }}>
                <button style={{ ...btn(), padding: '2px 8px', fontSize: 11 }} disabled={!fieldsForFilters.length} onClick={() => setFieldMenu(o => !o)}
                  title={fieldsForFilters.length ? 'Filter every widget that has this field' : 'Add sheet widgets first'}>+ Add filter</button>
                {fieldMenu && (
                  <div onMouseLeave={() => setFieldMenu(false)} style={{ position: 'absolute', top: '110%', left: 0, zIndex: 30, background: '#0d1220', border: `1px solid ${BORDER}`, borderRadius: 8, padding: 4, maxHeight: 280, overflowY: 'auto', minWidth: 200 }}>
                    {fieldsForFilters.map(f => (
                      <button key={f.field} onClick={() => { setFieldMenu(false); setFilterPick(f); }}
                        style={{ display: 'block', width: '100%', textAlign: 'left', padding: '5px 8px', fontSize: 12, border: 'none', background: 'transparent', color: '#fff', cursor: 'pointer' }}>{f.field}</button>
                    ))}
                  </div>
                )}
              </span>
            </div>
            {error && <div style={{ ...errorBox, margin: '8px 16px 0' }}>{error}</div>}
            <div style={{ flex: 1, overflow: 'auto', padding: 16 }}>
              {current.widgets.length === 0 ? (
                <div style={{ textAlign: 'center', color: MUTED, fontSize: 13, marginTop: 60 }}>
                  This dashboard is empty. <b style={{ color: '#fff' }}>Add widget</b> to place saved sheets or notes, or pin a chart from Authoring.
                </div>
              ) : (
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(12, 1fr)', gridAutoRows: `${ROW_PX}px`, gap: 12 }}>
                  {current.widgets.map(w => (
                    <WidgetCard key={w.id} widget={w} sheet={w.sheet_id ? sheetById[w.sheet_id] : undefined} filters={current.filters} refreshKey={refreshKey}
                      editing={editing} onOpenSheet={onOpenSheet}
                      onChange={nw => setWidgets(current.widgets.map(x => (x.id === w.id ? nw : x)))}
                      onRemove={() => setWidgets(current.widgets.filter(x => x.id !== w.id))}
                      onMove={dir => moveWidget(w.id, dir)} />
                  ))}
                </div>
              )}
            </div>
          </>
        )}
      </div>

      {adding && current && <AddWidgetDialog sheets={sheets} datasets={datasets} onClose={() => setAdding(false)} onAdd={addWidgets} />}
      {filterPick && current && (
        <FilterEditor datasetId={filterPick.datasetId} field={filterPick.field} kind={filterPick.kind} calculated={[]} onClose={() => setFilterPick(null)}
          onSave={(f: QueryFilter) => { change({ ...current, filters: [...current.filters, f] }); setFilterPick(null); }} />
      )}
    </div>
  );
}

function AddWidgetDialog({ sheets, datasets, onClose, onAdd }: { sheets: SheetSpec[]; datasets: DatasetInfo[]; onClose: () => void; onAdd: (s: SheetSpec[], text: boolean) => void }) {
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [text, setText] = useState(false);
  const dsName = (id: string) => datasets.find(d => d.id === id)?.name ?? 'missing dataset';
  return (
    <div style={{ position: 'fixed', inset: 0, zIndex: 1000, background: 'rgba(0,0,0,0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
      onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}>
      <div style={{ width: 460, maxHeight: '80vh', display: 'flex', flexDirection: 'column', background: '#0b0f19', border: `1px solid ${BORDER}`, borderRadius: 12, padding: 16, color: '#fff' }}>
        <div style={{ fontSize: 14, fontWeight: 800, marginBottom: 10 }}>Add widgets</div>
        <div style={{ flex: 1, overflowY: 'auto', border: `1px solid ${BORDER}`, borderRadius: 8 }}>
          {sheets.length === 0 && <div style={{ padding: 12, fontSize: 12, color: MUTED }}>No saved sheets yet. Build and save one in Authoring.</div>}
          {sheets.map(s => (
            <label key={s.id} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '7px 10px', fontSize: 12.5, cursor: 'pointer', borderBottom: '1px solid rgba(255,255,255,0.04)' }}>
              <input type="checkbox" checked={picked.has(s.id!)} onChange={() => setPicked(p => { const n = new Set(p); if (n.has(s.id!)) n.delete(s.id!); else n.add(s.id!); return n; })} />
              <span style={{ flex: 1 }}>{s.name}</span>
              <span style={{ fontSize: 11, color: MUTED }}>{dsName(s.dataset_id)}</span>
            </label>
          ))}
        </div>
        <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5, marginTop: 10, cursor: 'pointer' }}>
          <input type="checkbox" checked={text} onChange={e => setText(e.target.checked)} /> <FileText size={13} /> A text note
        </label>
        <div style={{ display: 'flex', gap: 8, marginTop: 14, justifyContent: 'flex-end' }}>
          <button style={btn()} onClick={onClose}>Cancel</button>
          <button style={btn('primary', !picked.size && !text)} disabled={!picked.size && !text}
            onClick={() => onAdd(sheets.filter(s => picked.has(s.id!)), text)}>Add</button>
        </div>
      </div>
    </div>
  );
}
