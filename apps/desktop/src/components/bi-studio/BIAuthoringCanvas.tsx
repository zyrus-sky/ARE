/**
 * Authoring (F2): build charts from any dataset by dragging fields onto shelves. Every change runs the sheet on
 * the backend (/api/sheets/run); the chart shows exactly the rows that query returns. Sheets are saved per dataset,
 * can be pinned to dashboards, exported, or saved as a new derived dataset.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Code2, Copy, Database, Download, Filter as FilterIcon, FunctionSquare, Loader2, Pencil, Pin, Plus, Save,
  Share2, Trash2, X,
} from 'lucide-react';
import type {
  CalculatedField, ColumnInfo, DatasetInfo, Mark, QueryFilter, SheetResult, SheetSpec, ShelfField,
} from '../../../../../packages/types/src/dataset';
import { datasets as datasetsApi, queries, sheets as sheetsApi } from '../../lib/api';
import { useDatasetStore } from '../../stores/DatasetStore';
import { ChartView } from '../viz/ChartView';
import { PALETTES } from '../viz/chartFormat';
import { CalcFieldDialog } from '../authoring/CalcFieldDialog';
import { FilterEditor } from '../authoring/FilterEditor';
import { PinDialog } from '../authoring/PinDialog';
import { Shelf } from '../authoring/Shelf';
import { FIELD_MIME, readDrag, toShelfField, type DragField } from '../authoring/shelfFields';
import { BORDER, MUTED, btn, errorBox, input } from '../data-sources/styles';
import { DatasetPicker } from '../data-sources/DatasetPicker';
import { Dialog } from '../ui/Dialog';
import { PageHeader } from '../shell/PageHeader';

interface BIAuthoringCanvasProps {
  onBack: () => void;
  onSaveToCanvas?: (sheetMeta: { title: string; chartType: string; columns: string[]; rows: string[]; sheetId?: string; datasetId: string }) => void;
  initialSheetName?: string;
  initialChartType?: string;
  /** open this saved sheet (e.g. "Edit in Authoring" from a dashboard) */
  initialSheetId?: string;
}

const MARKS: { id: Mark; label: string }[] = [
  { id: 'auto', label: 'Automatic' }, { id: 'bar', label: 'Bar' }, { id: 'line', label: 'Line' }, { id: 'area', label: 'Area' },
  { id: 'scatter', label: 'Scatter' }, { id: 'pie', label: 'Pie / donut' }, { id: 'histogram', label: 'Histogram' },
  { id: 'box', label: 'Box plot' }, { id: 'heatmap', label: 'Heatmap' },
  { id: 'kpi', label: 'Number (KPI)' }, { id: 'table', label: 'Table' }, { id: 'map', label: 'Map' },
];
const LAST_DATASET = 'are.authoring.dataset';

function emptySheet(datasetId: string): SheetSpec {
  return { name: 'Untitled sheet', dataset_id: datasetId, columns: [], rows: [], filters: [], calculated: [], mark: 'auto', limit: 5000 };
}

function hasFields(s: SheetSpec) {
  return s.columns.length + s.rows.length > 0 || !!(s.color || s.size || s.label);
}

