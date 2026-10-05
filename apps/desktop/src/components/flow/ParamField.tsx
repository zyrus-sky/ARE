import { useState } from 'react';
import { FolderUp, Plus, Upload, X } from 'lucide-react';
import type { ColumnInfo, DatasetInfo } from '../../../../../packages/types/src/dataset';
import { btn, input, label as labelStyle } from '../data-sources/styles';
import { flowApi, type ParamSpec } from './flowApi';

const OPS = [['eq', '='], ['ne', '≠'], ['lt', '<'], ['le', '≤'], ['gt', '>'], ['ge', '≥'], ['contains', 'contains'], ['in', 'in list'],
  ['not_in', 'not in list'], ['is_null', 'is empty'], ['not_null', 'is not empty']] as const;
const AGG_FNS = ['count', 'count_distinct', 'sum', 'avg', 'min', 'max', 'median', 'stddev', 'first', 'last', 'list'];
const small: React.CSSProperties = { ...input, padding: '4px 6px', fontSize: 12 };
const iconBtn: React.CSSProperties = { display: 'inline-flex', padding: 3, border: 'none', background: 'transparent', color: 'var(--text-3)', cursor: 'pointer' };

interface Props {
  spec: ParamSpec;
  value: unknown;
  columns: ColumnInfo[] | undefined;      // columns of the input port this param refers to (undefined: unknown yet)
  datasets: DatasetInfo[];
  onChange: (v: unknown) => void;
}

/** Several columns, ticked; with a search box once the list is long (the same search as Authoring's field list). */
function ColumnChecklist({ columns, selected, onChange }: { columns: ColumnInfo[]; selected: string[]; onChange: (v: string[]) => void }) {
  const [q, setQ] = useState('');
  const ql = q.trim().toLowerCase();
  const shown = ql ? columns.filter(c => c.name.toLowerCase().includes(ql) || c.type.toLowerCase().includes(ql)) : columns;
  return (
    <div style={{ border: '1px solid var(--line)', borderRadius: 'var(--radius-control)' }}>
      {columns.length > 8 && (
        <input name="paramfield-column-search" value={q} onChange={e => setQ(e.target.value)} placeholder="Search columns" aria-label="Search columns"
          style={{ ...small, width: '100%', border: 'none', borderBottom: '1px solid var(--line)', borderRadius: 0 }} />
      )}
      <div style={{ maxHeight: 150, overflowY: 'auto', padding: 4 }}>
        {selected.filter(s => !columns.some(c => c.name === s)).map(s => <div key={s} style={{ fontSize: 12, color: 'var(--danger)', padding: '2px 4px' }}>{s} (missing)</div>)}
        {shown.map(c => (
          <label key={c.name} style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, padding: '2px 4px', cursor: 'pointer' }}>
            <input name="paramfield-checkbox" type="checkbox" checked={selected.includes(c.name)}
              onChange={() => onChange(selected.includes(c.name) ? selected.filter(x => x !== c.name) : [...selected, c.name])} />
            <span style={{ flex: 1 }}>{c.name}</span><span style={{ color: 'var(--text-3)', fontSize: 11 }}>{c.type.toLowerCase()}</span>
          </label>
        ))}
        {ql && !shown.length && <div style={{ fontSize: 12, color: 'var(--text-3)', padding: '2px 4px' }}>No column matches.</div>}
      </div>
    </div>
  );
}

function ColumnSelect({ value, columns, onChange, allowEmpty = true }: { value: string; columns?: ColumnInfo[]; onChange: (v: string) => void; allowEmpty?: boolean }) {
  if (!columns) return <input name="paramfield-column-name-run-upstream" style={small} value={value} onChange={e => onChange(e.target.value)} placeholder="column name (run upstream to list columns)" />;
  return (
    <select name="paramfield-value" style={small} value={value} onChange={e => onChange(e.target.value)}>
      {allowEmpty && <option value="">—</option>}
      {value && !columns.some(c => c.name === value) && <option value={value}>{value} (missing)</option>}
      {columns.map(c => <option key={c.name} value={c.name}>{c.name} · {c.type.toLowerCase()}</option>)}
    </select>
  );
}

