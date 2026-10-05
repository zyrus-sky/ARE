import { useEffect, useMemo, useState } from 'react';
import { Loader2 } from 'lucide-react';
import type { CalculatedField, FilterOp, QueryFilter } from '../../../../../packages/types/src/dataset';
import { queries } from '../../lib/api';
import { btn, errorBox, input, label } from '../data-sources/styles';
import { Dialog } from '../ui/Dialog';
import { Segmented } from '../ui/Segmented';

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
    <Dialog title={`Filter: ${field}`} onClose={onClose} width={380}
      footer={<>
        <button style={btn()} onClick={onClose}>Cancel</button>
        <button style={btn('primary')} onClick={save}>Apply filter</button>
      </>}>
      {kind === 'text' ? (
        <>
          <div style={{ marginBottom: 8 }}>
            <Segmented label="Filter mode" value={mode} onChange={setMode} options={[['in', 'Keep'], ['not_in', 'Exclude'], ['contains', 'Contains']]} />
          </div>
          {mode === 'contains' ? (
            <input name="filtereditor-text-to-look-for" style={input} value={text} onChange={e => setText(e.target.value)} placeholder="text to look for (case-insensitive)" autoFocus />
          ) : (
            <>
              <input name="filtereditor-search-values" style={{ ...input, marginBottom: 6 }} value={search} onChange={e => setSearch(e.target.value)} placeholder="Search values" />
              <div style={{ display: 'flex', gap: 6, marginBottom: 6 }}>
                <button style={btn()} onClick={() => setPicked(new Set(shown.map(x => String(x.v))))}>Select shown</button>
                <button style={btn()} onClick={() => setPicked(new Set())}>Clear</button>
                <span style={{ marginLeft: 'auto', fontSize: 12, color: 'var(--text-3)', alignSelf: 'center' }}>{picked.size} picked</span>
              </div>
              <div style={{ flex: 1, minHeight: 120, maxHeight: 320, overflowY: 'auto', border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)' }}>
                {!values && !error && <div style={{ padding: 10, fontSize: 12, color: 'var(--text-3)' }}><Loader2 size={12} className="spin" /> Loading values…</div>}
                {shown.map(x => {
                  const k = String(x.v);
                  return (
                    <label key={k} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '4px 8px', fontSize: 12, cursor: 'pointer' }}>
                      <input name="filtereditor-checkbox" type="checkbox" checked={picked.has(k)} onChange={() => setPicked(p => { const n = new Set(p); if (n.has(k)) n.delete(k); else n.add(k); return n; })} />
                      <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{x.v == null ? '∅ (empty)' : k}</span>
                      <span style={{ color: 'var(--text-3)', fontSize: 12 }}>{x.n.toLocaleString()}</span>
                    </label>
                  );
                })}
              </div>
            </>
          )}
        </>
      ) : (
        <div style={{ display: 'grid', gap: 8 }}>
          {range && <div style={{ fontSize: 12, color: 'var(--text-3)' }}>Values range from {String(range.min)} to {String(range.max)}</div>}
          <div>
            <span style={label}>Condition</span>
            <select name="filtereditor-op" style={input} value={op} onChange={e => setOp(e.target.value as FilterOp)}>
              {NUMERIC_OPS.map(o => <option key={o.id} value={o.id}>{o.label}</option>)}
            </select>
          </div>
          {op !== 'is_null' && op !== 'not_null' && (
            <div style={{ display: 'flex', gap: 6 }}>
              <input name="filtereditor-lo" style={input} type={kind === 'date' ? 'date' : 'number'} value={lo} onChange={e => setLo(e.target.value)} placeholder={op === 'between' ? 'from' : 'value'} />
              {op === 'between' && <input name="filtereditor-to" style={input} type={kind === 'date' ? 'date' : 'number'} value={hi} onChange={e => setHi(e.target.value)} placeholder="to" />}
            </div>
          )}
        </div>
      )}
      {error && <div style={{ ...errorBox, marginTop: 10 }}>{error}</div>}
    </Dialog>
  );
}
