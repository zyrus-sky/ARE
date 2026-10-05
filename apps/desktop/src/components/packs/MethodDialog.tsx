/**
 * Implementing a method a paper describes (implementation_plan.md §17, services/packs/methods.py): progress while the
 * model describes the method and writes the tool and the sandbox checks it; then the review: each equation of the
 * paper next to the code that implements it, every check with where its expected result comes from, the warnings and
 * the code. Nothing is installed until the user approves.
 */
import { useEffect, useState } from 'react';
import { Check, FileText, Loader2, Plus, Quote, X } from 'lucide-react';
import type { IntakeJob } from '../../../../../packages/types/src/block';
import { btn, errorBox, input, label } from '../data-sources/styles';
import { intakeApi, looksLikePaper, paperTitle } from '../flow/assistApi';
import { Dialog } from '../ui/Dialog';
import { Stepper } from '../ui/Stepper';
import { packsApi, type MethodCase, type MethodJob } from './packsApi';
import { PassMark } from './TailorDialog';
import { Trust } from './Trust';

const RUNNING = (j: MethodJob | null) => !!j && (j.status === 'queued' || j.status === 'running');
const KIND_LABEL: Record<string, string> = { formula: 'Formula', algorithm: 'Algorithm', physics: 'Physics model', ml_training: 'Network fine-tuning' };
const CASE_LABEL: Record<MethodCase['kind'], string> = {
  paper_example: 'From the paper', special_case: 'Special case', invariant: 'Always holds', derived: 'Check (not the paper’s number)',
};

