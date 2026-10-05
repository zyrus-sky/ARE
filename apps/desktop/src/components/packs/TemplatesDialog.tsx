/** Templates gallery: ready-made pipelines; fill in the inputs, open on the Canvas, optionally run. */
import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, ExternalLink, Loader2, Play, Search, Trash2 } from 'lucide-react';
import { useDatasetStore } from '../../stores/DatasetStore';
import { btn, errorBox, input as inputStyle } from '../data-sources/styles';
import type { IncomingPipeline } from '../flow/FlowEditor';
import { Dialog } from '../ui/Dialog';
import { Segmented } from '../ui/Segmented';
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
  const [confirmDelete, setConfirmDelete] = useState(false);
  const { datasets, loaded, refresh } = useDatasetStore();

  useEffect(() => { if (!loaded) refresh(); }, [loaded, refresh]);
  useEffect(() => { packsApi.templates().then(setList).catch(e => { setList([]); setError((e as Error).message); }); }, []);
  const choose = (id: string) => packsApi.template(id).then(t => {
    setSelected(t); setConfirmDelete(false);
    setValues(Object.fromEntries(t.inputs.filter(i => i.default !== null && i.default !== undefined).map(i => [i.key, i.default])));
  }).catch(e => setError((e as Error).message));
  useEffect(() => { if (initialId) choose(initialId); }, [initialId]); // eslint-disable-line react-hooks/exhaustive-deps

  const packs = useMemo(() => [...new Map((list ?? []).map(t => [t.pack, t.pack_name])).entries()], [list]);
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
    <Dialog title="Templates" context="Ready-made pipelines: choose one, fill in its inputs, open it on the Canvas"
      onClose={onClose} width="min(1120px, 94vw)" height="min(740px, 90vh)" flush>
      <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column' }}>
        <div style={{ display: 'flex', gap: 8, padding: '12px 16px', borderBottom: '1px solid var(--line)', flexWrap: 'wrap', alignItems: 'center' }}>
          <div style={{ position: 'relative', flex: 1, minWidth: 200 }}>
            <Search size={13} style={{ position: 'absolute', left: 9, top: 9, color: 'var(--text-3)' }} />
            <input name="templates-filter-templates" value={q} onChange={e => setQ(e.target.value)} placeholder="Filter templates" aria-label="Filter templates" style={{ ...inputStyle, paddingLeft: 28 }} autoFocus />
          </div>
          {packs.length > 1 && <Segmented label="Pack" value={pack} onChange={setPack} options={[['', 'All packs'], ...packs]} />}
        </div>
        {error && <div style={{ ...errorBox, margin: '12px 16px 0' }}>{error}</div>}
        <div role="listbox" aria-label="Templates" style={{ flex: 1, overflowY: 'auto' }}>
          {!list ? <div style={{ ...muted, padding: 16 }}><Loader2 size={12} className="spin" /> Loading…</div>
            : !shown.length ? <div style={{ ...muted, padding: 16 }}>No template matches.</div>
            : shown.map(t => {
              const on = selected?.id === t.id;
              return (
                <button key={t.id} role="option" aria-selected={on} onClick={() => choose(t.id)}
                  style={{ display: 'grid', gridTemplateColumns: '1fr auto', gap: '2px 16px', width: '100%', textAlign: 'left', padding: '10px 16px 10px 14px',
                           border: 'none', borderBottom: '1px solid var(--line)', borderLeft: `2px solid ${on ? 'var(--accent)' : 'transparent'}`,
                           background: on ? 'var(--accent-soft)' : 'transparent', color: 'inherit', cursor: 'pointer', font: 'inherit' }}>
                  <span style={{ fontSize: 13, fontWeight: 600 }}>{t.name}</span>
                  <span className="num" style={{ fontSize: 12, color: 'var(--text-3)', textAlign: 'right' }}>{t.nodes} nodes · {t.inputs.length} input{t.inputs.length === 1 ? '' : 's'}</span>
                  <span style={{ fontSize: 12.5, color: 'var(--text-2)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{t.description}</span>
                  <span style={{ fontSize: 12, color: 'var(--text-3)', textAlign: 'right', whiteSpace: 'nowrap' }}>
                    {!t.ready && <span title={t.missing.join('\n')} style={{ color: 'var(--warning)', display: 'inline-flex', gap: 3, alignItems: 'center', marginRight: 8 }}><AlertTriangle size={11} /> needs setup</span>}
                    {t.category && t.category !== t.pack_name ? `${t.pack_name} · ${t.category}` : t.pack_name}
                  </span>
                </button>
              );
            })}
        </div>
      </div>
      {selected && (
        <aside style={{ width: 380, flexShrink: 0, borderLeft: '1px solid var(--line-strong)', background: 'var(--surface-2)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
          <div style={{ padding: 16, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 12, flex: 1 }}>
            <div>
              <h3 className="serif" style={{ fontSize: 17, fontWeight: 600, lineHeight: 1.3 }}>{selected.name}</h3>
              <div style={{ fontSize: 12.5, color: 'var(--text-2)', marginTop: 4, lineHeight: 1.5 }}>{selected.description}</div>
            </div>
            {!selected.ready && (
              <div style={{ ...errorBox, color: 'var(--warning)', border: '1px solid color-mix(in srgb, var(--warning) 40%, transparent)', background: 'var(--warning-soft)' }}>
                Needs setup before it can run: {selected.missing.join('; ')}.
                {onOpenPacks && <button style={{ ...btn(), marginTop: 6 }} onClick={() => { onClose(); onOpenPacks(); }}><ExternalLink size={12} /> Open Packs</button>}
              </div>
            )}
            {selected.inputs.map(i => (
              <Field key={i.key} input={i} value={values[i.key]} values={values} datasets={datasets}
                onChange={v => setValues(prev => ({ ...prev, [i.key]: v }))} />
            ))}
            {selected.references.length > 0 && (
              <div style={{ fontSize: 12, color: 'var(--text-3)', lineHeight: 1.5 }}>
                <div className="label-caps" style={{ marginBottom: 4 }}>References</div>
                {selected.references.map(r => <div key={r.text}>{r.text}</div>)}
              </div>
            )}
          </div>
          <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', padding: '12px 16px', borderTop: '1px solid var(--line)' }}>
            {selected.editable && (confirmDelete
              ? <button style={{ ...btn('danger'), marginRight: 'auto' }} onClick={() => packsApi.deleteTemplate(selected.id)
                  .then(() => { setList(l => (l ?? []).filter(t => t.id !== selected.id)); setSelected(null); })
                  .catch(e => setError((e as Error).message))}><Trash2 size={12} /> Delete it</button>
              : <button style={{ ...btn(), marginRight: 'auto', width: 28, padding: 0 }} onClick={() => setConfirmDelete(true)}
                  title="Delete this template" aria-label="Delete this template"><Trash2 size={13} /></button>)}
            <button style={btn()} onClick={() => open(false)}>Open on Canvas</button>
            <button style={btn('primary', !!missingInputs.length || !selected.ready)} disabled={!!missingInputs.length || !selected.ready}
              title={missingInputs.length ? `Fill in: ${missingInputs.map(i => i.label).join(', ')}` : undefined} onClick={() => open(true)}>
              <Play size={12} /> Open and run
            </button>
          </div>
        </aside>
      )}
    </Dialog>
  );
}

function Field({ input, value, values, datasets, onChange }: {
  input: TemplateInput; value: unknown; values: Record<string, unknown>;
  datasets: ReturnType<typeof useDatasetStore.getState>['datasets']; onChange: (v: unknown) => void;
}) {
  const label = <div style={{ fontSize: 12, fontWeight: 500, color: 'var(--text-2)', marginBottom: 4 }}>{input.label}{input.required && <span style={{ color: 'var(--text-3)', fontWeight: 400 }}> (required)</span>}</div>;
  const help = input.help ? <div style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 3 }}>{input.help}</div> : null;
  const source = input.from_input ? datasets.find(d => d.id === values[input.from_input!]) : undefined;
  let body: React.ReactNode;
  if (input.kind === 'dataset') {
    body = (
      <select name="templates-field" style={inputStyle} value={String(value ?? '')} onChange={e => onChange(e.target.value)}>
        <option value="">— choose a dataset —</option>
        {datasets.map(d => <option key={d.id} value={d.id}>{d.name} ({d.row_count.toLocaleString()} rows)</option>)}
      </select>
    );
  } else if (input.kind === 'column') {
    body = !source ? <div style={muted}>Choose the dataset first</div> : (
      <select name="templates-field-2" style={inputStyle} value={String(value ?? '')} onChange={e => onChange(e.target.value)}>
        <option value="">—</option>
        {source.columns.map(c => <option key={c.name} value={c.name}>{c.name} · {c.type.toLowerCase()}</option>)}
      </select>
    );
  } else if (input.kind === 'columns') {
    const sel = Array.isArray(value) ? (value as string[]) : [];
    body = !source ? <div style={muted}>Choose the dataset first</div> : (
      <div style={{ maxHeight: 150, overflowY: 'auto', border: '1px solid var(--line-control)', borderRadius: 'var(--radius-control)', padding: 4, background: 'var(--surface)' }}>
        {source.columns.map(c => (
          <label key={c.name} style={{ display: 'flex', gap: 6, fontSize: 12, padding: '2px 4px', cursor: 'pointer' }}>
            <input name="templates-checkbox" type="checkbox" checked={sel.includes(c.name)} onChange={() => onChange(sel.includes(c.name) ? sel.filter(x => x !== c.name) : [...sel, c.name])} />
            {c.name}<span style={{ marginLeft: 'auto', color: 'var(--text-3)', fontSize: 12 }}>{c.type.toLowerCase()}</span>
          </label>
        ))}
      </div>
    );
  } else if (input.kind === 'select') {
    body = (
      <select name="templates-field-3" style={inputStyle} value={String(value ?? '')} onChange={e => onChange(e.target.value)}>
        {(input.choices ?? []).map(c => <option key={c} value={c}>{c}</option>)}
      </select>
    );
  } else if (input.kind === 'number') {
    body = <input name="templates-number" type="number" step="any" style={inputStyle} value={value === undefined || value === null ? '' : String(value)}
      onChange={e => onChange(e.target.value === '' ? null : Number(e.target.value))} />;
  } else if (input.kind === 'folder') {
    body = <input name="templates-absolute-path-of-a" style={inputStyle} value={String(value ?? '')} onChange={e => onChange(e.target.value)}
      placeholder={`Absolute path of a folder of ${input.data_type ?? 'files'}`} />;
  } else {
    body = <textarea name="templates-field-4" style={{ ...inputStyle, height: 'auto', padding: '6px 8px', resize: 'vertical', minHeight: 60 }} value={String(value ?? '')} onChange={e => onChange(e.target.value)} />;
  }
  return <div>{label}{body}{help}</div>;
}

const muted: React.CSSProperties = { fontSize: 12, color: 'var(--text-3)' };
