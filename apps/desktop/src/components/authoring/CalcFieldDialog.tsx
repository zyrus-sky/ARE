import { useEffect, useRef, useState } from 'react';
import { CheckCircle2, Loader2, X } from 'lucide-react';
import type { CalculatedField, ColumnInfo } from '../../../../../packages/types/src/dataset';
import { queries } from '../../lib/api';
import { btn, errorBox, input, label } from '../data-sources/styles';

const FUNCTIONS = [
  'if(cond, a, b)', 'round(x, 2)', 'abs(x)', 'sqrt(x)', 'ln(x)', 'log10(x)', 'power(x, y)', 'coalesce(a, b)',
  'concat(a, b)', 'upper(s)', 'lower(s)', 'trim(s)', 'length(s)', 'contains(s, t)', 'replace(s, a, b)', 'left(s, n)',
  'year(d)', 'quarter(d)', 'month(d)', 'day(d)', 'weekday(d)', "datediff('day', a, b)", 'int(x)', 'float(x)', 'str(x)', 'date(x)',
];

interface Props {
  datasetId: string;
  columns: ColumnInfo[];
  existing: CalculatedField[];
  editing?: CalculatedField;
  onSave: (f: CalculatedField) => void;
  onClose: () => void;
}

/** Write a formula; the server checks it against the dataset and reports the resulting type. */
export function CalcFieldDialog({ datasetId, columns, existing, editing, onSave, onClose }: Props) {
  const [name, setName] = useState(editing?.name ?? '');
  const [expr, setExpr] = useState(editing?.expr ?? '');
  const [check, setCheck] = useState<{ ok: boolean; type?: string; error?: string } | null>(null);
  const [checking, setChecking] = useState(false);
  const area = useRef<HTMLTextAreaElement>(null);
  const earlier = existing.filter(c => c.name !== editing?.name);

  useEffect(() => {
    if (!expr.trim()) { setCheck(null); return; }
    setChecking(true);
    const t = setTimeout(() => {
      queries.checkExpr(datasetId, expr, earlier).then(setCheck).catch(e => setCheck({ ok: false, error: (e as Error).message })).finally(() => setChecking(false));
    }, 350);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [expr, datasetId]);

  const insert = (text: string) => {
    const el = area.current;
    if (!el) return setExpr(e => e + text);
    const [a, b] = [el.selectionStart, el.selectionEnd];
    const next = expr.slice(0, a) + text + expr.slice(b);
    setExpr(next);
    requestAnimationFrame(() => { el.focus(); el.selectionStart = el.selectionEnd = a + text.length; });
  };

  const nameTaken = !!name.trim() && name.trim() !== editing?.name &&
    (columns.some(c => c.name === name.trim()) || earlier.some(c => c.name === name.trim()));
  const canSave = !!name.trim() && !nameTaken && check?.ok;

  return (
    <div style={{ position: 'fixed', inset: 0, zIndex: 1000, background: 'rgba(0,0,0,0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
      onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}>
      <div style={{ width: 620, maxWidth: '94vw', background: '#0b0f19', border: '1px solid rgba(255,255,255,0.1)', borderRadius: 12, padding: 18, color: '#fff' }}>
        <div style={{ display: 'flex', alignItems: 'center', marginBottom: 12 }}>
          <div style={{ fontSize: 14, fontWeight: 800 }}>{editing ? 'Edit calculated field' : 'New calculated field'}</div>
          <button style={{ ...btn(), marginLeft: 'auto', padding: 4 }} onClick={onClose} aria-label="Close"><X size={13} /></button>
        </div>
        <span style={label}>Name</span>
        <input style={input} value={name} onChange={e => setName(e.target.value)} placeholder="e.g. Profit ratio" autoFocus />
        {nameTaken && <div style={{ fontSize: 11, color: '#fca5a5', marginTop: 4 }}>A field with this name already exists</div>}
        <span style={{ ...label, marginTop: 10 }}>Formula</span>
        <textarea ref={area} style={{ ...input, minHeight: 90, fontFamily: 'ui-monospace, monospace', fontSize: 12.5 }} value={expr}
          onChange={e => setExpr(e.target.value)} placeholder="[Sales] - [Cost]   ·   if(qty > 0, revenue / qty, null)" />
        <div style={{ minHeight: 22, marginTop: 6, fontSize: 12 }}>
          {checking ? <span style={{ color: 'rgba(255,255,255,0.5)' }}><Loader2 size={12} className="spin" /> Checking…</span>
            : check?.ok ? <span style={{ color: '#34d399', display: 'inline-flex', gap: 5, alignItems: 'center' }}><CheckCircle2 size={13} /> Valid — result type {check.type}</span>
              : check?.error ? <div style={errorBox}>{check.error}</div> : null}
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginTop: 8 }}>
          <div>
            <span style={label}>Fields (click to insert)</span>
            <div style={{ maxHeight: 130, overflowY: 'auto', display: 'flex', flexWrap: 'wrap', gap: 4 }}>
              {[...columns.map(c => c.name), ...earlier.map(c => c.name)].map(n => (
                <button key={n} style={{ ...btn(), padding: '2px 7px', fontSize: 11 }} onClick={() => insert(/^[A-Za-z_]\w*$/.test(n) ? n : `[${n}]`)}>{n}</button>
              ))}
            </div>
          </div>
          <div>
            <span style={label}>Functions</span>
            <div style={{ maxHeight: 130, overflowY: 'auto', display: 'flex', flexWrap: 'wrap', gap: 4 }}>
              {FUNCTIONS.map(f => <button key={f} style={{ ...btn(), padding: '2px 7px', fontSize: 11, fontFamily: 'monospace' }} onClick={() => insert(f)}>{f}</button>)}
            </div>
          </div>
        </div>
        <div style={{ display: 'flex', gap: 8, marginTop: 16, justifyContent: 'flex-end' }}>
          <button style={btn()} onClick={onClose}>Cancel</button>
          <button style={btn('primary', !canSave)} disabled={!canSave} onClick={() => onSave({ name: name.trim(), expr })}>Save field</button>
        </div>
      </div>
    </div>
  );
}