export function MethodDialog({ jobId, start, onClose, onAddToCanvas, placedByAssistant }: {
  jobId?: string | null;
  start?: { paperJob?: string; title?: string; focus?: string };
  onClose: () => void;
  onAddToCanvas?: (nodeType: string) => void;
  placedByAssistant?: boolean;   // a missing step of a paper: the assistant places the node once it is approved (§18)
}) {
  const [job, setJob] = useState<MethodJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { if (jobId) packsApi.method(jobId).then(setJob).catch(e => setError((e as Error).message)); }, [jobId]);
  useEffect(() => {
    if (!job || !RUNNING(job)) return;
    const t = setInterval(() => packsApi.method(job.id).then(setJob).catch(e => setError((e as Error).message)), 1500);
    return () => clearInterval(t);
  }, [job]);

  const decide = async (decision: 'approve' | 'reject') => {
    if (!job) return;
    setBusy(true); setError(null);
    try { setJob(await packsApi.reviewMethod(job.id, decision)); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };

  return (
    <Dialog title={job?.name ?? job?.method?.name ?? 'Implement a method from a paper'}
      context={job ? `From “${job.paper_title}”` : 'For papers that describe a method without code: formulas, algorithms, physical models, fine-tuning'}
      onClose={onClose} width="min(1180px, 94vw)" height="min(820px, 92vh)" flush>
      <aside style={{ width: 330, flexShrink: 0, borderRight: '1px solid var(--line-strong)', background: 'var(--surface-2)', padding: 16, overflowY: 'auto', display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 14, alignContent: 'start' }}>
        {!job ? <StartForm start={start} onStarted={setJob} /> : (
          <>
            <div style={{ fontSize: 12.5, color: 'var(--text-2)', lineHeight: 1.5 }}>
              <div style={{ display: 'flex', gap: 6, alignItems: 'baseline' }}><FileText size={13} style={{ flexShrink: 0, transform: 'translateY(2px)' }} /><span>{job.paper_title}</span></div>
              {job.focus && <div style={{ marginTop: 4, color: 'var(--text-3)' }}>Asked for: {job.focus}</div>}
            </div>
            <Stepper steps={job.stages} />
            {job.status === 'failed' && <div style={errorBox}>{job.error}</div>}
            {job.status === 'approved' && (
              <div style={{ display: 'grid', gap: 8, fontSize: 12.5 }}>
                <div style={{ color: 'var(--success)', display: 'flex', gap: 6, alignItems: 'center' }}><Check size={14} /> Installed in My methods</div>
                {placedByAssistant ? <div style={{ color: 'var(--text-2)' }}>The assistant places it in the pipeline and connects it.</div>
                  : onAddToCanvas && job.tool_id && <button style={btn('primary')} onClick={() => onAddToCanvas(`tool:methods.${job.tool_id}`)}><Plus size={13} /> Add it to the canvas</button>}
              </div>
            )}
            {job.status === 'rejected' && <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}>Rejected: nothing was installed.</div>}
            {job.status === 'covered' && job.covered_by && (
              <div style={{ display: 'grid', gap: 8, fontSize: 12.5 }}>
                <div style={{ color: 'var(--success)', display: 'flex', gap: 6, alignItems: 'center' }}><Check size={14} /> Already a node: {job.covered_by.label}</div>
                <div style={{ color: 'var(--text-2)', lineHeight: 1.5 }}>{job.covered_by.reason} Nothing new was written.</div>
                {placedByAssistant ? <div style={{ color: 'var(--text-2)' }}>The assistant uses it in the pipeline.</div>
                  : onAddToCanvas && <button style={btn('primary')} onClick={() => onAddToCanvas(job.covered_by!.node)}><Plus size={13} /> Add it to the canvas</button>}
              </div>
            )}
            {job.backend && <div className="num" style={{ fontSize: 12, color: 'var(--text-3)' }}>{job.backend}{job.attempts > 1 ? ` · ${job.attempts} attempts` : ''}</div>}
          </>
        )}
        {error && <div style={errorBox}>{error}</div>}
      </aside>

      <main style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
        <div style={{ flex: 1, minHeight: 0, overflowY: 'auto', padding: '18px 24px', display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 22, alignContent: 'start' }}>
          {!job?.method ? (
            <div style={{ color: 'var(--text-3)', fontSize: 13, lineHeight: 1.6, maxWidth: '70ch' }}>
              {RUNNING(job) ? 'The method appears here once the paper has been read.' :
                <>ARE reads the paper, describes the method (its equations, inputs, settings and outputs) and writes it as a tool.
                  The tool is checked in the sandbox against results the paper reports, against cases that follow from its
                  equations, and against properties that always hold. You see every equation next to the code that implements
                  it before anything is installed.</>}
            </div>
          ) : <Review job={job} />}
        </div>
        {job?.status === 'review' && (
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', padding: '12px 24px', borderTop: '1px solid var(--line)', background: 'var(--surface-2)' }}>
            <span style={{ fontSize: 12.5, color: 'var(--text-2)', marginRight: 'auto', display: 'flex', gap: 8, alignItems: 'center' }}>
              Installs as {job.trust && <Trust level={job.trust} />}
              {job.trust === 'failed' && <span style={{ color: 'var(--danger)' }}>some checks fail</span>}
            </span>
            <button style={btn('ghost', busy)} disabled={busy} onClick={() => decide('reject')}><X size={13} /> Reject</button>
            <button style={btn('primary', busy)} disabled={busy} onClick={() => decide('approve')}><Check size={13} /> Approve and install</button>
          </div>
        )}
      </main>
    </Dialog>
  );
}

