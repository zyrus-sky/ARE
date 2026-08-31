/** Templates gallery: ready-made pipelines; fill in the inputs, open on the Canvas, optionally run. */
import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, ExternalLink, Loader2, Play, Search, X } from 'lucide-react';
import { useDatasetStore } from '../../stores/DatasetStore';
import { btn, errorBox, input as inputStyle } from '../data-sources/styles';
import type { IncomingPipeline } from '../flow/FlowEditor';
import { fillTemplate, packsApi, type Template, type TemplateInput, type TemplateSummary } from './packsApi';

interface Props {
  onClose: () => void;
  onOpen: (p: IncomingPipeline) => void;
  onOpenPacks?: () => void;
  initialId?: string;
}

export function TemplatesDialog({ onClose, onOpen, onOpenPacks, initialId }: Props) {
  const [list, setList] = useState<TemplateSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState('');
  const [pack, setPack] = useState('');
  const [selected, setSelected] = useState<Template | null>(null);
  const [values, setValues] = useState<Record<string, unknown>>({});
  const { datasets, loaded, refresh } = useDatasetStore();

  useEffect(() => { if (!loaded) refresh(); }, [loaded, refresh]);
  useEffect(() => { packsApi.templates().then(setList).catch(e => { setList([]); setError((e as Error).message); }); }, []);
  const choose = (id: string) => packsApi.template(id).then(t => {
    setSelected(t);
    setValues(Object.fromEntries(t.inputs.filter(i => i.default !== null && i.default !== undefined).map(i => [i.key, i.default])));
  }).catch(e => setError((e as Error).message));
  useEffect(() => { if (initialId) choose(initialId); }, [initialId]); // eslint-disable-line react-hooks/exhaustive-deps

  const packs = useMemo(() => [...new Map((list ?? []).map(t => [t.pack, `${t.icon} ${t.pack_name}`])).entries()], [list]);
  const shown = (list ?? []).filter(t => (!pack || t.pack === pack) &&
    (!q.trim() || `${t.name} ${t.description} ${t.category}`.toLowerCase().includes(q.trim().toLowerCase())));
  const missingInputs = selected ? selected.inputs.filter(i => i.required && (values[i.key] === undefined || values[i.key] === '' ||
    (Array.isArray(values[i.key]) && !(values[i.key] as unknown[]).length))) : [];

  const open = (autorun: boolean) => {
    if (!selected) return;
    onOpen({ name: selected.name, graph: fillTemplate(selected, values), autorun });
    onClose();
  };

  return (
    <div style={backdrop} onClick={onClose}>
      <div style={dialog} onClick={e => e.stopPropagation()} role="dialog" aria-label="Templates">
        <header style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '14px 18px', borderBottom: '1px solid rgba(255,255,255,0.07)' }}>
          <div style={{ fontSize: 15, fontWeight: 800 }}>Templates</div>
          <div style={{ fontSize: 12, color: 'rgba(255,255,255,0.5)' }}>Ready-made pipelines: add your input and run</div>
          <button onClick={onClose} aria-label="Close" style={{ marginLeft: 'auto', background: 'none', border: 'none', color: 'rgba(255,255,255,0.6)', cursor: 'pointer' }}><X size={16} /></button>
        </header>
        <div style={{ display: 'grid', gridTemplateColumns: selected ? '1fr 400px' : '1fr', minHeight: 0, flex: 1 }}>
          <div style={{ padding: 16, overflowY: 'auto' }}>
            <div style={{ display: 'flex', gap: 8, marginBottom: 12, flexWrap: 'wrap', alignItems: 'center' }}>
              <div style={{ position: 'relative', flex: 1, minWidth: 200 }}>
                <Search size={13} style={{ position: 'absolute', left: 9, top: 9, color: 'rgba(255,255,255,0.4)' }} />
                <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search templates" style={{ ...inputStyle, paddingLeft: 28 }} />
              </div>
              <button style={chip(!pack)} onClick={() => setPack('')}>All</button>
              {packs.map(([id, label]) => <button key={id} style={chip(pack === id)} onClick={() => setPack(id)}>{label}</button>)}
            </div>
            {error && <div style={errorBox}>{error}</div>}
            {!list ? <div style={muted}><Loader2 size={12} className="spin" /> Loading…</div> : (
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(240px, 1fr))', gap: 10 }}>
                {shown.map(t => (
                  <button key={t.id} onClick={() => choose(t.id)} style={{ ...card, border: `1px solid ${selected?.id === t.id ? '#38bdf888' : 'rgba(255,255,255,0.07)'}` }}>
                    <div style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 10.5, color: 'rgba(255,255,255,0.5)' }}>
                      <span>{t.icon} {t.pack_name}</span><span>· {t.category}</span>
                      {!t.ready && <span title={t.missing.join('\n')} style={{ marginLeft: 'auto', color: '#fbbf24', display: 'inline-flex', gap: 3, alignItems: 'center' }}><AlertTriangle size={11} /> setup</span>}
                    </div>
                    <div style={{ fontSize: 13, fontWeight: 700, margin: '6px 0 4px' }}>{t.name}</div>
                    <div style={{ fontSize: 11.5, color: 'rgba(255,255,255,0.55)', lineHeight: 1.45 }}>{t.description}</div>
                    <div style={{ fontSize: 10.5, color: 'rgba(255,255,255,0.35)', marginTop: 6 }}>{t.nodes} nodes · {t.inputs.length} input{t.inputs.length === 1 ? '' : 's'}</div>
                  </button>
                ))}
              </div>
            )}
          </div>
          {selected && (
            <aside style={{ borderLeft: '1px solid rgba(255,255,255,0.07)', padding: 16, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 12 }}>
              <div>
                <div style={{ fontSize: 14, fontWeight: 800 }}>{selected.name}</div>
                <div style={{ fontSize: 12, color: 'rgba(255,255,255,0.6)', marginTop: 4, lineHeight: 1.5 }}>{selected.description}</div>
              </div>
              {!selected.ready && (
                <div style={{ ...errorBox, color: '#fcd34d', border: '1px solid rgba(252,211,77,0.3)', background: 'rgba(252,211,77,0.06)' }}>
                  Needs setup before it can run: {selected.missing.join('; ')}.
                  {onOpenPacks && <button style={{ ...btn(), marginTop: 6 }} onClick={() => { onClose(); onOpenPacks(); }}><ExternalLink size={12} /> Open Packs</button>}
                </div>
              )}
              {selected.inputs.map(i => (
                <Field key={i.key} input={i} value={values[i.key]} values={values} datasets={datasets}
                  onChange={v => setValues(prev => ({ ...prev, [i.key]: v }))} />
              ))}
              {selected.references.length > 0 && (
                <div style={{ fontSize: 11, color: 'rgba(255,255,255,0.45)' }}>{selected.references.map(r => <div key={r.text}>{r.text}</div>)}</div>
              )}
              <div style={{ display: 'flex', gap: 8, marginTop: 'auto' }}>
                <button style={btn()} onClick={() => open(false)}>Open on Canvas</button>
                <button style={btn('primary', !!missingInputs.length || !selected.ready)} disabled={!!missingInputs.length || !selected.ready}
                  title={missingInputs.length ? `Fill in: ${missingInputs.map(i => i.label).join(', ')}` : undefined} onClick={() => open(true)}>
                  <Play size={12} /> Open and run
                </button>
              </div>
            </aside>
          )}
        </div>
      </div>
    </div>
  );
}

