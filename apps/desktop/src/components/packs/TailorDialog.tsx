/** Tailor a pack tool: the agent writes a changed copy, the sandbox runs the original's golden tests that should still
 *  hold, and nothing is installed until the user approves the diff (services/packs/tailor.py). */
import { useCallback, useEffect, useState } from 'react';
import { Check, Loader2, X } from 'lucide-react';
import { btn, errorBox, input as inputStyle } from '../data-sources/styles';
import { packsApi, type PackTool, type TailorJob } from './packsApi';
import { Trust } from './Trust';
import { Dialog } from '../ui/Dialog';
import { Segmented } from '../ui/Segmented';

interface Props {
  tool: PackTool;
  initialRequest?: string;
  onClose: () => void;
  onInstalled: () => void;
}

const RUNNING = (j: TailorJob | null) => !!j && (j.status === 'queued' || j.status === 'running');

/** A unified diff, coloured by line. */
export function DiffView({ text }: { text: string }) {
  if (!text) return <div style={{ fontSize: 12, color: 'var(--text-3)', padding: 10 }}>No changes in this file.</div>;
  return (
    <pre style={{ margin: 0, padding: '8px 0', fontSize: 12, lineHeight: 1.5, overflow: 'auto', background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)', maxHeight: '100%' }}>
      {text.split('\n').map((line, i) => {
        const color = line.startsWith('+++') || line.startsWith('---') ? 'var(--text-3)'
          : line.startsWith('+') ? 'var(--success)' : line.startsWith('-') ? 'var(--danger)' : line.startsWith('@@') ? 'var(--accent)' : 'var(--text-2)';
        const bg = line.startsWith('+') && !line.startsWith('+++') ? 'var(--success-soft)' : line.startsWith('-') && !line.startsWith('---') ? 'var(--danger-soft)' : 'transparent';
        return <div key={i} style={{ color, background: bg, whiteSpace: 'pre', padding: '0 10px' }}>{line || ' '}</div>;
      })}
    </pre>
  );
}

export function TailorDialog({ tool, initialRequest, onClose, onInstalled }: Props) {
  const [request, setRequest] = useState(initialRequest ?? '');
  const [job, setJob] = useState<TailorJob | null>(null);
  const [past, setPast] = useState<TailorJob[]>([]);
  const [file, setFile] = useState('main.py');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { packsApi.tailorJobs(tool.key).then(setPast).catch(() => undefined); }, [tool.key]);
  useEffect(() => {
    if (!job || !RUNNING(job)) return;
    const t = setInterval(() => packsApi.tailorJob(job.id).then(setJob).catch(e => setError((e as Error).message)), 2000);
    return () => clearInterval(t);
  }, [job]);

  const propose = async () => {
    setError(null);
    try { setJob(await packsApi.tailor(tool.key, request)); } catch (e) { setError((e as Error).message); }
  };
  const decide = useCallback(async (decision: 'approve' | 'reject') => {
    if (!job) return;
    setBusy(true);
    try {
      const j = await packsApi.review(job.id, decision);
      setJob(j);
      if (decision === 'approve') onInstalled();
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }, [job, onInstalled]);

  const review = job?.status === 'review';
  return (
    <Dialog title={`Tailor “${tool.name}”`} context="The agent writes a changed copy; nothing is installed until you approve it"
      onClose={onClose} width="min(1160px, 94vw)" height="min(780px, 90vh)" flush>
      <aside style={{ width: 340, flexShrink: 0, borderRight: '1px solid var(--line-strong)', background: 'var(--surface-2)', padding: 16, overflowY: 'auto', overflowX: 'hidden', display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 12, alignContent: 'start' }}>
        <div style={{ fontSize: 12, color: 'var(--text-2)', lineHeight: 1.5 }}>{tool.description}</div>
        <div>
          <div style={sectionLabel}>What should it do differently?</div>
          <textarea name="tailor-e-g-also-report" style={{ ...inputStyle, height: 'auto', padding: '6px 8px', minHeight: 110, resize: 'vertical' }} value={request} disabled={RUNNING(job) || review}
            placeholder="e.g. Also report the restricted mean survival time up to a horizon I choose"
            onChange={e => setRequest(e.target.value)} />
          <button style={{ ...btn('primary', !request.trim() || RUNNING(job) || review), marginTop: 8 }}
            disabled={!request.trim() || RUNNING(job) || review} onClick={propose}>
            {RUNNING(job) && <Loader2 size={12} className="spin" />} Propose a change
          </button>
        </div>
        <div style={{ fontSize: 12, color: 'var(--text-3)', lineHeight: 1.5 }}>
          The copy runs in the sandbox on the <code>{tool.runtime}</code> runtime (no network) against the original's golden tests that
          should still hold: {tool.tests.length ? tool.tests.map(c => c.case).join(', ') : 'this tool has none yet'}. The original stays as it is.
        </div>
        {past.length > 0 && (
          <div>
            <div style={sectionLabel}>Earlier requests</div>
            {past.map(p => (
              <button key={p.id} onClick={() => { setJob(p); setRequest(p.request); }} style={pastBtn}>
                <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{p.request}</span>
                <span style={{ fontSize: 11, color: p.status === 'review' ? 'var(--warning)' : p.status === 'approved' ? 'var(--success)' : 'var(--text-3)' }}>{p.status}</span>
              </button>
            ))}
          </div>
        )}
      </aside>
      <main style={{ flex: 1, minWidth: 0, padding: 16, display: 'flex', flexDirection: 'column', gap: 12, overflow: 'hidden' }}>
        {error && <div style={errorBox}>{error}</div>}
        {!job && <div style={{ color: 'var(--text-3)', fontSize: 12.5 }}>Describe the change on the left. The proposal, its test results and the diff appear here.</div>}
        {job && RUNNING(job) && (
          <div style={{ display: 'grid', gap: 4 }}>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13, fontWeight: 600 }}><Loader2 size={13} className="spin" /> {job.stage === 'testing' ? 'Testing the copy in the sandbox' : 'Writing the changed tool'}…</div>
            {job.log.slice(-8).map((l, i) => <div key={i} style={{ fontSize: 12, color: 'var(--text-3)' }}>{l.text}</div>)}
          </div>
        )}
        {job?.status === 'failed' && <div style={errorBox}>{job.error}</div>}
        {job?.status === 'rejected' && <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}>Rejected; nothing was installed. Change the request and propose again.</div>}
        {job?.status === 'approved' && (
          <div style={{ fontSize: 12.5, color: 'var(--success)', display: 'flex', gap: 6, alignItems: 'center' }}>
            <Check size={14} /> Installed as <code>tool:{job.tool.split('.')[0]}.{job.variant_id}</code>: it is in the Packs list and on the Canvas next to the original.
          </div>
        )}
        {job && job.variant_id && job.status !== 'queued' && job.status !== 'running' && job.status !== 'failed' && (
          <>
            <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
              <div className="serif" style={{ fontWeight: 600, fontSize: 16 }}>{job.name} <code style={{ fontSize: 12, color: 'var(--text-3)' }}>{job.variant_id}</code></div>
              {job.trust && <Trust level={job.trust} />}
              <span style={{ fontSize: 12, color: 'var(--text-3)' }}>{job.backend} · {job.attempts} attempt{job.attempts === 1 ? '' : 's'}</span>
            </div>
            {job.summary && <div style={{ fontSize: 12.5, color: 'var(--text-2)', lineHeight: 1.5 }}>{job.summary}</div>}
            <div style={{ display: 'grid', gap: 3 }}>
              {(job.tests?.cases ?? []).map(c => (
                <div key={c.case} style={{ fontSize: 12 }}>
                  <PassMark pass={c.status === 'pass'} /> kept test <b>{c.case}</b>: {c.description}
                  {c.problems.map(p => <div key={p} style={{ color: 'var(--danger)', paddingLeft: 14 }}>{p}</div>)}
                </div>
              ))}
              {Object.entries(job.dropped_cases).map(([c, why]) => (
                <div key={c} style={{ fontSize: 12, color: 'var(--warning)' }}>– test <b>{c}</b> no longer applies: {why}</div>
              ))}
              {job.trust === 'untested' && <div style={{ fontSize: 12, color: 'var(--warning)' }}>No golden test checks this copy: it will be marked untested.</div>}
            </div>
            {Object.keys(job.diff).length > 0 && (
              <div><Segmented label="Changed file" value={file} onChange={setFile} options={Object.keys(job.diff).map(f => [f, f] as [string, string])} /></div>
            )}
            <div style={{ flex: 1, minHeight: 0, overflow: 'auto' }}><DiffView text={job.diff[file] ?? ''} /></div>
            {review && (
              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                <button style={btn('primary', busy)} disabled={busy} onClick={() => decide('approve')}><Check size={12} /> Approve and install</button>
                <button style={btn('ghost', busy)} disabled={busy} onClick={() => decide('reject')}><X size={12} /> Reject</button>
                {job.trust === 'failed' && <span style={{ fontSize: 12, color: 'var(--danger)' }}>Kept tests fail: if you install it anyway it is marked failed.</span>}
              </div>
            )}
          </>
        )}
      </main>
    </Dialog>
  );
}

const sectionLabel: React.CSSProperties = { fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-3)', marginBottom: 6 };
const pastBtn: React.CSSProperties = { width: '100%', display: 'flex', gap: 8, alignItems: 'center', padding: '6px 8px', marginBottom: 4, borderRadius: 'var(--radius-control)', background: 'var(--surface)', border: '1px solid var(--line)', color: 'inherit', cursor: 'pointer', font: 'inherit', fontSize: 12, textAlign: 'left' };

/** A golden-test result mark. */
export function PassMark({ pass }: { pass: boolean }) {
  const Icon = pass ? Check : X;
  return <Icon size={12} strokeWidth={2.25} aria-label={pass ? 'passed' : 'failed'} style={{ color: pass ? 'var(--success)' : 'var(--danger)', verticalAlign: '-2px' }} />;
}