/** Choosing the paper (a Library paper, a PDF or a link) and, optionally, which method of it to implement. */
function StartForm({ start, onStarted }: { start?: { paperJob?: string; title?: string; focus?: string }; onStarted: (j: MethodJob) => void }) {
  const [papers, setPapers] = useState<IntakeJob[] | null>(null);
  const [paperJob, setPaperJob] = useState(start?.paperJob ?? '');
  const [link, setLink] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [focus, setFocus] = useState(start?.focus ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { intakeApi.list().then(setPapers).catch(() => setPapers([])); }, []);

  const go = async () => {
    setBusy(true); setError(null);
    try {
      const id = file ? (await intakeApi.fromPdf(file)).id : link.trim() ? (await intakeApi.fromQuery(link.trim())).id : paperJob;
      if (!id) throw new Error('Choose a paper');
      onStarted(await packsApi.implement(id, focus));
    } catch (e) { setError((e as Error).message); setBusy(false); }
  };

  return (
    <div style={{ display: 'grid', gap: 12 }}>
      <div>
        <span style={label}>Paper from the Library</span>
        <select name="method-paperjob" style={input} value={paperJob} onChange={e => { setPaperJob(e.target.value); setLink(''); setFile(null); }} disabled={!papers}>
          <option value="">{papers ? 'Choose a paper' : 'Loading…'}</option>
          {start?.paperJob && !papers?.some(p => p.id === start.paperJob) && <option value={start.paperJob}>{start.title ?? start.paperJob}</option>}
          {papers?.map(p => <option key={p.id} value={p.id}>{paperTitle(p)}</option>)}
        </select>
      </div>
      <div>
        <span style={label}>Or a link (arXiv, DOI) or a PDF</span>
        <input name="method-https-arxiv-org-abs" style={input} value={link} onChange={e => { setLink(e.target.value); setPaperJob(''); setFile(null); }} placeholder="https://arxiv.org/abs/…" />
        {link.trim() && !looksLikePaper(link) && <div style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 3 }}>Not a link ARE recognises; it will be searched as a title.</div>}
        <label style={{ ...btn(), marginTop: 6, width: '100%' }}>
          <input name="method-file" type="file" accept="application/pdf,.pdf" hidden onChange={e => { const f = e.target.files?.[0]; if (f) { setFile(f); setLink(''); setPaperJob(''); } }} />
          {file ? file.name : 'Upload a PDF'}
        </label>
      </div>
      <div>
        <span style={label}>Which method (optional)</span>
        <textarea name="method-e-g-the-estimator" style={{ ...input, height: 'auto', padding: '6px 8px', minHeight: 70, resize: 'vertical' }} value={focus} onChange={e => setFocus(e.target.value)}
          placeholder="e.g. the estimator in Section 3, Eq. 7; or the damping model" />
      </div>
      <div style={{ fontSize: 12, color: 'var(--text-3)', lineHeight: 1.5 }}>
        The paper's text goes to agy (Google). Fine-tuning methods are written but not tested: they may be too heavy for this computer.
      </div>
      <button style={btn('primary', busy || (!paperJob && !link.trim() && !file))} disabled={busy || (!paperJob && !link.trim() && !file)} onClick={go}>
        {busy && <Loader2 size={13} className="spin" />} Implement the method
      </button>
      {error && <div style={errorBox}>{error}</div>}
    </div>
  );
}