function Field({ input, value, values, datasets, onChange }: {
  input: TemplateInput; value: unknown; values: Record<string, unknown>;
  datasets: ReturnType<typeof useDatasetStore.getState>['datasets']; onChange: (v: unknown) => void;
}) {
  const label = <div style={{ fontSize: 11, fontWeight: 600, color: 'rgba(255,255,255,0.6)', marginBottom: 4 }}>{input.label}{input.required ? ' *' : ''}</div>;
  const help = input.help ? <div style={{ fontSize: 10.5, color: 'rgba(255,255,255,0.4)', marginTop: 3 }}>{input.help}</div> : null;
  const source = input.from_input ? datasets.find(d => d.id === values[input.from_input!]) : undefined;
  let body: React.ReactNode;
  if (input.kind === 'dataset') {
    body = (
      <select style={inputStyle} value={String(value ?? '')} onChange={e => onChange(e.target.value)}>
        <option value="">— choose a dataset —</option>
        {datasets.map(d => <option key={d.id} value={d.id}>{d.name} ({d.row_count.toLocaleString()} rows)</option>)}
      </select>
    );
  } else if (input.kind === 'column') {
    body = !source ? <div style={muted}>Choose the dataset first</div> : (
      <select style={inputStyle} value={String(value ?? '')} onChange={e => onChange(e.target.value)}>
        <option value="">—</option>
        {source.columns.map(c => <option key={c.name} value={c.name}>{c.name} · {c.type.toLowerCase()}</option>)}
      </select>
    );
  } else if (input.kind === 'columns') {
    const sel = Array.isArray(value) ? (value as string[]) : [];
    body = !source ? <div style={muted}>Choose the dataset first</div> : (
      <div style={{ maxHeight: 150, overflowY: 'auto', border: '1px solid rgba(255,255,255,0.08)', borderRadius: 6, padding: 4 }}>
        {source.columns.map(c => (
          <label key={c.name} style={{ display: 'flex', gap: 6, fontSize: 11.5, padding: '2px 4px', cursor: 'pointer' }}>
            <input type="checkbox" checked={sel.includes(c.name)} onChange={() => onChange(sel.includes(c.name) ? sel.filter(x => x !== c.name) : [...sel, c.name])} />
            {c.name}<span style={{ marginLeft: 'auto', color: 'rgba(255,255,255,0.35)', fontSize: 10 }}>{c.type.toLowerCase()}</span>
          </label>
        ))}
      </div>
    );
  } else if (input.kind === 'select') {
    body = (
      <select style={inputStyle} value={String(value ?? '')} onChange={e => onChange(e.target.value)}>
        {(input.choices ?? []).map(c => <option key={c} value={c}>{c}</option>)}
      </select>
    );
  } else if (input.kind === 'number') {
    body = <input type="number" step="any" style={inputStyle} value={value === undefined || value === null ? '' : String(value)}
      onChange={e => onChange(e.target.value === '' ? null : Number(e.target.value))} />;
  } else if (input.kind === 'folder') {
    body = <input style={inputStyle} value={String(value ?? '')} onChange={e => onChange(e.target.value)}
      placeholder={`Absolute path of a folder of ${input.data_type ?? 'files'}`} />;
  } else {
    body = <textarea style={{ ...inputStyle, minHeight: 60 }} value={String(value ?? '')} onChange={e => onChange(e.target.value)} />;
  }
  return <div>{label}{body}{help}</div>;
}

const backdrop: React.CSSProperties = { position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.6)', zIndex: 60, display: 'flex', alignItems: 'center', justifyContent: 'center' };
const dialog: React.CSSProperties = {
  width: 'min(1180px, 94vw)', height: 'min(760px, 90vh)', display: 'flex', flexDirection: 'column', background: '#0b1020',
  border: '1px solid rgba(255,255,255,0.1)', borderRadius: 14, color: '#e2e8f0', boxShadow: '0 30px 80px rgba(0,0,0,0.6)', overflow: 'hidden',
};
const card: React.CSSProperties = { textAlign: 'left', padding: 13, borderRadius: 10, background: 'rgba(255,255,255,0.03)', color: 'inherit', cursor: 'pointer', font: 'inherit' };
const muted: React.CSSProperties = { fontSize: 11.5, color: 'rgba(255,255,255,0.45)' };
const chip = (on: boolean): React.CSSProperties => ({ ...btn(), padding: '5px 10px', fontSize: 11.5, ...(on ? { color: '#38bdf8', border: '1px solid #38bdf866' } : {}) });
