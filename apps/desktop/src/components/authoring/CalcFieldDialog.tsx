import { useEffect, useRef, useState } from 'react';
import { CheckCircle2, Loader2 } from 'lucide-react';
import type { CalculatedField, ColumnInfo } from '../../../../../packages/types/src/dataset';
import { queries } from '../../lib/api';
import { btn, errorBox, input, label } from '../data-sources/styles';
import { Dialog } from '../ui/Dialog';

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
    <Dialog title={editing ? 'Edit calculated field' : 'New calculated field'} onClose={onClose} width={620}
      footer={<>
        <button style={btn()} onClick={onClose}>Cancel</button>
        <button style={btn('primary', !canSave)} disabled={!canSave} onClick={() => onSave({ name: name.trim(), expr })}>Save field</button>
      </>}>
      <span style={label}>Name</span>
      <input name="calcfield-e-g-profit-ratio" style={input} value={name} onChange={e => setName(e.target.value)} placeholder="e.g. Profit ratio" autoFocus />
      {nameTaken && <div style={{ fontSize: 12, color: 'var(--danger)', marginTop: 4 }}>A field with this name already exists</div>}
      <span style={{ ...label, marginTop: 10 }}>Formula</span>
      <textarea name="calcfield-sales-cost-if-qty" ref={area} style={{ ...input, height: 'auto', padding: '6px 8px', resize: 'vertical', minHeight: 90, fontFamily: '"IBM Plex Mono", Consolas, monospace', fontSize: 12.5 }} value={expr}
        onChange={e => setExpr(e.target.value)} placeholder="[Sales] - [Cost]   ·   if(qty > 0, revenue / qty, null)" />
      <div style={{ minHeight: 22, marginTop: 6, fontSize: 12 }}>
        {checking ? <span style={{ color: 'var(--text-3)' }}><Loader2 size={12} className="spin" /> Checking…</span>
          : check?.ok ? <span style={{ color: 'var(--success)', display: 'inline-flex', gap: 5, alignItems: 'center' }}><CheckCircle2 size={13} /> Valid — result type {check.type}</span>
            : check?.error ? <div style={errorBox}>{check.error}</div> : null}
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginTop: 8 }}>
        <div>
          <span style={label}>Fields (click to insert)</span>
          <div style={{ maxHeight: 130, overflowY: 'auto', display: 'flex', flexWrap: 'wrap', gap: 4 }}>
            {[...columns.map(c => c.name), ...earlier.map(c => c.name)].map(n => (
              <button key={n} style={{ ...btn(), padding: '2px 7px', fontSize: 12 }} onClick={() => insert(/^[A-Za-z_]\w*$/.test(n) ? n : `[${n}]`)}>{n}</button>
            ))}
          </div>
        </div>
        <div>
          <span style={label}>Functions</span>
          <div style={{ maxHeight: 130, overflowY: 'auto', display: 'flex', flexWrap: 'wrap', gap: 4 }}>
            {FUNCTIONS.map(f => <button key={f} style={{ ...btn(), padding: '2px 7px', fontSize: 12, fontFamily: '"IBM Plex Mono", Consolas, monospace' }} onClick={() => insert(f)}>{f}</button>)}
          </div>
        </div>
      </div>
    </Dialog>
  );
}