function Review({ job }: { job: MethodJob }) {
  const m: NonNullable<MethodJob['method']> = job.method ?? {};
  const results = new Map((job.tests?.cases ?? []).map(c => [c.case, c]));
  const used = new Set<string>();
  const mapFor = (label: string) => {
    const hit = job.equation_map.find(e => e.equation.trim().toLowerCase() === label.trim().toLowerCase());
    if (hit) used.add(hit.equation);
    return hit;
  };
  return (
    <>
      <div>
        <div className="num" style={{ fontSize: 12.5, color: 'var(--text-3)' }}>
          {KIND_LABEL[job.kind ?? ''] ?? job.kind} · runs on {job.runtime?.replace('/', ' pack, ')} runtime{job.tool_id ? ` · node “${job.name}”` : ''}
        </div>
        {m.summary && <p style={{ fontSize: 13.5, lineHeight: 1.55, margin: '6px 0 0', maxWidth: '80ch' }}>{m.summary}</p>}
        {job.summary && <p style={{ fontSize: 13, lineHeight: 1.55, margin: '6px 0 0', color: 'var(--text-2)', maxWidth: '80ch' }}>{job.summary}</p>}
      </div>
      {job.warnings.map(w => (
        <div key={w} style={{ ...errorBox, color: 'var(--warning)', background: 'var(--warning-soft)', border: '1px solid color-mix(in srgb, var(--warning) 40%, transparent)' }}>{w}</div>
      ))}

      <Section title="Equations and the code that implements them" count={m.equations?.length}>
        <div className="list-rows">
          {(m.equations ?? []).map(eq => {
            const hit = mapFor(eq.label);
            return (
              <div key={eq.label + eq.latex} style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)', gap: 14, padding: '10px 14px' }}>
                <div>
                  <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-2)' }}>{eq.label}</div>
                  <pre style={pre}>{eq.latex}</pre>
                  {eq.meaning && <div style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 4, lineHeight: 1.45 }}>{eq.meaning}</div>}
                </div>
                <div>
                  <div style={{ fontSize: 12, color: hit ? (hit.found ? 'var(--text-2)' : 'var(--warning)') : 'var(--text-3)' }}>
                    {!job.code ? 'The code is being written' : hit ? (hit.found ? 'In the code' : 'Shown by the model but not found verbatim in the code') : 'No code linked to this equation'}
                  </div>
                  {hit && <pre style={pre}>{hit.code}</pre>}
                </div>
              </div>
            );
          })}
        </div>
        {job.equation_map.filter(e => !used.has(e.equation)).map(e => (
          <div key={e.equation} style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 6 }}>{e.equation}: <code>{e.code.slice(0, 160)}</code></div>
        ))}
      </Section>

      <Section title="Checks" count={job.cases.length}>
        {job.kind === 'ml_training' ? <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}>Not tested (see the warning above).</div> : (
          <div className="list-rows">
            {job.cases.map(c => {
              const r = results.get(c.id);
              return (
                <div key={c.id} style={{ padding: '9px 14px', fontSize: 12.5, display: 'grid', gap: 4 }}>
                  <div style={{ display: 'flex', gap: 8, alignItems: 'baseline' }}>
                    {r ? <PassMark pass={r.status === 'pass'} /> : <span style={{ width: 12 }} />}
                    <span style={{ fontWeight: 600 }}>{CASE_LABEL[c.kind] ?? c.kind}</span>
                    {c.source && <span style={{ color: 'var(--text-3)' }}>{c.source}</span>}
                    <span style={{ marginLeft: 'auto', color: 'var(--text-3)' }} className="mono">{c.id}</span>
                  </div>
                  <div style={{ color: 'var(--text-2)', paddingLeft: 20 }}>{c.description}</div>
                  {c.quote && (
                    <div style={{ paddingLeft: 20, display: 'flex', gap: 6, color: 'var(--text-2)' }}>
                      <Quote size={12} style={{ flexShrink: 0, marginTop: 3, color: 'var(--text-3)' }} />
                      <span style={{ fontStyle: 'italic' }}>{c.quote}</span>
                      {c.verified && <span style={{ color: 'var(--success)', whiteSpace: 'nowrap' }}>found in the paper</span>}
                    </div>
                  )}
                  {c.note && <div style={{ paddingLeft: 20, color: 'var(--text-3)' }}>{c.note}</div>}
                  {r?.problems.map(p => <div key={p} style={{ paddingLeft: 20, color: 'var(--danger)' }}>{p}</div>)}
                </div>
              );
            })}
            {!job.cases.length && <div style={{ padding: '9px 14px', fontSize: 12.5, color: 'var(--text-3)' }}>No checks: the tool would be untested.</div>}
          </div>
        )}
        {Object.keys(job.dropped).length > 0 && (
          <div style={{ marginTop: 8, fontSize: 12.5, color: 'var(--text-3)' }}>
            <div className="label-caps" style={{ marginBottom: 2 }}>Not used</div>
            {Object.entries(job.dropped).map(([id, why]) => <div key={id}><span className="mono">{id}</span>: {why}</div>)}
          </div>
        )}
      </Section>

      {(m.assumptions?.length ?? 0) > 0 && (
        <Section title="Assumptions">
          <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12.5, color: 'var(--text-2)', lineHeight: 1.55 }}>{m.assumptions!.map(a => <li key={a}>{a}</li>)}</ul>
        </Section>
      )}

      {job.code && (
        <Section title="Code (main.py)">
          <pre style={{ ...pre, maxHeight: 420, overflow: 'auto', padding: 12 }}>{job.code}</pre>
        </Section>
      )}
    </>
  );
}

function Section({ title, count, children }: { title: string; count?: number; children: React.ReactNode }) {
  return (
    <section>
      <div style={{ display: 'flex', gap: 8, alignItems: 'baseline', marginBottom: 8 }}>
        <h3 className="label-caps">{title}</h3>
        {count != null && <span className="num" style={{ fontSize: 12, color: 'var(--text-3)' }}>{count}</span>}
      </div>
      {children}
    </section>
  );
}

const pre: React.CSSProperties = {
  margin: '4px 0 0', padding: '6px 8px', fontSize: 12, lineHeight: 1.5, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere',
  background: 'var(--surface-2)', border: '1px solid var(--line)', borderRadius: 'var(--radius-control)', color: 'var(--text)',
};
