/** Save the pipeline on the canvas as a template (implementation_plan.md §16): a name, and which settings become the
 *  inputs someone fills in when they use it. The backend proposes the inputs (services/packs/user_templates.py). */
import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { btn, errorBox, input, label } from '../data-sources/styles';
import { Dialog } from '../ui/Dialog';
import { packsApi, type InferredInput, type Template } from '../packs/packsApi';

const KIND: Record<string, string> = {
  dataset: 'dataset', folder: 'folder', column: 'column', columns: 'columns', number: 'number', select: 'choice', text: 'text',
};

export function SaveTemplateDialog({ graph, defaultName, onClose, onSaved }: {
  graph: { nodes: unknown[]; edges: unknown[] }; defaultName: string; onClose: () => void; onSaved: (t: Template) => void;
}) {
  const [name, setName] = useState(defaultName === 'Untitled pipeline' ? '' : defaultName);
  const [description, setDescription] = useState('');
  const [category, setCategory] = useState('');
  const [inputs, setInputs] = useState<InferredInput[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    packsApi.inferTemplate(graph).then(setInputs).catch(e => { setInputs([]); setError((e as Error).message); });
  }, [graph]);

  const set = (i: number, patch: Partial<InferredInput>) => setInputs(xs => xs && xs.map((x, k) => (k === i ? { ...x, ...patch } : x)));

  const save = async () => {
    if (!inputs) return;
    const chosen = inputs.filter(i => i.use);
    // a column list needs its dataset input: tick it along
    const keys = new Set(chosen.map(i => i.key));
    const needed = chosen.filter(i => i.from_input && !keys.has(i.from_input)).map(i => i.from_input!);
    const all = inputs.filter(i => i.use || needed.includes(i.key));   // the backend drops "use"
    setBusy(true); setError(null);
    try { onSaved(await packsApi.saveTemplate({ name, description, category, graph, inputs: all })); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };

  return (
    <Dialog title="Save as template" context="Reuse this pipeline: whoever opens the template fills in the inputs you tick"
      onClose={onClose} busy={busy} width={620}
      footer={<>
        <button style={btn()} onClick={onClose} disabled={busy}>Cancel</button>
        <button style={btn('primary', busy || !name.trim() || !inputs)} disabled={busy || !name.trim() || !inputs} onClick={save}>
          {busy && <Loader2 size={13} className="spin" />} Save template
        </button>
      </>}>
      <div style={{ display: 'grid', gap: 12 }}>
        <div>
          <span style={label}>Name</span>
          <input name="savetemplate-e-g-reaction-time" style={input} value={name} onChange={e => setName(e.target.value)} placeholder="e.g. Reaction time by sleep group" autoFocus />
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: '2fr 1fr', gap: 10 }}>
          <div>
            <span style={label}>Description</span>
            <input name="savetemplate-what-it-computes-and" style={input} value={description} onChange={e => setDescription(e.target.value)} placeholder="What it computes and when to use it" />
          </div>
          <div>
            <span style={label}>Category</span>
            <input name="savetemplate-my-templates" style={input} value={category} onChange={e => setCategory(e.target.value)} placeholder="My templates" />
          </div>
        </div>
        <div>
          <div className="label-caps" style={{ marginBottom: 6 }}>Inputs</div>
          {!inputs ? <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}><Loader2 size={12} className="spin" /> Reading the pipeline…</div>
            : !inputs.length ? <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}>This pipeline has no settings to turn into inputs; it is saved as it is.</div>
            : (
              <div className="list-rows" style={{ maxHeight: 300, overflowY: 'auto' }}>
                {inputs.map((i, k) => (
                  <div key={i.key} style={{ display: 'grid', gridTemplateColumns: '20px 1fr 70px', gap: 8, alignItems: 'center', padding: '6px 10px' }}>
                    <input name="savetemplate-use" type="checkbox" checked={i.use} onChange={e => set(k, { use: e.target.checked })} aria-label={`Use ${i.label} as an input`} />
                    <div style={{ minWidth: 0 }}>
                      <input name="savetemplate-input-label" value={i.label} onChange={e => set(k, { label: e.target.value })} disabled={!i.use} aria-label="Input label"
                        style={{ ...input, height: 26, fontSize: 12.5, opacity: i.use ? 1 : 0.6 }} />
                      {i.help && <div style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 2 }}>{i.help}</div>}
                    </div>
                    <span style={{ fontSize: 12, color: 'var(--text-3)', textAlign: 'right' }}>{KIND[i.kind] ?? i.kind}</span>
                  </div>
                ))}
              </div>
            )}
          <div style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 6 }}>
            Current values become the defaults. Column inputs list the columns of the dataset chosen for them.
          </div>
        </div>
        {error && <div style={errorBox}>{error}</div>}
      </div>
    </Dialog>
  );
}