function JsonField({ value, onChange }: { value: unknown; onChange: (v: unknown) => void }) {
  const [text, setText] = useState(() => JSON.stringify(value ?? null, null, 1));
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState(value);
  if (shown !== value) {            // a new value from outside: show it (adjusting state while rendering, no effect)
    setShown(value);
    setText(JSON.stringify(value ?? null, null, 1));
  }
  return (
    <>
      <textarea name="paramfield-text" style={{ ...input, height: 'auto', padding: '6px 8px', resize: 'vertical', minHeight: 110, fontFamily: '"IBM Plex Mono", Consolas, monospace', fontSize: 12 }} value={text}
        onChange={e => { setText(e.target.value); try { const v = JSON.parse(e.target.value); setError(null); onChange(v); } catch (err) { setError((err as Error).message); } }} />
      {error && <div style={{ fontSize: 12, color: 'var(--danger)', marginTop: 3 }}>Invalid JSON: {error}</div>}
    </>
  );
}

export function ParamField({ spec, value, columns, datasets, onChange }: Props) {
  const v = value ?? spec.default;
  const opts = (spec.options ?? []).map(o => (Array.isArray(o) ? { v: String(o[0]), l: String(o[1]) } : { v: String(o), l: String(o) }));
  let body: React.ReactNode;
  switch (spec.type) {
    case 'boolean':
      body = <label style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 12 }}><input name="paramfield-v" type="checkbox" checked={!!v} onChange={e => onChange(e.target.checked)} /> {spec.label}</label>;
      return <div>{body}{spec.help && <Help text={spec.help} />}</div>;
    case 'number':
    case 'integer':
      body = <input name="paramfield-number" style={input} type="number" step={spec.type === 'integer' ? 1 : 'any'} value={v === null || v === undefined ? '' : String(v)}
        onChange={e => onChange(e.target.value === '' ? null : spec.type === 'integer' ? parseInt(e.target.value, 10) : Number(e.target.value))} />;
      break;
    case 'select':
      body = (
        <select name="paramfield-field" style={input} value={String(v ?? '')} onChange={e => { const raw = e.target.value; onChange(typeof spec.default === 'number' ? Number(raw) : raw); }}>
          {opts.map(o => <option key={o.v} value={o.v}>{o.l}</option>)}
        </select>
      );
      break;
    case 'text':
    case 'code':
    case 'expression':
      body = <textarea name="paramfield-field-2" style={{ ...input, height: 'auto', padding: '6px 8px', resize: 'vertical', minHeight: spec.type === 'text' ? 70 : 56, fontFamily: spec.type === 'text' ? undefined : '"IBM Plex Mono", Consolas, monospace', fontSize: 12 }}
        value={String(v ?? '')} onChange={e => onChange(e.target.value)} spellCheck={spec.type === 'text'} />;
      break;
    case 'dataset':
      body = (
        <select name="paramfield-field-3" style={input} value={String(v ?? '')} onChange={e => onChange(e.target.value)}>
          <option value="">— choose a dataset —</option>
          {datasets.map(d => <option key={d.id} value={d.id}>{d.name} ({d.row_count.toLocaleString()} rows)</option>)}
        </select>
      );
      break;
    case 'column':
      body = <ColumnSelect value={String(v ?? '')} columns={columns} onChange={x => onChange(x || null)} />;
      break;
    case 'columns': {
      const sel = Array.isArray(v) ? (v as string[]) : [];
      body = !columns ? (
        <input name="paramfield-comma-separated-run-upstream" style={input} value={sel.join(', ')} onChange={e => onChange(e.target.value.split(',').map(s => s.trim()).filter(Boolean))} placeholder="comma-separated (run upstream to list columns)" />
      ) : (
        <ColumnChecklist columns={columns} selected={sel} onChange={onChange} />
      );
      break;
    }
    case 'json':
      body = <JsonField value={v} onChange={onChange} />;
      break;
    case 'conditions': {
      const list = (Array.isArray(v) ? v : []) as { field: string; op: string; value?: unknown }[];
      const set = (k: number, patch: object) => onChange(list.map((c, j) => (j === k ? { ...c, ...patch } : c)));
      body = (
        <div style={{ display: 'grid', gap: 4 }}>
          {list.map((c, k) => (
            <div key={k} style={{ display: 'grid', gridTemplateColumns: '1.2fr 0.8fr 1fr auto', gap: 4 }}>
              <ColumnSelect value={c.field ?? ''} columns={columns} onChange={x => set(k, { field: x })} />
              <select name="paramfield-field-4" style={small} value={c.op ?? 'eq'} onChange={e => set(k, { op: e.target.value })}>
                {OPS.map(([o, l]) => <option key={o} value={o}>{l}</option>)}
              </select>
              {c.op === 'is_null' || c.op === 'not_null' ? <span /> : (
                <input name="paramfield-field-5" style={small} value={Array.isArray(c.value) ? c.value.join(', ') : String(c.value ?? '')} placeholder={c.op === 'in' || c.op === 'not_in' ? 'a, b, c' : 'value'}
                  onChange={e => {
                    const raw = e.target.value;
                    const num = raw.trim() !== '' && !Number.isNaN(Number(raw)) && !['contains', 'in', 'not_in'].includes(c.op);
                    set(k, { value: num ? Number(raw) : raw });
                  }} />
              )}
              <button style={iconBtn} onClick={() => onChange(list.filter((_, j) => j !== k))} aria-label="Remove condition"><X size={12} /></button>
            </div>
          ))}
          <button style={{ ...small, cursor: 'pointer', width: 'auto', justifySelf: 'start' }} onClick={() => onChange([...list, { field: columns?.[0]?.name ?? '', op: 'eq', value: '' }])}><Plus size={11} /> condition</button>
        </div>
      );
      break;
    }
    case 'aggregations': {
      const list = (Array.isArray(v) ? v : []) as { fn: string; field: string | null; alias?: string }[];
      const set = (k: number, patch: object) => onChange(list.map((c, j) => (j === k ? { ...c, ...patch } : c)));
      body = (
        <div style={{ display: 'grid', gap: 4 }}>
          {list.map((a, k) => (
            <div key={k} style={{ display: 'grid', gridTemplateColumns: '0.9fr 1.2fr 1fr auto', gap: 4 }}>
              <select name="paramfield-fn" style={small} value={a.fn} onChange={e => set(k, { fn: e.target.value })}>{AGG_FNS.map(f => <option key={f} value={f}>{f}</option>)}</select>
              <ColumnSelect value={a.field ?? ''} columns={columns} onChange={x => set(k, { field: x || null })} />
              <input name="paramfield-name" style={small} value={a.alias ?? ''} placeholder="name" onChange={e => set(k, { alias: e.target.value })} />
              <button style={iconBtn} onClick={() => onChange(list.filter((_, j) => j !== k))} aria-label="Remove aggregation"><X size={12} /></button>
            </div>
          ))}
          <button style={{ ...small, cursor: 'pointer', width: 'auto', justifySelf: 'start' }} onClick={() => onChange([...list, { fn: 'sum', field: null, alias: '' }])}><Plus size={11} /> aggregation</button>
        </div>
      );
      break;
    }
    case 'mapping': {
      const map = (v && typeof v === 'object' && !Array.isArray(v) ? v : {}) as Record<string, string>;
      const entries = Object.entries(map);
      const write = (pairs: [string, string][]) => onChange(Object.fromEntries(pairs.filter(([k]) => k)));
      body = (
        <div style={{ display: 'grid', gap: 4 }}>
          {entries.map(([k, val], idx) => (
            <div key={idx} style={{ display: 'grid', gridTemplateColumns: '1fr 1fr auto', gap: 4 }}>
              <ColumnSelect value={k} columns={columns} allowEmpty={false} onChange={x => write(entries.map(([a, b], j) => (j === idx ? [x, b] : [a, b])))} />
              {opts.length ? (
                <select name="paramfield-val" style={small} value={val} onChange={e => write(entries.map(([a, b], j) => (j === idx ? [a, e.target.value] : [a, b])))}>
                  {opts.map(o => <option key={o.v} value={o.v}>{o.l}</option>)}
                </select>
              ) : <input name="paramfield-val-2" style={small} value={val} onChange={e => write(entries.map(([a, b], j) => (j === idx ? [a, e.target.value] : [a, b])))} />}
              <button style={iconBtn} onClick={() => write(entries.filter((_, j) => j !== idx))} aria-label="Remove"><X size={12} /></button>
            </div>
          ))}
          <button style={{ ...small, cursor: 'pointer', width: 'auto', justifySelf: 'start' }}
            onClick={() => { const free = columns?.find(c => !(c.name in map))?.name ?? `column_${entries.length + 1}`; write([...entries, [free, opts[0]?.v ?? '']]); }}>
            <Plus size={11} /> add
          </button>
        </div>
      );
      break;
    }
    default:
      body = spec.type === 'string' && spec.key === 'folder'
        ? <FolderField value={String(v ?? '')} onChange={onChange} />
        : <input name="paramfield-field-6" style={input} value={String(v ?? '')} onChange={e => onChange(e.target.value)} />;
  }
  return (
    <div>
      <span style={labelStyle}>{spec.label}{spec.required ? ' *' : ''}</span>
      {body}
      {spec.help && <Help text={spec.help} />}
    </div>
  );
}

