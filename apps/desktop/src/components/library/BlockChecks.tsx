/**
 * Further checks of a registered block on the user's own data (services/blocks/checks.py, implementation_plan.md
 * §21.12): L2 against the paper's reported metric, a domain-shift check on other data, and a spot-check of a few
 * inputs and outputs side by side. Each runs the block in the sandbox; results are kept with the block.
 */
import { useCallback, useEffect, useState } from 'react';
import { CheckCircle, Circle, FolderUp, Loader2, ThumbsDown, ThumbsUp, XCircle } from 'lucide-react';
import type { WrapJob } from '../../../../../packages/types/src/block';
import { API_BASE, api } from '../../lib/api';
import { btn, errorBox, input } from '../data-sources/styles';
import { flowApi } from '../flow/flowApi';
import { Dialog } from '../ui/Dialog';
import { Stepper } from '../ui/Stepper';

type Kind = 'l2' | 'shift' | 'spot';
interface CheckLevel { status: string; detail: string; at?: string; adapter?: string; files?: number | null; reported?: string | null }
interface SpotPair { n: number; input: string; input_preview: string | null; output_preview: string | null; note: string }
interface SpotResult extends CheckLevel { pairs: SpotPair[]; verdict?: { verdict: 'right' | 'wrong'; note: string; at: string } }
export interface BlockCheckResults { l2?: CheckLevel; shift?: CheckLevel[]; spot?: SpotResult }

const checksApi = {
  start: (id: string, body: { kind: Kind; folder?: string; truth?: string; reported?: string }) =>
    api<WrapJob>(`/api/blocks/registry/${encodeURIComponent(id)}/check`, { method: 'POST', body: JSON.stringify(body) }),
  wraps: () => api<WrapJob[]>('/api/blocks/wraps?limit=100'),
  verdict: (id: string, verdict: 'right' | 'wrong', note: string) =>
    api<SpotResult>(`/api/blocks/registry/${encodeURIComponent(id)}/spot-check`, { method: 'POST', body: JSON.stringify({ verdict, note }) }),
  preview: (id: string, name: string, at?: string) =>
    `${API_BASE}/api/blocks/registry/${encodeURIComponent(id)}/spot/${name}?t=${encodeURIComponent(at ?? '')}`,
};

const TITLE: Record<Kind, string> = {
  l2: "The paper's reported metric (L2)", shift: 'Other data (domain shift)', spot: 'Spot-check',
};
const HELP: Record<Kind, string> = {
  l2: "Upload the paper's evaluation inputs and their ground truth (masks with the same names, or a CSV of boxes). The block's metric is compared with the value the paper reports.",
  shift: 'Upload inputs from your own data (and their ground truth, if you have it). The result is compared with the block on the authors\' example.',
  spot: 'Upload a few inputs (or leave it empty to use the authors\' example). Up to four are run and shown next to their outputs for you to confirm.',
};

function StatusIcon({ status }: { status: string }) {
  if (status === 'pass') return <CheckCircle size={12} color="var(--success)" />;
  if (status === 'fail') return <XCircle size={12} color="var(--danger)" />;
  return <Circle size={12} color="var(--text-3)" />;
}

/** Upload a folder (or files) to ARE; the server path is what a check runs on. */
function FolderPick({ label, value, onChange }: { label: string; value: { folder: string; files: number } | null; onChange: (v: { folder: string; files: number } | null) => void }) {
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pick = (folder: boolean) => {
    const el = document.createElement('input');
    el.type = 'file';
    el.multiple = true;
    if (folder) el.setAttribute('webkitdirectory', '');
    el.onchange = async () => {
      const files = Array.from(el.files ?? []);
      if (!files.length) return;
      setBusy(0); setError(null);
      try { const r = await flowApi.uploadFiles(files, setBusy); onChange({ folder: r.folder, files: r.files }); }
      catch (e) { setError((e as Error).message); }
      finally { setBusy(null); }
    };
    el.click();
  };
  return (
    <div style={{ display: 'grid', gap: 4 }}>
      <div style={{ fontSize: 12, fontWeight: 600 }}>{label}</div>
      <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
        <button style={btn()} onClick={() => pick(true)} disabled={busy !== null}><FolderUp size={12} /> Upload a folder…</button>
        <button style={btn('ghost')} onClick={() => pick(false)} disabled={busy !== null}>Upload files…</button>
        {busy !== null && <span className="num" style={{ fontSize: 12, color: 'var(--text-3)' }}>uploading {Math.round(busy * 100)}%</span>}
        {value && <span style={{ fontSize: 12, color: 'var(--success)' }}>{value.files} file{value.files === 1 ? '' : 's'} uploaded</span>}
        {value && <button style={{ ...btn('ghost'), height: 24 }} onClick={() => onChange(null)}>Clear</button>}
      </div>
      {error && <div style={errorBox}>{error}</div>}
    </div>
  );
}