function toCsv(r: SheetResult): string {
  const cols = r.result.columns.map(c => c.name);
  const esc = (v: unknown) => { const s = v == null ? '' : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
  return [cols.map(esc).join(','), ...r.result.rows.map(row => cols.map(c => esc(row[c])).join(','))].join('\n');
}

export function BIAuthoringCanvas({ onSaveToCanvas, initialChartType, initialSheetId }: BIAuthoringCanvasProps) {
  const { datasets, loaded, refresh: refreshDatasets, upsert } = useDatasetStore();
  const [datasetId, setDatasetId] = useState<string>(() => { try { return localStorage.getItem(LAST_DATASET) ?? ''; } catch { return ''; } });
  const [info, setInfo] = useState<DatasetInfo | null>(null);
  const [saved, setSaved] = useState<SheetSpec[]>([]);
  const [sheet, setSheet] = useState<SheetSpec | null>(null);
  const [dirty, setDirty] = useState(false);
  const [result, setResult] = useState<SheetResult | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [calcRoles, setCalcRoles] = useState<Record<string, ColumnInfo['role']>>({});
  const [dialog, setDialog] = useState<null | { kind: 'calc'; editing?: CalculatedField } | { kind: 'filter'; field: string; index?: number } | { kind: 'pin' } | { kind: 'derive' }>(null);
  const [showSql, setShowSql] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [deriveName, setDeriveName] = useState('');
  const [fieldQuery, setFieldQuery] = useState('');
  const runSeq = useRef(0);
  const pendingSheet = useRef<SheetSpec | null>(null);
  const datasetIdRef = useRef(datasetId);
  datasetIdRef.current = datasetId;

  // A specific saved sheet was requested: switch to its dataset and open it
  useEffect(() => {
    if (!initialSheetId) return;
    sheetsApi.get(initialSheetId).then(s => {
      if (datasetIdRef.current === s.dataset_id) { setSheet(s); setDirty(false); return; }
      pendingSheet.current = s;
      setDatasetId(s.dataset_id);
    }).catch(e => setError((e as Error).message));
  }, [initialSheetId]);

  useEffect(() => { if (!loaded) refreshDatasets(); }, [loaded, refreshDatasets]);
  useEffect(() => {
    if (loaded && datasets.length && !datasets.some(d => d.id === datasetId)) setDatasetId(datasets[0].id);
  }, [loaded, datasets, datasetId]);

  // Dataset change: full info (with profile), its saved sheets, and a starting sheet
  useEffect(() => {
    if (!datasetId) return;
    try { localStorage.setItem(LAST_DATASET, datasetId); } catch { /* storage unavailable */ }
    let alive = true;
    setInfo(null); setResult(null); setError(null); setSheet(null);
    Promise.all([datasetsApi.get(datasetId), sheetsApi.list(datasetId)]).then(async ([d, list]) => {
      if (!alive) return;
      setInfo(d); setSaved(list);
      const wanted = pendingSheet.current?.dataset_id === datasetId ? pendingSheet.current : null;
      pendingSheet.current = null;
      const start = wanted ?? list[0] ?? { ...(await sheetsApi.suggest(datasetId)), mark: (initialChartType as Mark) || 'auto' };
      if (alive) { setSheet(start); setDirty(!wanted && !list[0]); }
    }).catch(e => alive && setError((e as Error).message));
    return () => { alive = false; };
  }, [datasetId, initialChartType]);

  // Roles (dimension/measure) of calculated fields, as the server types them
  useEffect(() => {
    if (!sheet || !info) return;
    sheet.calculated.forEach((c, i) => {
      if (c.name in calcRoles) return;
      queries.checkExpr(info.id, c.expr, sheet.calculated.slice(0, i))
        .then(r => setCalcRoles(m => ({ ...m, [c.name]: r.ok && r.role ? r.role : 'dimension' })))
        .catch(() => setCalcRoles(m => ({ ...m, [c.name]: 'dimension' })));
    });
  }, [sheet, info, calcRoles]);

  // Run the sheet whenever its definition changes (debounced)
  const specKey = sheet ? JSON.stringify({ ...sheet, name: '', id: '', created_at: '', updated_at: '' }) : '';
  useEffect(() => {
    if (!sheet || !hasFields(sheet)) { setResult(null); return; }
    const seq = ++runSeq.current;
    setRunning(true);
    const t = setTimeout(() => {
      sheetsApi.run(sheet).then(r => { if (seq === runSeq.current) { setResult(r); setError(null); } })
        .catch(e => { if (seq === runSeq.current) { setResult(null); setError((e as Error).message); } })
        .finally(() => { if (seq === runSeq.current) setRunning(false); });
    }, 250);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [specKey]);

  const update = useCallback((patch: Partial<SheetSpec>) => {
    setSheet(s => (s ? { ...s, ...patch } : s)); setDirty(true); setStatus(null);
  }, []);

  const types = useMemo(() => {
    const t: Record<string, string> = {};
    info?.columns.forEach(c => { t[c.name] = c.type; });
    return t;
  }, [info]);
  const isTemporal = useCallback((f: string) => /^(DATE|TIMESTAMP)/i.test(types[f] ?? ''), [types]);
  const isNumeric = useCallback((f: string) => {
    if (f in calcRoles) return calcRoles[f] === 'measure';
    return /^(TINYINT|SMALLINT|INTEGER|BIGINT|HUGEINT|U?(TINY|SMALL|BIG)?INT|FLOAT|DOUBLE|DECIMAL|REAL)/i.test(types[f] ?? '');
  }, [types, calcRoles]);

  const fields = useMemo(() => {
    const cols: { name: string; role: 'dimension' | 'measure'; calc: boolean; type: string }[] =
      (info?.columns ?? []).map(c => ({ name: c.name, role: c.role, calc: false, type: c.type.toLowerCase() }));
    sheet?.calculated.forEach(c => cols.push({ name: c.name, role: calcRoles[c.name] ?? 'dimension', calc: true, type: 'formula' }));
    const q = fieldQuery.trim().toLowerCase();
    return q ? cols.filter(c => c.name.toLowerCase().includes(q) || c.type.includes(q)) : cols;
  }, [info, sheet, calcRoles, fieldQuery]);

  const saveSheet = async (asCopy = false): Promise<SheetSpec | null> => {
    if (!sheet) return null;
    setError(null);
    try {
      const body = asCopy ? { ...sheet, id: undefined, name: `${sheet.name} (copy)` } : sheet;
      const s = await sheetsApi.save(body);
      setSheet(s); setDirty(false); setStatus('Saved');
      setSaved(list => [s, ...list.filter(x => x.id !== s.id)]);
      return s;
    } catch (e) { setError((e as Error).message); return null; }
  };

  const deleteSheet = async () => {
    if (!sheet?.id) { setSheet(emptySheet(datasetId)); setDirty(false); return; }
    if (!window.confirm(`Delete the sheet “${sheet.name}”?`)) return;
    try {
      await sheetsApi.remove(sheet.id);
      const rest = saved.filter(s => s.id !== sheet.id);
      setSaved(rest);
      setSheet(rest[0] ?? emptySheet(datasetId)); setDirty(false);
    } catch (e) { setError((e as Error).message); }
  };

  const newSheet = async () => {
    try { const s = await sheetsApi.suggest(datasetId); setSheet({ ...s, name: `Sheet ${saved.length + 1}` }); setDirty(true); }
    catch { setSheet(emptySheet(datasetId)); setDirty(true); }
  };

  const addField = (d: DragField) => {
    if (!sheet) return;
    const f = toShelfField(d);
    if (d.role === 'measure') update({ rows: [...sheet.rows, f] });
    else update({ columns: [...sheet.columns, f] });
  };

  const setSingle = (key: 'color' | 'size' | 'label') => (list: ShelfField[]) => update({ [key]: list[0] ?? null } as Partial<SheetSpec>);

  const exportCsv = () => {
    if (!result || !sheet) return;
    const blob = new Blob([toCsv(result)], { type: 'text/csv' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = `${sheet.name}.csv`; a.click();
    URL.revokeObjectURL(a.href);
  };

  const deriveDataset = async () => {
    if (!sheet || !deriveName.trim()) return;
    try {
      const d = await sheetsApi.saveAsDataset(sheet, deriveName.trim());
      upsert(d); setDialog(null); setStatus(`Saved as dataset “${d.name}” (${d.row_count.toLocaleString()} rows)`);
    } catch (e) { setError((e as Error).message); }
  };

  const showMe = useMemo(() => {
    if (!sheet) return new Set<Mark>();
    const axis = [...sheet.columns, ...sheet.rows];
    const dims = axis.filter(f => !f.agg).length, meas = axis.filter(f => f.agg).length;
    const ok = new Set<Mark>(['auto', 'table']);
    if (dims >= 1) { ok.add('bar'); if (meas >= 1) { ok.add('line'); ok.add('area'); } }
    if (dims === 1 && meas <= 1) ok.add('pie');
    if (sheet.columns.some(f => f.agg) && sheet.rows.some(f => f.agg)) ok.add('scatter');
    if (dims === 0 && meas >= 1) ok.add('kpi');
    if (axis.some(f => isNumeric(f.field))) { ok.add('histogram'); ok.add('box'); }
    if (sheet.columns.some(f => !f.agg) && sheet.rows.some(f => !f.agg)) ok.add('heatmap');
    if (info?.geo) ok.add('map');
    return ok;
  }, [sheet, info, isNumeric]);

  const filterKind = (f: string): 'text' | 'number' | 'date' => (isTemporal(f) ? 'date' : isNumeric(f) ? 'number' : 'text');

  if (loaded && !datasets.length) {
    return (
      <Frame>
        <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', color: MUTED, fontSize: 13 }}>
          Add a dataset on the Data page to start building charts.
        </div>
      </Frame>
    );
  }

  return (
    <Frame context={sheet ? `${sheet.name}${dirty ? ' · unsaved changes' : ''}` : undefined} right={sheet && (
      <>
        {status && <span style={{ fontSize: 12, color: 'var(--success)' }}>{status}</span>}
        <button style={btn('primary', !dirty)} disabled={!dirty} onClick={() => saveSheet()} title="Save this sheet"><Save size={13} /> Save</button>
        <button style={{ ...btn(), width: 28, padding: 0 }} onClick={() => saveSheet(true)} title="Save as a new sheet" aria-label="Save as a new sheet"><Copy size={13} /></button>
        <button style={btn('ghost', !result)} disabled={!result} onClick={async () => { const s = dirty || !sheet.id ? await saveSheet() : sheet; if (s?.id) setDialog({ kind: 'pin' }); }}><Pin size={13} /> Pin to dashboard</button>
        <button style={btn('ghost', !result)} disabled={!result} onClick={() => { setDeriveName(`${sheet.name}`); setDialog({ kind: 'derive' }); }} title="Save the full result as a new dataset"><Database size={13} /> Save as dataset</button>
        <button style={btn('ghost', !result)} disabled={!result} onClick={exportCsv} title="Download the result as CSV"><Download size={13} /></button>
        {onSaveToCanvas && (
          <button style={btn('ghost', !result)} disabled={!result} onClick={async () => {
            const s = dirty || !sheet.id ? await saveSheet() : sheet;
            if (s) onSaveToCanvas({ title: s.name, chartType: result?.mark ?? s.mark, columns: s.columns.map(f => f.field), rows: s.rows.map(f => f.field), sheetId: s.id, datasetId: s.dataset_id });
          }}><Share2 size={13} /> To canvas</button>
        )}
      </>
    )}>
      <div style={{ flex: 1, minHeight: 0, display: 'grid', gridTemplateColumns: '240px 1fr' }}>
        {/* Fields */}
        <div style={{ borderRight: `1px solid ${BORDER}`, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
          <div style={{ padding: 10, borderBottom: `1px solid ${BORDER}` }}>
            <DatasetPicker name="biauthoringcanvas-datasetid" datasets={datasets} value={datasetId} width="100%" align="left" onChange={setDatasetId} />
            <input name="biauthoringcanvas-field-search" style={{ ...input, marginTop: 6 }} value={fieldQuery} onChange={e => setFieldQuery(e.target.value)}
              placeholder="Search fields" aria-label="Search fields" />
          </div>
          <div style={{ flex: 1, overflowY: 'auto', padding: '6px 0' }}>
            {(['dimension', 'measure'] as const).map(role => (
              <div key={role}>
                <div style={{ fontSize: 11, fontWeight: 600, color: MUTED, textTransform: 'uppercase', letterSpacing: '0.06em', padding: '8px 12px 4px' }}>
                  {role === 'dimension' ? 'Dimensions' : 'Measures'}
                </div>
                {fields.filter(f => f.role === role).map(f => (
                  <div key={f.name} draggable
                    onDragStart={e => e.dataTransfer.setData(FIELD_MIME, JSON.stringify({ field: f.name, role: f.role, temporal: isTemporal(f.name) } satisfies DragField))}
                    style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '4px 12px', fontSize: 12, cursor: 'grab', color: role === 'dimension' ? 'var(--accent)' : 'var(--success)' }}
                    title="Drag onto a shelf, or click to add">
                    <span onClick={() => addField({ field: f.name, role: f.role, temporal: isTemporal(f.name) })} style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {f.name}
                    </span>
                    <span style={{ color: 'var(--text-3)', fontSize: 11, whiteSpace: 'nowrap' }}>{f.type}</span>
                    {f.calc && <span role="button" title="Edit formula" onClick={() => setDialog({ kind: 'calc', editing: sheet?.calculated.find(c => c.name === f.name) })} style={{ opacity: 0.6 }}><Pencil size={11} /></span>}
                    <span role="button" title="Filter on this field" onClick={() => setDialog({ kind: 'filter', field: f.name })} style={{ opacity: 0.6 }}><FilterIcon size={11} /></span>
                  </div>
                ))}
              </div>
            ))}
          </div>
          <div style={{ padding: 10, borderTop: `1px solid ${BORDER}` }}>
            <button style={{ ...btn(), width: '100%', justifyContent: 'center' }} disabled={!info} onClick={() => setDialog({ kind: 'calc' })}>
              <FunctionSquare size={13} /> Calculated field
            </button>
          </div>
        </div>

        {/* Sheet */}
        <div style={{ display: 'flex', flexDirection: 'column', minWidth: 0, minHeight: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 4, padding: '6px 12px', borderBottom: `1px solid ${BORDER}`, overflowX: 'auto' }}>
            {saved.map(s => (
              <button key={s.id} onClick={() => { setSheet(s); setDirty(false); setStatus(null); }}
                style={{ ...btn(), padding: '4px 10px', ...(sheet?.id === s.id ? { color: 'var(--accent)', border: '1px solid color-mix(in srgb, var(--accent) 40%, transparent)' } : {}) }}>{s.name}</button>
            ))}
            {sheet && !sheet.id && <span style={{ ...btn(), padding: '4px 10px', color: 'var(--warning)', border: '1px solid color-mix(in srgb, var(--warning) 40%, transparent)' }}>{sheet.name} (unsaved)</span>}
            <button style={{ ...btn(), padding: '4px 8px' }} onClick={newSheet} title="New sheet"><Plus size={13} /></button>
          </div>
          {sheet && (
            <div style={{ padding: '10px 12px', display: 'grid', gap: 6, borderBottom: `1px solid ${BORDER}` }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                {renaming ? (
                  <input name="biauthoringcanvas-name" style={{ ...input, width: 260 }} autoFocus value={sheet.name} onChange={e => update({ name: e.target.value })}
                    onBlur={() => setRenaming(false)} onKeyDown={e => e.key === 'Enter' && setRenaming(false)} />
                ) : (
                  <button onClick={() => setRenaming(true)} style={{ background: 'none', border: 'none', color: 'var(--text)', fontSize: 15, fontWeight: 600, cursor: 'text', padding: 0 }} title="Rename">{sheet.name}</button>
                )}
                {dirty && <span style={{ fontSize: 11, color: 'var(--warning)' }}>● unsaved</span>}
                <span style={{ marginLeft: 'auto', display: 'flex', gap: 6, alignItems: 'center' }}>
                  <select name="biauthoringcanvas-mark" style={{ ...input, width: 140 }} value={sheet.mark} onChange={e => update({ mark: e.target.value as Mark })} title="Chart type">
                    {MARKS.map(m => <option key={m.id} value={m.id}>{m.label}{m.id !== 'auto' && !showMe.has(m.id) ? ' (needs other fields)' : ''}</option>)}
                  </select>
                  <select name="biauthoringcanvas-field" style={{ ...input, width: 110 }} value={sheet.palette ?? 'vivid'} onChange={e => update({ palette: e.target.value })} title="Colours">
                    {Object.keys(PALETTES).map(p => <option key={p} value={p}>{p}</option>)}
                  </select>
                  <button style={{ ...btn('danger'), padding: '5px 8px' }} onClick={deleteSheet} title="Delete sheet"><Trash2 size={13} /></button>
                </span>
              </div>
              <Shelf title="Columns" fields={sheet.columns} isTemporal={isTemporal} isNumeric={isNumeric} onChange={c => update({ columns: c })} />
              <Shelf title="Rows" fields={sheet.rows} isTemporal={isTemporal} isNumeric={isNumeric} onChange={r => update({ rows: r })} />
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 6 }}>
                <Shelf title="Color" single fields={sheet.color ? [sheet.color] : []} isTemporal={isTemporal} isNumeric={isNumeric} onChange={setSingle('color')} />
                <Shelf title="Size" single fields={sheet.size ? [sheet.size] : []} isTemporal={isTemporal} isNumeric={isNumeric} onChange={setSingle('size')} />
                <Shelf title="Label" single fields={sheet.label ? [sheet.label] : []} isTemporal={isTemporal} isNumeric={isNumeric} onChange={setSingle('label')} />
              </div>
              <div onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); const d = readDrag(e); if (d) setDialog({ kind: 'filter', field: d.field }); }}
                style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', minHeight: 28, padding: '3px 8px', borderRadius: 'var(--radius-panel)', border: '1px dashed var(--line-strong)' }}>
                <span style={{ fontSize: 12, fontWeight: 600, color: MUTED, width: 62 }}>Filters</span>
                {sheet.filters.length === 0 && <span style={{ fontSize: 12, color: 'var(--text-3)' }}>drop a field to filter</span>}
                {sheet.filters.map((f, i) => (
                  <span key={i} style={{ display: 'inline-flex', alignItems: 'center', gap: 4, padding: '2px 8px', borderRadius: 'var(--radius-panel)', fontSize: 12, background: 'color-mix(in srgb, var(--viz-5) 12%, transparent)', border: '1px solid color-mix(in srgb, var(--viz-5) 33%, transparent)', color: 'var(--viz-5)', cursor: 'pointer' }}
                    onClick={() => setDialog({ kind: 'filter', field: f.field, index: i })}>
                    {describeFilter(f)}
                    <span role="button" onClick={e => { e.stopPropagation(); update({ filters: sheet.filters.filter((_, j) => j !== i) }); }}><X size={10} /></span>
                  </span>
                ))}
                {result && (
                  <span style={{ marginLeft: 'auto', display: 'flex', gap: 6, alignItems: 'center' }}>
                    <select name="biauthoringcanvas-field-2" style={{ ...input, width: 180, padding: '3px 6px' }} value={sheet.sort ? `${sheet.sort.field}|${sheet.sort.desc ? 'd' : 'a'}` : ''}
                      onChange={e => { const [f, d] = e.target.value.split('|'); update({ sort: f ? { field: f, desc: d === 'd' } : null }); }} title="Sort">
                      <option value="">Default order</option>
                      {result.result.columns.flatMap(c => [<option key={`${c.name}a`} value={`${c.name}|a`}>{c.name} ↑</option>, <option key={`${c.name}d`} value={`${c.name}|d`}>{c.name} ↓</option>])}
                    </select>
                  </span>
                )}
              </div>
            </div>
          )}
          <div style={{ flex: 1, minHeight: 0, padding: 12, display: 'flex', flexDirection: 'column' }}>
            {error && <div style={{ ...errorBox, marginBottom: 8 }}>{error}</div>}
            {!sheet ? <Centered><Loader2 size={16} className="spin" /></Centered>
              : !hasFields(sheet) ? <Centered>Drag fields onto Columns and Rows — or click a field to add it.</Centered>
                : !result ? <Centered>{running ? <><Loader2 size={14} className="spin" /> Running…</> : null}</Centered>
                  : <div style={{ flex: 1, minHeight: 0, opacity: running ? 0.6 : 1 }}><ChartView sheet={result} palette={sheet.palette} /></div>}
            {result && (
              <div style={{ display: 'flex', gap: 10, alignItems: 'center', fontSize: 12, color: MUTED, marginTop: 6 }}>
                <span>{result.mark}{sheet?.mark === 'auto' ? ' (automatic)' : ''} · {result.result.rows.length.toLocaleString()} rows{result.result.total != null ? ` of ${result.result.total.toLocaleString()}` : ''} · {result.result.elapsed_ms} ms</span>
                {result.notes.map(n => <span key={n} style={{ color: 'var(--warning)' }}>{n}</span>)}
                <button style={{ ...btn(), padding: '2px 8px', marginLeft: 'auto' }} onClick={() => setShowSql(s => !s)}><Code2 size={12} /> SQL</button>
              </div>
            )}
            {showSql && result && <pre style={{ fontSize: 12, color: 'var(--text-2)', background: 'var(--surface)', border: `1px solid ${BORDER}`, borderRadius: 'var(--radius-panel)', padding: 8, whiteSpace: 'pre-wrap', maxHeight: 140, overflow: 'auto', marginTop: 6 }}>{result.result.sql}</pre>}
          </div>
        </div>
      </div>

      {dialog?.kind === 'calc' && info && sheet && (
        <CalcFieldDialog datasetId={info.id} columns={info.columns} existing={sheet.calculated} editing={dialog.editing}
          onClose={() => setDialog(null)}
          onSave={f => {
            const calc = dialog.editing ? sheet.calculated.map(c => (c.name === dialog.editing!.name ? f : c)) : [...sheet.calculated, f];
            setCalcRoles(m => { const n = { ...m }; delete n[f.name]; if (dialog.editing) delete n[dialog.editing.name]; return n; });
            update({ calculated: calc }); setDialog(null);
          }} />
      )}
      {dialog?.kind === 'filter' && info && sheet && (
        <FilterEditor datasetId={info.id} field={dialog.field} kind={filterKind(dialog.field)} calculated={sheet.calculated}
          initial={dialog.index !== undefined ? sheet.filters[dialog.index] : undefined} onClose={() => setDialog(null)}
          onSave={f => {
            const filters = dialog.index !== undefined ? sheet.filters.map((x, j) => (j === dialog.index ? f : x)) : [...sheet.filters, f];
            update({ filters }); setDialog(null);
          }} />
      )}
      {dialog?.kind === 'pin' && sheet?.id && (
        <PinDialog sheetId={sheet.id} title={sheet.name} onClose={() => setDialog(null)}
          onDone={d => { setDialog(null); setStatus(`Pinned to “${d.name}”`); }} />
      )}
      {dialog?.kind === 'derive' && sheet && (
        <Dialog title="Save the full result as a dataset" onClose={() => setDialog(null)} width={380}
          footer={<>
            <button style={btn()} onClick={() => setDialog(null)}>Cancel</button>
            <button style={btn('primary', !deriveName.trim())} disabled={!deriveName.trim()} onClick={deriveDataset}>Save dataset</button>
          </>}>
          <input name="biauthoringcanvas-dataset-name" style={input} value={deriveName} onChange={e => setDeriveName(e.target.value)} placeholder="Dataset name" autoFocus />
          <div style={{ fontSize: 12, color: MUTED, marginTop: 6 }}>All matching rows are written (no row limit). The new dataset appears on the Data page as “derived”.</div>
        </Dialog>
      )}
    </Frame>
  );
}

