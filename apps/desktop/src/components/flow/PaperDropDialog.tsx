/** A paper dropped on the Canvas (a PDF or a link): build its analysis as a pipeline with the assistant, or use its
 *  code as a block through the Library. Nothing is sent until the user chooses. */
import { useState } from 'react';
import { Loader2 } from 'lucide-react';
import type { DatasetInfo } from '../../../../../packages/types/src/dataset';
import { btn, errorBox, input, label } from '../data-sources/styles';
import { Dialog } from '../ui/Dialog';
import { intakeApi } from './assistApi';

export type DroppedPaper = { file?: File; query?: string };
type Route = 'methods' | 'implement' | 'code';

export function PaperDropDialog({ paper, datasets, onClose, onBuild, onUseCode, onImplement }: {
  paper: DroppedPaper; datasets: DatasetInfo[]; onClose: () => void;
  onBuild: (p: { job_id: string; title: string }, message: string, datasetIds: string[] | null) => void;
  onUseCode: (jobId: string) => void;
  onImplement: (jobId: string, focus: string) => void;
}) {
  const [route, setRoute] = useState<Route>('methods');
  const [dataset, setDataset] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const title = paper.file?.name ?? paper.query ?? 'paper';

  const start = async () => {
    setBusy(true); setError(null);
    try {
      const job = paper.file ? await intakeApi.fromPdf(paper.file) : await intakeApi.fromQuery(paper.query!);
      if (route === 'code') onUseCode(job.id);
      else if (route === 'implement') onImplement(job.id, note.trim());
      else onBuild({ job_id: job.id, title }, note.trim(), dataset ? [dataset] : null);
    } catch (e) { setError((e as Error).message); setBusy(false); }
  };

  return (
    <Dialog title="Use this paper" context={title} onClose={onClose} busy={busy} width={540}
      footer={<>
        <button style={btn()} onClick={onClose} disabled={busy}>Cancel</button>
        <button style={btn('primary', busy)} disabled={busy} onClick={start}>
          {busy && <Loader2 size={13} className="spin" />} {route === 'methods' ? 'Build the pipeline' : route === 'implement' ? 'Implement the method' : 'Open in the Library'}
        </button>
      </>}>
      <div role="radiogroup" aria-label="How to use the paper" style={{ display: 'grid', gap: 8 }}>
        <Choice on={route === 'methods'} onPick={() => setRoute('methods')} title="Build a pipeline from its methods"
          text="The assistant builds the paper's analysis from existing nodes, applied to your data. Steps no node can do are then implemented as new nodes for you to approve, and placed in the pipeline." />
        <Choice on={route === 'implement'} onPick={() => setRoute('implement')} title="Implement its method as a new node"
          text="For a method no node does yet: ARE first checks the existing nodes, then writes it from the paper's equations, checks it against results the paper reports, and shows you each equation next to its code." />
        <Choice on={route === 'code'} onPick={() => setRoute('code')} title="Use its code as a block"
          text="The Library finds the paper's code and weights, builds them in the sandbox and turns them into a node." />
      </div>
      {route === 'implement' && (
        <div style={{ marginTop: 14 }}>
          <span style={label}>Which method (optional)</span>
          <input name="paperdrop-e-g-the-estimator" style={input} value={note} onChange={e => setNote(e.target.value)} placeholder="e.g. the estimator in Section 3 (Eq. 7)" />
          <div style={{ fontSize: 12, color: 'var(--text-3)', lineHeight: 1.5, marginTop: 6 }}>
            The paper's text goes to agy (Google). Fine-tuning methods are written but not tested: they may be too heavy for this computer.
          </div>
        </div>
      )}
      {route === 'methods' && (
        <div style={{ display: 'grid', gap: 10, marginTop: 14 }}>
          <div>
            <span style={label}>Data to apply it to</span>
            <select name="paperdrop-dataset" style={input} value={dataset} onChange={e => setDataset(e.target.value)}>
              <option value="">Let the assistant choose (or leave it for me to set)</option>
              {datasets.map(d => <option key={d.id} value={d.id}>{d.name} ({d.row_count.toLocaleString()} rows)</option>)}
            </select>
          </div>
          <div>
            <span style={label}>Anything to focus on (optional)</span>
            <input name="paperdrop-e-g-only-the" style={input} value={note} onChange={e => setNote(e.target.value)} placeholder="e.g. only the primary outcome; use my column 'rt' for reaction time" />
          </div>
          <div style={{ fontSize: 12, color: 'var(--text-3)', lineHeight: 1.5 }}>
            The paper's text, and your datasets' column names, types and a few example values, go to agy (Google), as they
            do for Ask. Rows are not sent.
          </div>
        </div>
      )}
      {error && <div style={{ ...errorBox, marginTop: 12 }}>{error}</div>}
    </Dialog>
  );
}

function Choice({ on, onPick, title, text }: { on: boolean; onPick: () => void; title: string; text: string }) {
  return (
    <button role="radio" aria-checked={on} onClick={onPick}
      style={{ display: 'grid', gridTemplateColumns: '18px 1fr', gap: 8, textAlign: 'left', padding: '10px 12px', cursor: 'pointer', font: 'inherit', color: 'var(--text)',
               background: on ? 'var(--accent-soft)' : 'var(--surface)', border: `1px solid ${on ? 'var(--accent)' : 'var(--line-strong)'}`, borderRadius: 'var(--radius-panel)' }}>
      <span style={{ width: 14, height: 14, marginTop: 2, borderRadius: '50%', border: `1.5px solid ${on ? 'var(--accent)' : 'var(--line-control)'}`,
                     display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        {on && <span style={{ width: 6, height: 6, borderRadius: '50%', background: 'var(--accent)' }} />}
      </span>
      <span><span style={{ display: 'block', fontSize: 13, fontWeight: 600 }}>{title}</span>
        <span style={{ display: 'block', fontSize: 12.5, color: 'var(--text-2)', marginTop: 2, lineHeight: 1.45 }}>{text}</span></span>
    </button>
  );
}
