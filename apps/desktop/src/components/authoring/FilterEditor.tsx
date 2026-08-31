import { useEffect, useMemo, useState } from 'react';
import { Loader2, X } from 'lucide-react';
import type { CalculatedField, FilterOp, QueryFilter } from '../../../../../packages/types/src/dataset';
import { queries } from '../../lib/api';
import { btn, errorBox, input, label } from '../data-sources/styles';

interface Props {
  datasetId: string;
  field: string;
  kind: 'text' | 'number' | 'date';
  calculated: CalculatedField[];
  initial?: QueryFilter;
  onSave: (f: QueryFilter) => void;
  onClose: () => void;
}

const NUMERIC_OPS: { id: FilterOp; label: string }[] = [
  { id: 'between', label: 'between' }, { id: 'ge', label: '≥' }, { id: 'gt', label: '>' }, { id: 'le', label: '≤' },
  { id: 'lt', label: '<' }, { id: 'eq', label: '=' }, { id: 'ne', label: '≠' }, { id: 'not_null', label: 'is not empty' }, { id: 'is_null', label: 'is empty' },
];

/** Filter one field: pick values (text), a range (numbers, dates) or a condition. Values come from the dataset. */
export function FilterEditor({ datasetId, field, kind, calculated, initial, onSave, onClose }: Props) {
  const [values, setValues] = useState<{ v: unknown; n: number }[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [mode, setMode] = useState<'in' | 'not_in' | 'contains'>(initial?.op === 'not_in' ? 'not_in' : initial?.op === 'contains' ? 'contains' : 'in');
  const [picked, setPicked] = useState<Set<string>>(new Set(Array.isArray(initial?.value) && (initial?.op === 'in' || initial?.op === 'not_in') ? (initial!.value as unknown[]).map(String) : []));
  const [text, setText] = useState(initial?.op === 'contains' ? String(initial.value ?? '') : '');
  const [op, setOp] = useState<FilterOp>(initial && kind !== 'text' ? initial.op : 'between');
  const [lo, setLo] = useState(Array.isArray(initial?.value) ? String((initial!.value as unknown[])[0] ?? '') : kind !== 'text' && initial?.value != null ? String(initial.value) : '');
  const [hi, setHi] = useState(Array.isArray(initial?.value) ? String((initial!.value as unknown[])[1] ?? '') : '');
  const [range, setRange] = useState<{ min: unknown; max: unknown } | null>(null);

  useEffect(() => {
    let alive = true;
    const run = kind === 'text'
      ? queries.run({ dataset_id: datasetId, calculated, group_by: [{ field }], aggregates: [{ fn: 'count', alias: '__n' }], order_by: [{ field: '__n', desc: true }], limit: 1000 })
        .then(r => { if (alive) setValues(r.rows.map(x => ({ v: x[field], n: x.__n as number }))); })
      : queries.run({ dataset_id: datasetId, calculated, aggregates: [{ fn: 'min', field, alias: 'lo' }, { fn: 'max', field, alias: 'hi' }] })
        .then(r => { if (alive) setRange({ min: r.rows[0]?.lo, max: r.rows[0]?.hi }); });
    run.catch(e => alive && setError((e as Error).message));
    return () => { alive = false; };
  }, [datasetId, field, kind, calculated]);

  const shown = useMemo(() => (values ?? []).filter(x => !search || String(x.v).toLowerCase().includes(search.toLowerCase())), [values, search]);
  const parse = (s: string) => (kind === 'number' ? Number(s) : s);

  const save = () => {
    if (kind === 'text') {
      if (mode === 'contains') return text.trim() ? onSave({ field, op: 'contains', value: text.trim() }) : setError('Type some text');
      const vals = (values ?? []).filter(x => picked.has(String(x.v))).map(x => x.v);
      if (!vals.length) return setError('Pick at least one value');
      return onSave({ field, op: mode, value: vals });
    }
    if (op === 'is_null' || op === 'not_null') return onSave({ field, op });
    if (op === 'between') {
      if (lo === '' || hi === '') return setError('Enter both ends of the range');
      return onSave({ field, op, value: [parse(lo), parse(hi)] });
    }
    if (lo === '') return setError('Enter a value');
    return onSave({ field, op, value: parse(lo) });
  };

  return (
    <div style={{ position: 'fixed', inset: 0, zIndex: 1000, background: 'rgba(0,0,0,0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
      onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}>
      <div style={{ width: 380, maxHeight: '80vh', display: 'flex', flexDirection: 'column', background: '#0b0f19', border: '1px solid rgba(255,255,255,0.1)', borderRadius: 12, padding: 16, color: '#fff' }}>
        <div style={{ display: 'flex', alignItems: 'center', marginBottom: 12 }}>
          <div style={{ fontSize: 14, fontWeight: 800 }}>Filter: {field}</div>
          <button style={{ ...btn(), marginLeft: 'auto', padding: 4 }} onClick={onClose} aria-label="Close"><X size={13} /></button>
        </div>
        {kind === 'text' ? (
          <>
            <div style={{ display: 'flex', gap: 6, marginBottom: 8 }}>
              {(['in', 'not_in', 'contains'] as const).map(m => (
                <button key={m} onClick={() => setMode(m)} style={{ ...btn(), ...(mode === m ? { color: '#38bdf8', border: '1px solid #38bdf866', background: '#38bdf81a' } : {}) }}>
                  {m === 'in' ? 'Keep' : m === 'not_in' ? 'Exclude' : 'Contains'}
                </button>
              ))}
            </div>
            {mode === 'contains' ? (
              <input style={input} value={text} onChange={e => setText(e.target.value)} placeholder="text to look for (case-insensitive)" autoFocus />
            ) : (
              <>
                <input style={{ ...input, marginBottom: 6 }} value={search} onChange={e => setSearch(e.target.value)} placeholder="Search values" />
                <div style={{ display: 'flex', gap: 6, marginBottom: 6 }}>
                  <button style={btn()} onClick={() => setPicked(new Set(shown.map(x => String(x.v))))}>Select shown</button>
                  <button style={btn()} onClick={() => setPicked(new Set())}>Clear</button>
                  <span style={{ marginLeft: 'auto', fontSize: 11, color: 'rgba(255,255,255,0.45)', alignSelf: 'center' }}>{picked.size} picked</span>
                </div>
                <div style={{ flex: 1, minHeight: 120, maxHeight: 320, overflowY: 'auto', border: '1px solid rgba(255,255,255,0.06)', borderRadius: 7 }}>
                  {!values && !error && <div style={{ padding: 10, fontSize: 12, color: 'rgba(255,255,255,0.45)' }}><Loader2 size={12} className="spin" /> Loading values…</div>}
                  {shown.map(x => {
                    const k = String(x.v);
                    return (
                      <label key={k} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '4px 8px', fontSize: 12, cursor: 'pointer' }}>
                        <input type="checkbox" checked={picked.has(k)} onChange={() => setPicked(p => { const n = new Set(p); if (n.has(k)) n.delete(k); else n.add(k); return n; })} />
                        <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{x.v == null ? '∅ (empty)' : k}</span>
                        <span style={{ color: 'rgba(255,255,255,0.4)', fontSize: 11 }}>{x.n.toLocaleString()}</span>
                      </label>
                    );
                  })}
                </div>
              </>
            )}
          </>
        ) : (
          <div style={{ display: 'grid', gap: 8 }}>
            {range && <div style={{ fontSize: 11, color: 'rgba(255,255,255,0.45)' }}>Values range from {String(range.min)} to {String(range.max)}</div>}
            <div>
              <span style={label}>Condition</span>
              <select style={input} value={op} onChange={e => setOp(e.target.value as FilterOp)}>
                {NUMERIC_OPS.map(o => <option key={o.id} value={o.id}>{o.label}</option>)}
              </select>
            </div>
            {op !== 'is_null' && op !== 'not_null' && (
              <div style={{ display: 'flex', gap: 6 }}>
                <input style={input} type={kind === 'date' ? 'date' : 'number'} value={lo} onChange={e => setLo(e.target.value)} placeholder={op === 'between' ? 'from' : 'value'} />
                {op === 'between' && <input style={input} type={kind === 'date' ? 'date' : 'number'} value={hi} onChange={e => setHi(e.target.value)} placeholder="to" />}
              </div>
            )}
          </div>
        )}
        {error && <div style={{ ...errorBox, marginTop: 10 }}>{error}</div>}
        <div style={{ display: 'flex', gap: 8, marginTop: 14, justifyContent: 'flex-end' }}>
          <button style={btn()} onClick={onClose}>Cancel</button>
          <button style={btn('primary')} onClick={save}>Apply filter</button>
        </div>
      </div>
    </div>
  );
}