function StartDialog({ kind, blockId, reportedHint, onClose, onStarted }: { kind: Kind; blockId: string; reportedHint: string; onClose: () => void; onStarted: (j: WrapJob) => void }) {
  const [inputs, setInputs] = useState<{ folder: string; files: number } | null>(null);
  const [truth, setTruth] = useState<{ folder: string; files: number } | null>(null);
  const [reported, setReported] = useState(reportedHint);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const ready = kind === 'spot' || (kind === 'shift' ? !!inputs : !!inputs && !!truth);
  const start = async () => {
    setBusy(true); setError(null);
    try {
      onStarted(await checksApi.start(blockId, { kind, folder: inputs?.folder, truth: truth?.folder, reported: kind === 'l2' ? reported : undefined }));
      onClose();
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Dialog title={TITLE[kind]} context={HELP[kind]} width={560} onClose={onClose} busy={busy}
      footer={<>
        <button style={btn('ghost', busy)} disabled={busy} onClick={onClose}>Cancel</button>
        <button style={btn('primary', busy || !ready)} disabled={busy || !ready} onClick={start}>{busy && <Loader2 size={13} className="spin" />} Run the check</button>
      </>}>
      <div style={{ display: 'grid', gap: 14 }}>
        <FolderPick label={kind === 'l2' ? 'Evaluation inputs' : kind === 'spot' ? 'Inputs (optional)' : 'Inputs'} value={inputs} onChange={setInputs} />
        {kind !== 'spot' && <FolderPick label={kind === 'l2' ? 'Their ground truth' : 'Their ground truth (optional)'} value={truth} onChange={setTruth} />}
        {kind === 'l2' && (
          <label style={{ display: 'grid', gap: 4, fontSize: 12, fontWeight: 600 }}>
            The value the paper reports
            <input name="blockchecks-reported" style={input} value={reported} onChange={e => setReported(e.target.value)} placeholder="e.g. 0.88 or 88.1% (mean Dice, or F1 for detections)" />
          </label>
        )}
        {error && <div style={errorBox}>{error}</div>}
      </div>
    </Dialog>
  );
}

export function BlockChecks({ blockId, adapter, results, reportedHint, onChanged }: {
  blockId: string; adapter: string; results: BlockCheckResults | undefined; reportedHint: string; onChanged: () => void;
}) {
  const [starting, setStarting] = useState<Kind | null>(null);
  const [job, setJob] = useState<WrapJob | null>(null);
  const [note, setNote] = useState('');
  const [error, setError] = useState<string | null>(null);
  const running = !!job && (job.status === 'queued' || job.status === 'running');

  // follow the running check; when it ends, the block's results are read again
  const poll = useCallback(() => checksApi.wraps().then(js => {
    const mine = js.find(j => j.id === job?.id);
    if (!mine) return;
    setJob(mine);
    if (mine.status === 'done' || mine.status === 'failed') onChanged();
  }).catch(() => undefined), [job?.id, onChanged]);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(poll, 1500);
    return () => clearInterval(t);
  }, [running, poll]);

  const stale = (c?: CheckLevel) => c?.adapter && c.adapter !== adapter;
  const when = (c?: CheckLevel) => (c?.at ? c.at.slice(0, 10) : '');
  const spot = results?.spot;
  const verdict = async (v: 'right' | 'wrong') => {
    try { await checksApi.verdict(blockId, v, note); setNote(''); onChanged(); } catch (e) { setError((e as Error).message); }
  };
  const row = (label: string, c?: CheckLevel) => c && (
    <div style={{ display: 'flex', gap: 6, fontSize: 12, alignItems: 'flex-start' }}>
      <span style={{ marginTop: 2 }}><StatusIcon status={c.status} /></span>
      <span style={{ fontWeight: 600, minWidth: 60 }}>{label}</span>
      <span style={{ color: 'var(--text-2)', flex: 1, wordBreak: 'break-word' }}>{c.detail}</span>
      <span style={{ color: 'var(--text-3)', whiteSpace: 'nowrap' }}>{when(c)}{stale(c) ? ' · earlier adapter' : ''}</span>
    </div>
  );

  return (
    <div style={{ display: 'grid', gap: 8 }}>
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
        {(['l2', 'shift', 'spot'] as Kind[]).map(k => (
          <button key={k} style={btn('ghost', running)} disabled={running} onClick={() => setStarting(k)}>{TITLE[k]}…</button>
        ))}
      </div>
      {job && (job.stages?.length ?? 0) > 0 && running && <Stepper steps={job.stages!} />}
      {job?.status === 'failed' && job.error && <div style={errorBox}>{job.error}</div>}
      {row('L2', results?.l2)}
      {(results?.shift ?? []).map((c, k) => <div key={k}>{row(k === 0 ? 'Shift' : '', c)}</div>)}
      {spot && (
        <div style={{ display: 'grid', gap: 6 }}>
          {row('Spot', spot)}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: 8 }}>
            {spot.pairs.map(p => (
              <div key={p.n} style={{ border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)', padding: 6, display: 'grid', gap: 4 }}>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 4 }}>
                  {[p.input_preview, p.output_preview].map((name, i) => name
                    ? <img key={i} src={checksApi.preview(blockId, name, spot.at)} alt={i ? `output for ${p.input}` : p.input}
                        style={{ width: '100%', aspectRatio: '1', objectFit: 'contain', background: '#000', borderRadius: 'var(--radius-control)' }} />
                    : <div key={i} style={{ aspectRatio: '1', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 11.5, color: 'var(--text-3)', background: 'var(--surface-2)', borderRadius: 'var(--radius-control)' }}>no preview</div>)}
                </div>
                <div style={{ fontSize: 11.5, color: 'var(--text-3)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={`${p.input} → ${p.note}`}>{p.input} → {p.note}</div>
              </div>
            ))}
          </div>
          {spot.verdict ? (
            <div style={{ fontSize: 12, color: spot.verdict.verdict === 'right' ? 'var(--success)' : 'var(--danger)' }}>
              You marked these outputs {spot.verdict.verdict === 'right' ? 'right' : 'wrong'} on {spot.verdict.at.slice(0, 10)}{spot.verdict.note ? `: ${spot.verdict.note}` : ''}.
            </div>
          ) : spot.pairs.length > 0 && (
            <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
              <input name="blockchecks-note" style={{ ...input, flex: 1, minWidth: 200 }} value={note} onChange={e => setNote(e.target.value)} placeholder="What you saw (optional)" />
              <button style={btn()} onClick={() => verdict('right')}><ThumbsUp size={12} /> They look right</button>
              <button style={btn()} onClick={() => verdict('wrong')}><ThumbsDown size={12} /> Something is wrong</button>
            </div>
          )}
        </div>
      )}
      {!results?.l2 && !results?.shift?.length && !spot && (
        <div style={{ fontSize: 12, color: 'var(--text-3)' }}>None yet. They run the block in the sandbox on data you upload; the container engine must be running.</div>
      )}
      {error && <div style={errorBox}>{error}</div>}
      {starting && <StartDialog kind={starting} blockId={blockId} reportedHint={reportedHint} onClose={() => setStarting(null)} onStarted={setJob} />}
    </div>
  );
}
