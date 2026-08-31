/** Tailor a pack tool: the agent writes a changed copy, the sandbox runs the original's golden tests that should still
 *  hold, and nothing is installed until the user approves the diff (services/packs/tailor.py). */
import { useCallback, useEffect, useState } from 'react';
import { Check, Loader2, Sparkles, X } from 'lucide-react';
import { btn, errorBox, input as inputStyle } from '../data-sources/styles';
import { packsApi, type PackTool, type TailorJob } from './packsApi';
import { Trust } from './Trust';

interface Props {
  tool: PackTool;
  initialRequest?: string;
  onClose: () => void;
  onInstalled: () => void;
}

const RUNNING = (j: TailorJob | null) => !!j && (j.status === 'queued' || j.status === 'running');

/** A unified diff, coloured by line. */
export function DiffView({ text }: { text: string }) {
  if (!text) return <div style={{ fontSize: 12, color: 'rgba(255,255,255,0.45)', padding: 10 }}>No changes in this file.</div>;
  return (
    <pre style={{ margin: 0, padding: 10, fontSize: 11.5, lineHeight: 1.5, overflow: 'auto', background: '#060912', borderRadius: 8, maxHeight: '100%' }}>
      {text.split('\n').map((line, i) => {
        const color = line.startsWith('+++') || line.startsWith('---') ? 'rgba(255,255,255,0.45)'
          : line.startsWith('+') ? '#86efac' : line.startsWith('-') ? '#fca5a5' : line.startsWith('@@') ? '#7dd3fc' : 'rgba(255,255,255,0.7)';
        const bg = line.startsWith('+') && !line.startsWith('+++') ? 'rgba(52,211,153,0.08)' : line.startsWith('-') && !line.startsWith('---') ? 'rgba(248,113,113,0.08)' : 'transparent';
        return <div key={i} style={{ color, background: bg, whiteSpace: 'pre' }}>{line || ' '}</div>;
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
    <div style={backdrop} onClick={onClose}>
      <div style={dialog} onClick={e => e.stopPropagation()} role="dialog" aria-label="Tailor tool">
        <header style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '14px 18px', borderBottom: '1px solid rgba(255,255,255,0.07)' }}>
          <Sparkles size={15} color="#c4b5fd" />
          <div style={{ fontSize: 15, fontWeight: 800 }}>Tailor “{tool.name}”</div>
          <div style={{ fontSize: 12, color: 'rgba(255,255,255,0.5)' }}>The agent writes a changed copy; you review it before it is installed</div>
          <button onClick={onClose} aria-label="Close" style={{ marginLeft: 'auto', background: 'none', border: 'none', color: 'rgba(255,255,255,0.6)', cursor: 'pointer' }}><X size={16} /></button>
        </header>
        <div style={{ flex: 1, minHeight: 0, display: 'flex' }}>
          <aside style={{ width: 340, flexShrink: 0, borderRight: '1px solid rgba(255,255,255,0.07)', padding: 16, overflowY: 'auto', overflowX: 'hidden', display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 12, alignContent: 'start' }}>
            <div style={{ fontSize: 12, color: 'rgba(255,255,255,0.6)', lineHeight: 1.5 }}>{tool.description}</div>
            <div>
              <div style={sectionLabel}>What should it do differently?</div>
              <textarea style={{ ...inputStyle, width: '100%', boxSizing: 'border-box', minHeight: 110, resize: 'vertical' }} value={request} disabled={RUNNING(job) || review}
                placeholder="e.g. Also report the restricted mean survival time up to a horizon I choose"
                onChange={e => setRequest(e.target.value)} />
              <button style={{ ...btn('primary', !request.trim() || RUNNING(job) || review), marginTop: 8 }}
                disabled={!request.trim() || RUNNING(job) || review} onClick={propose}>
                {RUNNING(job) ? <Loader2 size={12} className="spin" /> : <Sparkles size={12} />} Propose a change
              </button>
            </div>
            <div style={{ fontSize: 11.5, color: 'rgba(255,255,255,0.45)', lineHeight: 1.5 }}>
              The copy runs in the sandbox on the <code>{tool.runtime}</code> runtime (no network) against the original's golden tests that
              should still hold: {tool.tests.length ? tool.tests.map(c => c.case).join(', ') : 'this tool has none yet'}. The original stays as it is.
            </div>
            {past.length > 0 && (
              <div>
                <div style={sectionLabel}>Earlier requests</div>
                {past.map(p => (
                  <button key={p.id} onClick={() => { setJob(p); setRequest(p.request); }} style={pastBtn}>
                    <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{p.request}</span>
                    <span style={{ fontSize: 10.5, color: p.status === 'review' ? '#fbbf24' : p.status === 'approved' ? '#34d399' : 'rgba(255,255,255,0.4)' }}>{p.status}</span>
                  </button>
                ))}
              </div>
            )}
          </aside>
          <main style={{ flex: 1, minWidth: 0, padding: 16, display: 'flex', flexDirection: 'column', gap: 12, overflow: 'hidden' }}>
            {error && <div style={errorBox}>{error}</div>}
            {!job && <div style={{ color: 'rgba(255,255,255,0.45)', fontSize: 12.5 }}>Describe the change on the left. The proposal, its test results and the diff appear here.</div>}
            {job && RUNNING(job) && (
              <div style={{ display: 'grid', gap: 4 }}>
                <div style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13, fontWeight: 600 }}><Loader2 size={13} className="spin" /> {job.stage === 'testing' ? 'Testing the copy in the sandbox' : 'Writing the changed tool'}…</div>
                {job.log.slice(-8).map((l, i) => <div key={i} style={{ fontSize: 11.5, color: 'rgba(255,255,255,0.55)' }}>{l.text}</div>)}
              </div>
            )}
            {job?.status === 'failed' && <div style={errorBox}>{job.error}</div>}
            {job?.status === 'rejected' && <div style={{ fontSize: 12.5, color: 'rgba(255,255,255,0.55)' }}>Rejected; nothing was installed. Change the request and propose again.</div>}
            {job?.status === 'approved' && (
              <div style={{ fontSize: 12.5, color: '#86efac', display: 'flex', gap: 6, alignItems: 'center' }}>
                <Check size={14} /> Installed as <code>tool:{job.tool.split('.')[0]}.{job.variant_id}</code>: it is in the Packs list and on the Canvas next to the original.
              </div>
            )}
            {job && job.variant_id && job.status !== 'queued' && job.status !== 'running' && job.status !== 'failed' && (
              <>
                <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
                  <div style={{ fontWeight: 700, fontSize: 14 }}>{job.name} <code style={{ fontSize: 11, color: 'rgba(255,255,255,0.45)' }}>{job.variant_id}</code></div>
                  {job.trust && <Trust level={job.trust} />}
                  <span style={{ fontSize: 11, color: 'rgba(255,255,255,0.4)' }}>{job.backend} · {job.attempts} attempt{job.attempts === 1 ? '' : 's'}</span>
                </div>
                {job.summary && <div style={{ fontSize: 12.5, color: 'rgba(255,255,255,0.75)', lineHeight: 1.5 }}>{job.summary}</div>}
                <div style={{ display: 'grid', gap: 3 }}>
                  {(job.tests?.cases ?? []).map(c => (
                    <div key={c.case} style={{ fontSize: 11.5 }}>
                      <span style={{ color: c.status === 'pass' ? '#34d399' : '#f87171' }}>{c.status === 'pass' ? '✓' : '✗'}</span> kept test <b>{c.case}</b>: {c.description}
                      {c.problems.map(p => <div key={p} style={{ color: '#fca5a5', paddingLeft: 14 }}>{p}</div>)}
                    </div>
                  ))}
                  {Object.entries(job.dropped_cases).map(([c, why]) => (
                    <div key={c} style={{ fontSize: 11.5, color: '#fbbf24' }}>– test <b>{c}</b> no longer applies: {why}</div>
                  ))}
                  {job.trust === 'untested' && <div style={{ fontSize: 11.5, color: '#fbbf24' }}>No golden test checks this copy: it will be marked untested.</div>}
                </div>
                <div style={{ display: 'flex', gap: 6 }}>
                  {Object.keys(job.diff).map(f => (
                    <button key={f} onClick={() => setFile(f)} style={{ ...btn(), padding: '4px 10px', fontSize: 11.5, ...(file === f ? { color: '#38bdf8', border: '1px solid #38bdf866' } : {}) }}>{f}</button>
                  ))}
                </div>
                <div style={{ flex: 1, minHeight: 0, overflow: 'auto' }}><DiffView text={job.diff[file] ?? ''} /></div>
                {review && (
                  <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                    <button style={btn('primary', busy)} disabled={busy} onClick={() => decide('approve')}><Check size={12} /> Approve and install</button>
                    <button style={btn('ghost', busy)} disabled={busy} onClick={() => decide('reject')}><X size={12} /> Reject</button>
                    {job.trust === 'failed' && <span style={{ fontSize: 11.5, color: '#fca5a5' }}>Kept tests fail: if you install it anyway it is marked failed.</span>}
                  </div>
                )}
              </>
            )}
          </main>
        </div>
      </div>
    </div>
  );
}

const backdrop: React.CSSProperties = { position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.6)', zIndex: 60, display: 'flex', alignItems: 'center', justifyContent: 'center' };
const dialog: React.CSSProperties = {
  width: 'min(1180px, 94vw)', height: 'min(780px, 90vh)', display: 'flex', flexDirection: 'column', background: '#0b1020',
  border: '1px solid rgba(255,255,255,0.1)', borderRadius: 14, color: '#e2e8f0', boxShadow: '0 30px 80px rgba(0,0,0,0.6)', overflow: 'hidden',
};
const sectionLabel: React.CSSProperties = { fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'rgba(255,255,255,0.45)', marginBottom: 6 };
const pastBtn: React.CSSProperties = { width: '100%', display: 'flex', gap: 8, alignItems: 'center', padding: '6px 8px', marginBottom: 4, borderRadius: 7, background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.06)', color: 'inherit', cursor: 'pointer', font: 'inherit', fontSize: 11.5, textAlign: 'left' };