function describeFilter(f: QueryFilter): string {
  const v = f.value;
  switch (f.op) {
    case 'in': return `${f.field}: ${(v as unknown[]).slice(0, 3).join(', ')}${(v as unknown[]).length > 3 ? '…' : ''}`;
    case 'not_in': return `${f.field} ≠ ${(v as unknown[]).slice(0, 3).join(', ')}${(v as unknown[]).length > 3 ? '…' : ''}`;
    case 'between': return `${f.field} ${String((v as unknown[])[0])}–${String((v as unknown[])[1])}`;
    case 'contains': return `${f.field} ∋ “${String(v)}”`;
    case 'is_null': return `${f.field} empty`;
    case 'not_null': return `${f.field} not empty`;
    default: return `${f.field} ${({ eq: '=', ne: '≠', lt: '<', le: '≤', gt: '>', ge: '≥' } as Record<string, string>)[f.op] ?? f.op} ${String(v)}`;
  }
}

function Centered({ children }: { children: React.ReactNode }) {
  return <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6, color: MUTED, fontSize: 13 }}>{children}</div>;
}

function Frame({ context, right, children }: { context?: React.ReactNode; right?: React.ReactNode; children: React.ReactNode }) {
  return (
    <div style={{ height: '100%', display: 'flex', flexDirection: 'column', background: 'var(--bg)', color: 'var(--text)' }}>
      <PageHeader title="Authoring" context={context ?? 'Build a chart or table from a dataset, then save it as a sheet'} actions={right} />
      {children}
    </div>
  );
}

export default BIAuthoringCanvas;
