/** Making research objects: by hand, from a dataset's rows, from a Library paper, or from an uploaded folder. */
import { useEffect, useMemo, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { api } from '../../lib/api';
import { useDatasetStore } from '../../stores/DatasetStore';
import { DatasetPicker } from '../data-sources/DatasetPicker';
import { FolderUpload } from '../data-sources/FolderUpload';
import { btn, errorBox, input, label as labelStyle } from '../data-sources/styles';
import { Dialog } from '../ui/Dialog';
import { FILE_TYPES, PLAIN_TYPES, objectsApi, parseValue, type ObjTypeDef, type ResearchObj } from './objectsApi';

type Done = (made: ResearchObj[]) => void;

function Shell({ title, context, busy, ready, onClose, onGo, children }: {
  title: string; context: string; busy: boolean; ready: boolean; onClose: () => void; onGo: () => void; children: React.ReactNode;
}) {
  return (
    <Dialog title={title} context={context} width={540} onClose={onClose} busy={busy}
      footer={<>
        <button style={btn('ghost', busy)} disabled={busy} onClick={onClose}>Cancel</button>
        <button style={btn('primary', busy || !ready)} disabled={busy || !ready} onClick={onGo}>{busy && <Loader2 size={13} className="spin" />} Make</button>
      </>}>
      <div style={{ display: 'grid', gap: 12 }}>{children}</div>
    </Dialog>
  );
}

function TypeSelect({ types, value, onChange, name }: { types: ObjTypeDef[]; value: string; onChange: (v: string) => void; name: string }) {
  return (
    <label style={{ display: 'grid', gap: 4 }}>
      <span style={labelStyle}>Type</span>
      <select name={name} style={input} value={value} onChange={e => onChange(e.target.value)}>
        {types.map(t => <option key={t.name} value={t.name}>{t.label}</option>)}
      </select>
    </label>
  );
}

const run = async (setBusy: (b: boolean) => void, setError: (e: string | null) => void, fn: () => Promise<void>) => {
  setBusy(true); setError(null);
  try { await fn(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
};

export function NewObjectDialog({ types, onClose, onDone }: { types: ObjTypeDef[]; onClose: () => void; onDone: Done }) {
  const [type, setType] = useState(types[0]?.name ?? 'Site');
  const [name, setName] = useState('');
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const def = types.find(t => t.name === type);
  const plain = (def?.properties ?? []).filter(p => PLAIN_TYPES.includes(p.type));
  return (
    <Shell title="New object" context="Something you study: a site, a facility, a scan, an organisation…" busy={busy} ready={!!name.trim()}
      onClose={onClose} onGo={() => run(setBusy, setError, async () => {
        const props = Object.fromEntries(Object.entries(values).filter(([, v]) => v.trim()).map(([k, v]) => [k, parseValue(v)]));
        onDone([await objectsApi.create(type, name, props)]);
      })}>
      <TypeSelect types={types} value={type} onChange={t => { setType(t); setValues({}); }} name="newobject-type" />
      <label style={{ display: 'grid', gap: 4 }}>
        <span style={labelStyle}>Name</span>
        <input name="newobject-name" style={input} value={name} onChange={e => setName(e.target.value)} autoFocus />
      </label>
      {plain.map(p => (
        <label key={p.name} style={{ display: 'grid', gap: 4 }}>
          <span style={labelStyle}>{p.name}{p.doc ? ` (${p.doc})` : ''}</span>
          <input name={`newobject-${p.name}`} style={input} value={values[p.name] ?? ''} type={p.type === 'date' ? 'date' : 'text'}
            onChange={e => setValues(v => ({ ...v, [p.name]: e.target.value }))} />
        </label>
      ))}
      {(def?.properties ?? []).some(p => !PLAIN_TYPES.includes(p.type)) && (
        <div style={{ fontSize: 12, color: 'var(--text-3)' }}>Data such as scans, images or outlines is added from an uploaded folder (From data → An uploaded folder).</div>
      )}
      {error && <div style={errorBox}>{error}</div>}
    </Shell>
  );
}

/** "all", or row numbers and ranges as the user counts them (1-based): "1, 3, 5-8". */
function parseRows(text: string): number[] | null {
  const t = text.trim().toLowerCase();
  if (!t || t === 'all') return [];
  const out: number[] = [];
  for (const part of t.split(/[,\s]+/).filter(Boolean)) {
    const m = /^(\d+)(?:-(\d+))?$/.exec(part);
    if (!m) return null;
    const a = Number(m[1]), b = Number(m[2] ?? m[1]);
    for (let k = Math.min(a, b); k <= Math.max(a, b) && out.length < 200; k++) out.push(k - 1);
  }
  return out;
}

export function FromDatasetDialog({ types, onClose, onDone }: { types: ObjTypeDef[]; onClose: () => void; onDone: Done }) {
  const { datasets, loaded, refresh } = useDatasetStore();
  useEffect(() => { if (!loaded) refresh(); }, [loaded, refresh]);
  const [datasetId, setDatasetId] = useState('');
  const [type, setType] = useState('Site');
  const [labelField, setLabelField] = useState('');
  const [rows, setRows] = useState('all');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ds = datasets.find(d => d.id === datasetId);
  const parsed = parseRows(rows);
  return (
    <Shell title="Objects from a dataset" context="One object per row; its columns become properties, each noting the dataset and row it came from."
      busy={busy} ready={!!ds && parsed !== null} onClose={onClose}
      onGo={() => run(setBusy, setError, async () => {
        onDone(await objectsApi.fromDataset({ dataset_id: datasetId, type, label_field: labelField || undefined, rows: parsed ?? [] }));
      })}>
      <div style={{ display: 'grid', gap: 4 }}><span style={labelStyle}>Dataset</span>
        <DatasetPicker datasets={datasets} value={datasetId} onChange={id => { setDatasetId(id); setLabelField(''); }} width="100%" align="left" name="fromdataset-dataset" />
      </div>
      <TypeSelect types={types} value={type} onChange={setType} name="fromdataset-type" />
      <label style={{ display: 'grid', gap: 4 }}>
        <span style={labelStyle}>Name each object by</span>
        <select name="fromdataset-label" style={input} value={labelField} onChange={e => setLabelField(e.target.value)} disabled={!ds}>
          <option value="">(the first text column)</option>
          {(ds?.columns ?? []).map(c => <option key={c.name} value={c.name}>{c.name}</option>)}
        </select>
      </label>
      <label style={{ display: 'grid', gap: 4 }}>
        <span style={labelStyle}>Rows</span>
        <input name="fromdataset-rows" style={input} value={rows} onChange={e => setRows(e.target.value)} placeholder="all, or 1, 3, 5-8" />
        <span style={{ fontSize: 12, color: parsed === null ? 'var(--danger)' : 'var(--text-3)' }}>
          {parsed === null ? 'Use row numbers and ranges, e.g. 1, 3, 5-8' : ds ? `${parsed.length ? parsed.length : Math.min(ds.row_count, 200)} object(s); at most 200 at once` : ''}
        </span>
      </label>
      {error && <div style={errorBox}>{error}</div>}
    </Shell>
  );
}

interface PaperJob { id: string; readiness?: { paper?: { title?: string; year?: number } | null } | null }

export function FromPaperDialog({ onClose, onDone }: { onClose: () => void; onDone: Done }) {
  const [jobs, setJobs] = useState<PaperJob[] | null>(null);
  const [pick, setPick] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api<PaperJob[]>('/api/intake').then(setJobs).catch(e => { setJobs([]); setError((e as Error).message); }); }, []);
  const papers = useMemo(() => {
    const seen = new Set<string>();
    return (jobs ?? []).filter(j => { const t = j.readiness?.paper?.title; if (!t || seen.has(t)) return false; seen.add(t); return true; });
  }, [jobs]);
  return (
    <Shell title="An object from a Library paper" context="A Document with the paper's title, year, identifiers and code repository."
      busy={busy} ready={!!pick} onClose={onClose} onGo={() => run(setBusy, setError, async () => { onDone([await objectsApi.fromPaper(pick)]); })}>
      {!jobs && <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}><Loader2 size={12} className="spin" /> Loading the Library…</div>}
      {jobs && !papers.length && <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}>The Library has no papers yet.</div>}
      {papers.length > 0 && (
        <div className="list-rows" role="radiogroup" aria-label="Paper" style={{ maxHeight: 320, overflowY: 'auto', border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)' }}>
          {papers.map(j => (
            <label key={j.id} className="row-hover" style={{ display: 'flex', gap: 8, padding: '7px 10px', fontSize: 12.5, cursor: 'pointer' }}>
              <input type="radio" name="frompaper-paper" checked={pick === j.id} onChange={() => setPick(j.id)} style={{ accentColor: 'var(--accent)' }} />
              <span style={{ flex: 1 }}>{j.readiness?.paper?.title}</span>
              <span className="num" style={{ color: 'var(--text-3)' }}>{j.readiness?.paper?.year ?? ''}</span>
            </label>
          ))}
        </div>
      )}
      {error && <div style={errorBox}>{error}</div>}
    </Shell>
  );
}