/** A folder on the ARE computer: type its path, or upload files or a whole folder from this browser (the only way
 *  when ARE is used through a tunnel). Uploads land in ARE's data folder, and the path is filled in. */
function FolderField({ value, onChange }: { value: string; onChange: (v: unknown) => void }) {
  const [progress, setProgress] = useState<number | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const upload = async (list: FileList | null) => {
    const files = Array.from(list ?? []);
    if (!files.length) return;
    setError(null); setNote(null); setProgress(0);
    try {
      const r = await flowApi.uploadFiles(files, setProgress);
      onChange(r.folder);
      setNote(`${r.files} file${r.files === 1 ? '' : 's'} uploaded (${formatBytes(r.bytes)})`);
    } catch (e) { setError((e as Error).message); } finally { setProgress(null); }
  };
  const pick = (folder: boolean) => {
    const el = document.createElement('input');
    el.type = 'file';
    el.multiple = true;
    if (folder) el.setAttribute('webkitdirectory', '');
    el.onchange = () => upload(el.files);
    el.click();
  };
  return (
    <>
      <input name="paramfield-a-folder-path-or" style={input} value={value} onChange={e => onChange(e.target.value)} placeholder="a folder path, or upload below" />
      <div style={{ display: 'flex', gap: 6, marginTop: 5, alignItems: 'center', flexWrap: 'wrap' }}>
        <button type="button" style={btn('ghost', progress !== null)} disabled={progress !== null} onClick={() => pick(false)}><Upload size={12} /> Upload files…</button>
        <button type="button" style={btn('ghost', progress !== null)} disabled={progress !== null} onClick={() => pick(true)}><FolderUp size={12} /> Upload a folder…</button>
        {progress !== null && <span className="num" style={{ fontSize: 11.5, color: 'var(--text-3)' }}>{Math.round(progress * 100)}%</span>}
      </div>
      {note && <div style={{ fontSize: 11.5, color: 'var(--success)', marginTop: 3 }}>{note}</div>}
      {error && <div style={{ fontSize: 11.5, color: 'var(--danger)', marginTop: 3 }}>{error}</div>}
    </>
  );
}

function formatBytes(n: number) {
  return n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`;
}

function Help({ text }: { text: string }) {
  return <div style={{ fontSize: 11, color: 'var(--text-3)', marginTop: 3, lineHeight: 1.4 }}>{text}</div>;
}
