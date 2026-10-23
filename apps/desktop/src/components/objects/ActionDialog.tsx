/** The settings of a block or tool before it runs on an object: the Canvas's own fields, with column pickers listing
 *  the columns of the dataset the object feeds it. */
import { useState } from 'react';
import { Loader2, Play } from 'lucide-react';
import type { DatasetInfo } from '../../../../../packages/types/src/dataset';
import { btn, errorBox } from '../data-sources/styles';
import type { NodeSpec } from '../flow/flowApi';
import { ParamField } from '../flow/ParamField';
import { Dialog } from '../ui/Dialog';
import type { ObjAction, ObjDetail } from './objectsApi';

export function ActionDialog({ action, spec, detail, datasets, onClose, onRun }: {
  action: ObjAction; spec: NodeSpec; detail: ObjDetail; datasets: DatasetInfo[]; onClose: () => void;
  onRun: (params: Record<string, unknown>) => Promise<void>;
}) {
  // a connector's settings start from the object's own properties (where it is, the period studied)
  const [params, setParams] = useState<Record<string, unknown>>(() => Object.fromEntries(spec.params.map(p => {
    const prop = action.fills?.[p.key];
    const v = prop ? detail.properties[prop]?.value : undefined;
    return [p.key, v ?? p.default];
  })));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // the columns a parameter refers to: those of the dataset feeding its input port
  const columnsFor = (port: string) => {
    const prop = detail.properties[action.inputs[port]?.property ?? ''];
    return prop?.type === 'Dataset' ? datasets.find(d => d.id === prop.value)?.columns : undefined;
  };
  const missing = spec.params.filter(p => p.required && (params[p.key] == null || params[p.key] === '' || (Array.isArray(params[p.key]) && !(params[p.key] as unknown[]).length)));
  const run = async () => {
    setBusy(true); setError(null);
    try { await onRun(params); onClose(); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Dialog title={action.label} context={`On ${detail.label}: ${[...Object.entries(action.inputs).map(([port, how]) => `${how.property} → ${port}`),
      ...Object.entries(action.fills ?? {}).map(([param, prop]) => `${prop} → ${param}`)].join(', ')}`}
      width={560} onClose={onClose} busy={busy}
      footer={<>
        <button style={btn('ghost', busy)} disabled={busy} onClick={onClose}>Cancel</button>
        <button style={btn('primary', busy || missing.length > 0)} disabled={busy || missing.length > 0} onClick={run}>
          {busy ? <Loader2 size={13} className="spin" /> : <Play size={13} />} Run
        </button>
      </>}>
      <div style={{ display: 'grid', gap: 12 }}>
        {spec.description && <div style={{ fontSize: 12.5, color: 'var(--text-2)' }}>{spec.description}</div>}
        {spec.params.map(p => (
          <div key={p.key} style={{ display: 'grid', gap: 4 }}>
            {p.type !== 'boolean' && <span style={{ fontSize: 12, fontWeight: 600 }}>{p.label}{p.required ? ' *' : ''}</span>}
            <ParamField spec={p} value={params[p.key]} columns={columnsFor(p.port)} datasets={datasets} onChange={v => setParams(x => ({ ...x, [p.key]: v }))} />
            {p.help && <span style={{ fontSize: 11.5, color: 'var(--text-3)' }}>{p.help}</span>}
          </div>
        ))}
        {missing.length > 0 && <div style={{ fontSize: 12, color: 'var(--text-3)' }}>Needed: {missing.map(p => p.label).join(', ')}</div>}
        {error && <div style={errorBox}>{error}</div>}
      </div>
    </Dialog>
  );
}