export function FromFolderDialog({ types, onClose, onDone, target }: { types: ObjTypeDef[]; onClose: () => void; onDone: Done; target?: ResearchObj }) {
  const [type, setType] = useState(target?.type ?? 'Study');
  const [name, setName] = useState('');
  const [upload, setUpload] = useState<{ folder: string; files: number } | null>(null);
  const def = types.find(t => t.name === type);
  const dataProps = (def?.properties ?? []).filter(p => FILE_TYPES.includes(p.type));
  const [property, setProperty] = useState('');
  const [dataType, setDataType] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const chosen = dataProps.find(p => p.name === property);
  const dt = chosen?.type ?? dataType;
  return (
    <Shell title={target ? `Add files to ${target.label}` : 'An object from uploaded files'}
      context="Scans, images, outlines or other files become a property; blocks and tools that take them are then offered as actions."
      busy={busy} ready={!!upload && (!!target || !!name.trim()) && !!property.trim() && !!dt} onClose={onClose}
      onGo={() => run(setBusy, setError, async () => {
        onDone([await objectsApi.fromFolder({ folder: upload!.folder, type, label: name, property: property.trim(), data_type: dt, object_id: target?.id })]);
      })}>
      {!target && <TypeSelect types={types} value={type} onChange={t => { setType(t); setProperty(''); }} name="fromfolder-type" />}
      {!target && (
        <label style={{ display: 'grid', gap: 4 }}>
          <span style={labelStyle}>Name</span>
          <input name="fromfolder-name" style={input} value={name} onChange={e => setName(e.target.value)} />
        </label>
      )}
      <label style={{ display: 'grid', gap: 4 }}>
        <span style={labelStyle}>The files are its</span>
        <select name="fromfolder-property" style={input} value={chosen ? property : property ? '__other' : ''}
          onChange={e => setProperty(e.target.value === '__other' ? 'files' : e.target.value)}>
          <option value="">choose…</option>
          {dataProps.map(p => <option key={p.name} value={p.name}>{p.name} ({p.type}){p.doc ? `: ${p.doc}` : ''}</option>)}
          <option value="__other">other…</option>
        </select>
      </label>
      {property && !chosen && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
          <input name="fromfolder-custom" style={input} value={property} onChange={e => setProperty(e.target.value)} placeholder="property name" />
          <select name="fromfolder-datatype" style={input} value={dataType} onChange={e => setDataType(e.target.value)}>
            <option value="">data type…</option>
            {FILE_TYPES.map(t => <option key={t} value={t}>{t}</option>)}
          </select>
        </div>
      )}
      <FolderUpload label="Files" value={upload} onChange={setUpload} />
      {error && <div style={errorBox}>{error}</div>}
    </Shell>
  );
}
