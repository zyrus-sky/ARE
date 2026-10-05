/**
 * The Canvas assistant (implementation_plan.md §16): a conversation about the pipeline on the canvas. Each message is
 * sent with the canvas as it is now; the backend (services/flow/assist.py, agy first) answers and, for a change,
 * returns a checked (and when possible test-run) pipeline that the Canvas applies node by node, with an Undo.
 * A paper (a PDF, a link or a Library paper) can be attached: the assistant then builds the paper's analysis.
 */
import { useCallback, useEffect, useImperativeHandle, useRef, useState, type Ref } from 'react';
import { ArrowUp, BookOpen, FileText, GitFork, Loader2, Paperclip, Square, SquarePen, Undo2, Upload, X } from 'lucide-react';
import type { DatasetInfo } from '../../../../../packages/types/src/dataset';
import type { IntakeJob } from '../../../../../packages/types/src/block';
import { btn, errorBox } from '../data-sources/styles';
import { Stepper, type Step } from '../ui/Stepper';
import { packsApi, type MethodJob } from '../packs/packsApi';
import {
  assistApi, intakeApi, looksLikePaper, paperTitle, type AssistChange, type AssistTurn, type Conversation, type SendRequest,
} from './assistApi';

const KEY = 'are.assist.conversation';
const EXAMPLES = [
  'Compare the average of a measure between groups and chart it',
  'Why does the last node fail?',
  'Add a filter that keeps only complete rows before the analysis',
];

type Paper = { job_id: string; title: string };
export interface AssistHandle { sendPaper: (paper: Paper, message: string, datasetIds: string[] | null) => void }

interface Props {
  ref?: Ref<AssistHandle>;
  datasets: DatasetInfo[];
  getCanvas: () => Pick<SendRequest, 'graph' | 'states'>;
  onApply: (turnId: string, change: AssistChange) => void;
  onUndo: (turnId: string) => void;
  undoable: Set<string>;
  placing: { turnId: string; done: number; total: number } | null;
  onClose: () => void;
  onImplement?: (paperJob: string, focus: string) => void;   // a step no node can do: implement it from the paper (§17)
  onReview?: (methodJob: string) => void;                     // open a missing step's method job (§18)
}

export function AssistPanel({ ref, datasets, getCanvas, onApply, onUndo, undoable, placing, onClose, onImplement, onReview }: Props) {
  const [conv, setConv] = useState<Conversation | null>(null);
  const [text, setText] = useState('');
  const [scope, setScope] = useState('');
  const [attached, setAttached] = useState<Paper | null>(null);
  const [menu, setMenu] = useState<null | 'menu' | 'library'>(null);
  const [library, setLibrary] = useState<IntakeJob[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const applied = useRef(new Set<string>());
  // §18: nodes for a paper's missing steps are placed by follow-up turns, one at a time, each once
  const followUps = useRef<{ job: string; message: string }[]>([]);
  const convRef = useRef<Conversation | null>(null);
  const sendingRef = useRef(false);
  const flushRef = useRef<() => void>(() => undefined);
  useEffect(() => { convRef.current = conv; });
  const scroller = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const last = conv?.turns[conv.turns.length - 1];
  const working = last?.status === 'working';

  const remember = (c: Conversation) => { try { localStorage.setItem(KEY, c.id); } catch { /* storage unavailable */ } };

  // Reopen the last conversation (its changes are already on the canvas or were undone: never re-applied)
  useEffect(() => {
    let id: string | null = null;
    try { id = localStorage.getItem(KEY); } catch { /* storage unavailable */ }
    if (!id) return;
    assistApi.get(id).then(c => { c.turns.forEach(t => applied.current.add(t.id)); setConv(c); })
      .catch(() => { try { localStorage.removeItem(KEY); } catch { /* storage unavailable */ } });
  }, []);

  // Follow the turn in flight; apply its change once, when it is ready
  const convId = conv?.id;
  useEffect(() => {
    if (!convId || !working) return;
    const t = setInterval(() => {
      assistApi.get(convId).then(c => {
        setConv(c);
        const turn = c.turns[c.turns.length - 1];
        if (turn.status === 'done' && turn.change && !applied.current.has(turn.id)) {
          applied.current.add(turn.id);
          onApply(turn.id, turn.change);
        }
        if (turn.status !== 'working') {
          applied.current.add(turn.id);
          convRef.current = c;
          flushRef.current();            // the next missing step's node, if one is waiting
        }
      }).catch(e => setError((e as Error).message));
    }, 700);
    return () => clearInterval(t);
  }, [convId, working, onApply]);

  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [conv?.updated, conv?.turns.length, placing?.done]);

  const send = useCallback(async (message: string, paper: Paper | null, ids: string[] | null, forJob: string | null = null) => {
    setError(null); setSending(true); sendingRef.current = true;
    try {
      let attach = paper;
      let msg = message.trim();
      if (!attach && looksLikePaper(msg.split(/\s+/)[0] ?? '')) {        // a pasted paper link becomes an attachment
        const link = msg.split(/\s+/)[0];
        const job = await intakeApi.fromQuery(link);
        attach = { job_id: job.id, title: link };
        msg = msg.slice(link.length).trim();
      }
      const body = { message: msg, ...getCanvas(), dataset_ids: ids, paper_job: attach?.job_id ?? null, for_job: forJob };
      let c: Conversation;
      try {
        c = await assistApi.send({ ...body, conversation_id: conv?.id ?? null });
      } catch (e) {
        if (!conv || (e as { status?: number }).status !== 404) throw e;
        c = await assistApi.send(body);       // the conversation was deleted elsewhere: start a new one
      }
      setConv(c); remember(c);
      if (!forJob) { setText(''); setAttached(null); }      // a follow-up never clears what the user is typing
    } catch (e) { setError((e as Error).message); } finally { setSending(false); sendingRef.current = false; }
  }, [conv, getCanvas]);

  const flush = useCallback(() => {
    const c = convRef.current;
    if (sendingRef.current || c?.turns[c.turns.length - 1]?.status === 'working' || !followUps.current.length) return;
    const next = followUps.current.shift()!;
    send(next.message, null, null, next.job);
  }, [send]);
  useEffect(() => { flushRef.current = flush; });

  /** A missing step's node is installed, or an existing node turned out to do it: have the assistant place it, once. */
  const settle = useCallback((job: MethodJob, gap: string) => {
    if (convRef.current?.turns.some(t => t.for_job === job.id) || followUps.current.some(f => f.job === job.id)) return;
    // what each input of the new node expects, so it is connected only where the data fits
    const inputs = (job.manifest?.inputs ?? []).map(p => {
      const cols = job.method?.inputs?.find(i => i.name === p.name)?.columns?.map(c => c.name).filter(Boolean).join(', ');
      return `${p.name}${cols ? ` (a table with columns ${cols})` : ''}${p.doc ? `: ${p.doc}` : ''}`;
    }).join('; ');
    const rule = ' Connect an input only to a node whose output has what it expects; if no node in the pipeline produces it, add the nodes that do, or leave the input unconnected and say what is missing. Keep the rest of the pipeline as it is.';
    const message = job.status === 'covered' && job.covered_by
      ? `Use the existing node "${job.covered_by.label}" (type ${job.covered_by.node}) for this step of the paper's analysis: ${gap} Insert it where that step belongs and connect it.${rule}`
      : `Place the new node "${job.name}" (type tool:methods.${job.tool_id}), which does this step of the paper's analysis: ${gap}${inputs ? ` Its inputs: ${inputs}.` : ''} Insert it where that step belongs and connect it.${rule}`;
    followUps.current.push({ job: job.id, message });
    flush();
  }, [flush]);
  const placedJobs = new Set((conv?.turns ?? []).map(t => t.for_job).filter((j): j is string => !!j));

  useImperativeHandle(ref, () => ({ sendPaper: (paper, message, ids) => { send(message, paper, ids); } }), [send]);

  const submit = () => {
    if (working || sending || (!text.trim() && !attached)) return;
    send(text, attached, scope ? [scope] : null);
  };

  const newConversation = () => {
    if (conv && !working) assistApi.remove(conv.id).catch(() => undefined);
    setConv(null); setError(null);
    try { localStorage.removeItem(KEY); } catch { /* storage unavailable */ }
  };

  const attachPdf = async (file: File) => {
    setMenu(null); setError(null);
    try { const job = await intakeApi.fromPdf(file); setAttached({ job_id: job.id, title: file.name }); }
    catch (e) { setError((e as Error).message); }
  };

  const openLibrary = () => {
    setMenu('library'); setLibrary(null);
    intakeApi.list().then(setLibrary).catch(e => { setLibrary([]); setError((e as Error).message); });
  };

  return (
    <div style={{ height: '100%', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '10px 10px 10px 14px', borderBottom: '1px solid var(--line-strong)' }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontSize: 13.5, fontWeight: 600 }}>Assistant</div>
          <div style={{ fontSize: 12, color: 'var(--text-3)' }}>Builds and changes this pipeline · plans with agy</div>
        </div>
        <button style={{ ...btn('ghost', !conv || working), width: 28, padding: 0 }} disabled={!conv || working} onClick={newConversation}
          title="New conversation" aria-label="New conversation"><SquarePen size={13} /></button>
        <button style={{ ...btn(), width: 28, padding: 0 }} onClick={onClose} title="Close the assistant" aria-label="Close the assistant"><X size={14} /></button>
      </div>

      <div ref={scroller} style={{ flex: 1, minHeight: 0, overflowY: 'auto', padding: '12px 14px', display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 14, alignContent: 'start' }}>
        {!conv?.turns.length && (
          <div style={{ fontSize: 12.5, color: 'var(--text-2)', lineHeight: 1.55 }}>
            Describe what to build or change; the pipeline appears on the canvas, checked and, when it can be, test-run.
            Ask about the pipeline too. To rebuild a paper's analysis, drop its PDF or link on the canvas, or attach it here.
            <div className="label-caps" style={{ margin: '12px 0 4px' }}>For example</div>
            <div style={{ display: 'grid', gap: 2 }}>
              {EXAMPLES.map(x => (
                <button key={x} onClick={() => setText(x)} className="row-hover"
                  style={{ textAlign: 'left', padding: '5px 6px', border: 'none', borderRadius: 'var(--radius-control)', background: 'transparent', color: 'var(--text)', cursor: 'pointer', font: 'inherit' }}>{x}</button>
              ))}
            </div>
          </div>
        )}
        {conv?.turns.map(t => (
          <TurnView key={t.id} turn={t} placing={placing?.turnId === t.id ? placing : null} canUndo={undoable.has(t.id)}
            onUndo={() => onUndo(t.id)} onRetry={() => send(t.message, t.paper, null)}
            onImplement={onImplement && t.paper ? (gap => onImplement(t.paper!.job_id, gap)) : undefined}
            onReview={onReview} onSettled={settle} placed={placedJobs}
            onStop={() => conv && assistApi.cancel(conv.id).catch(e => setError((e as Error).message))} />
        ))}
        {error && <div style={errorBox}>{error}</div>}
      </div>

      <div style={{ borderTop: '1px solid var(--line-strong)', padding: 10, display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 6, position: 'relative' }}>
        {attached && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12.5, padding: '3px 6px', background: 'var(--surface-2)', border: '1px solid var(--line)', borderRadius: 'var(--radius-control)' }}>
            <FileText size={13} color="var(--text-3)" />
            <span style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={attached.title}>{attached.title}</span>
            <button onClick={() => setAttached(null)} aria-label="Remove the paper" style={{ display: 'inline-flex', border: 'none', background: 'transparent', color: 'var(--text-3)', cursor: 'pointer', padding: 2 }}><X size={12} /></button>
          </div>
        )}
        <textarea name="assist-message-to-the-assistant" value={text} onChange={e => setText(e.target.value)} rows={3} aria-label="Message to the assistant"
          placeholder={attached ? 'Optional: what to focus on, which variables to use…' : 'Ask for a change, or about the pipeline. Paste a paper link to build its analysis.'}
          onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(); } }}
          style={{ width: '100%', resize: 'vertical', minHeight: 60, padding: '6px 8px', fontSize: 13, lineHeight: 1.45, color: 'var(--text)', background: 'var(--surface)', border: '1px solid var(--line-control)', borderRadius: 'var(--radius-control)' }} />
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <button style={{ ...btn(), width: 28, padding: 0 }} onClick={() => setMenu(m => (m ? null : 'menu'))} title="Attach a paper" aria-label="Attach a paper" aria-expanded={!!menu}><Paperclip size={13} /></button>
          <select name="assist-data-the-assistant-may" value={scope} onChange={e => setScope(e.target.value)} aria-label="Data the assistant may use"
            style={{ flex: 1, minWidth: 0, height: 28, padding: '0 6px', fontSize: 12.5, color: 'var(--text)', background: 'var(--surface)', border: '1px solid var(--line-control)', borderRadius: 'var(--radius-control)' }}>
            <option value="">Data: what the pipeline uses, else all</option>
            {datasets.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
          </select>
          {working
            ? <button style={btn('danger')} onClick={() => conv && assistApi.cancel(conv.id)}><Square size={11} /> Stop</button>
            : <button style={btn('primary', sending || (!text.trim() && !attached))} disabled={sending || (!text.trim() && !attached)} onClick={submit}>
                {sending ? <Loader2 size={13} className="spin" /> : <ArrowUp size={13} />} Send
              </button>}
        </div>
        {menu && (
          <div role="menu" style={{ position: 'absolute', left: 10, right: 10, bottom: '100%', marginBottom: 4, zIndex: 20, background: 'var(--surface)', border: '1px solid var(--line-strong)', borderRadius: 'var(--radius-panel)', boxShadow: 'var(--shadow-float)', padding: 4, maxHeight: 320, overflowY: 'auto' }}>
            {menu === 'menu' ? (
              <>
                <MenuItem icon={<Upload size={13} />} onClick={() => fileRef.current?.click()} text="Upload a paper (PDF)" />
                <MenuItem icon={<BookOpen size={13} />} onClick={openLibrary} text="A paper in the Library" />
                <div style={{ fontSize: 12, color: 'var(--text-3)', padding: '4px 8px' }}>Or paste an arXiv, DOI or GitHub link in the message.</div>
              </>
            ) : !library ? <div style={{ fontSize: 12, color: 'var(--text-3)', padding: 8 }}><Loader2 size={12} className="spin" /> Loading the Library…</div>
              : !library.length ? <div style={{ fontSize: 12, color: 'var(--text-3)', padding: 8 }}>No papers in the Library yet.</div>
              : library.map(j => (
                <MenuItem key={j.id} icon={<FileText size={13} />} text={paperTitle(j)} onClick={() => { setAttached({ job_id: j.id, title: paperTitle(j) }); setMenu(null); }} />
              ))}
          </div>
        )}
        <input name="assist-file" ref={fileRef} type="file" accept="application/pdf,.pdf" hidden onChange={e => { const f = e.target.files?.[0]; e.target.value = ''; if (f) attachPdf(f); }} />
      </div>
    </div>
  );
}

function MenuItem({ icon, text, onClick }: { icon: React.ReactNode; text: string; onClick: () => void }) {
  return (
    <button role="menuitem" onClick={onClick} className="row-hover"
      style={{ display: 'flex', alignItems: 'center', gap: 8, width: '100%', textAlign: 'left', padding: '6px 8px', border: 'none', borderRadius: 'var(--radius-control)', background: 'transparent', color: 'var(--text)', cursor: 'pointer', font: 'inherit', fontSize: 12.5 }}>
      <span style={{ color: 'var(--text-3)', display: 'inline-flex' }}>{icon}</span>
      <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{text}</span>
    </button>
  );
}

function count(n: number, word: string) { return `${n} ${word}${n === 1 ? '' : 's'}`; }

function TurnView({ turn: t, placing, canUndo, onUndo, onRetry, onStop, onImplement, onReview, onSettled, placed }: {
  turn: AssistTurn; placing: { done: number; total: number } | null; canUndo: boolean; onUndo: () => void; onRetry: () => void; onStop: () => void;
  onImplement?: (gap: string) => void; onReview?: (job: string) => void; onSettled: (job: MethodJob, gap: string) => void; placed: Set<string>;
}) {
  const [details, setDetails] = useState(false);
  const steps: Step[] = [...t.stages, ...(placing ? [{ key: 'place', label: 'Placing nodes on the canvas', state: 'running' as const, done: placing.done, total: placing.total }] : [])];
  const ch = t.change;
  const test = t.stages.find(s => s.key === 'test');
  const took = t.finished ? t.finished - t.created : null;
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 8 }}>
      <div style={{ justifySelf: 'end', maxWidth: '92%', overflowWrap: 'anywhere', padding: '6px 10px', background: 'var(--surface-2)', border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)', fontSize: 13, lineHeight: 1.45 }}>
        {t.paper && <div style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 12.5, color: 'var(--text-2)', marginBottom: t.message ? 4 : 0 }}><FileText size={13} /> {t.paper.title}</div>}
        {t.message || (t.paper ? <span style={{ color: 'var(--text-3)' }}>Build a pipeline from this paper</span> : null)}
      </div>

      {(t.status === 'working' || placing) && (
        <div style={{ padding: '8px 10px', border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)', background: 'var(--surface)' }}>
          <Stepper steps={steps} />
          {t.status === 'working' && <button style={{ ...btn('ghost'), height: 24, marginTop: 8, fontSize: 12 }} onClick={onStop}><Square size={10} /> Stop</button>}
        </div>
      )}

      {t.status === 'error' && (
        <div style={{ display: 'grid', gap: 6 }}>
          <div style={errorBox}>{t.error}</div>
          <button style={{ ...btn(), justifySelf: 'start' }} onClick={onRetry}>Try again</button>
        </div>
      )}
      {t.status === 'cancelled' && <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}>Stopped.</div>}

      {t.status === 'done' && (
        <div style={{ display: 'grid', gap: 8, fontSize: 13, lineHeight: 1.55 }}>
          {t.reply && <div style={{ whiteSpace: 'pre-wrap' }}>{t.reply}</div>}
          {ch && (
            <div style={{ display: 'grid', gap: 6, padding: '8px 10px', border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)', background: 'var(--surface)', fontSize: 12.5 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span style={{ flex: 1 }}>
                  {[ch.added.length && `added ${count(ch.added.length, 'node')}`, ch.changed.length && `changed ${ch.changed.length}`, ch.removed.length && `removed ${ch.removed.length}`]
                    .filter(Boolean).join(' · ').replace(/^./, c => c.toUpperCase()) || 'No nodes changed'}
                </span>
                {canUndo && <button style={{ ...btn(), height: 24, fontSize: 12 }} onClick={onUndo} title="Put the canvas back as it was before this change"><Undo2 size={12} /> Undo</button>}
              </div>
              {test && (
                <div style={{ color: test.state === 'done' ? 'var(--success)' : 'var(--text-3)' }}>
                  {test.state === 'done' ? `Test run: ${test.detail}` : test.detail ? test.detail.replace(/^not run:/, 'Not run:') : null}
                </div>
              )}
              {ch.notes.length > 0 && <List title="Before you run it" items={ch.notes} />}
              {(t.gap_jobs ?? []).length > 0 && <GapJobs items={t.gap_jobs} onReview={onReview} onSettled={onSettled} placed={placed} />}
              {ch.gaps.length > 0 && !(t.gap_jobs ?? []).length && (
                <div>
                  <div className="label-caps" style={{ marginBottom: 2 }}>Not covered by any node</div>
                  <ul style={{ margin: 0, paddingLeft: 16, color: 'var(--text-2)', display: 'grid', gap: 4 }}>
                    {ch.gaps.map(g => (
                      <li key={g}>{g}{onImplement && <> <button onClick={() => onImplement(g)} title="Have ARE write this step from the paper as a new node, checked in the sandbox"
                        style={{ background: 'none', border: 'none', padding: 0, color: 'var(--accent)', cursor: 'pointer', font: 'inherit', textDecoration: 'underline' }}>Implement as a node</button></>}</li>
                    ))}
                  </ul>
                </div>
              )}
              {ch.tailor.map(s => (
                <div key={s.tool} style={{ display: 'flex', gap: 6, alignItems: 'baseline', color: 'var(--text-2)' }}>
                  <GitFork size={12} style={{ flexShrink: 0, transform: 'translateY(1px)' }} />
                  <span><b style={{ fontWeight: 600 }}>{s.name}</b> would fit better with a change: {s.request} (tailor it on the Packs page)</span>
                </div>
              ))}
            </div>
          )}
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 12, color: 'var(--text-3)' }}>
            <span className="num">{t.backend}{took != null ? ` · ${took.toFixed(0)} s` : ''}</span>
            <button onClick={() => setDetails(d => !d)} style={{ background: 'none', border: 'none', padding: 0, color: 'var(--text-3)', textDecoration: 'underline', cursor: 'pointer', font: 'inherit' }}>
              {details ? 'Hide steps' : 'Steps'}
            </button>
          </div>
          {details && <Stepper steps={t.stages} />}
        </div>
      )}
    </div>
  );
}

const ACTIVE = (j: MethodJob | undefined) => !j || j.status === 'queued' || j.status === 'running' || j.status === 'review';

/** A paper's steps no node can do, each being implemented as a node (§18): where it is, and the review it waits for. */
function GapJobs({ items, onReview, onSettled, placed }: {
  items: AssistTurn['gap_jobs']; onReview?: (job: string) => void; onSettled: (job: MethodJob, gap: string) => void; placed: Set<string>;
}) {
  const [jobs, setJobs] = useState<Record<string, MethodJob>>({});
  const key = items.map(i => i.job_id).join(',');
  const active = items.some(i => i.job_id && ACTIVE(jobs[i.job_id]));
  useEffect(() => {
    if (!active) return;
    const load = () => Promise.all(items.filter(i => i.job_id).map(i => packsApi.method(i.job_id!).catch(() => null))).then(list => {
      const next = Object.fromEntries(list.filter((j): j is MethodJob => !!j).map(j => [j.id, j]));
      setJobs(next);
      for (const i of items) {
        const j = i.job_id ? next[i.job_id] : undefined;
        if (j && (j.status === 'approved' || j.status === 'covered')) onSettled(j, i.gap);
      }
    });
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [key, active, items, onSettled]);

  const status = (i: AssistTurn['gap_jobs'][number]): { text: string; color?: string; review?: boolean } => {
    if (i.error) return { text: `Could not start: ${i.error}`, color: 'var(--danger)' };
    const j = i.job_id ? jobs[i.job_id] : undefined;
    if (!j) return { text: 'Starting…' };
    if (j.status === 'queued') return { text: 'Waiting for the one before it' };
    if (j.status === 'running') { const st = j.stages.find(x => x.state === 'running'); return { text: st ? `${st.label}${st.detail ? ` · ${st.detail}` : ''}` : 'Working…' }; }
    if (j.status === 'review') return { text: `Ready for your review · would be ${j.trust ?? 'untested'}`, color: 'var(--accent)', review: true };
    if (j.status === 'approved') return { text: placed.has(j.id) ? `Installed and placed: ${j.name}` : `Installed: ${j.name} · placing it…`, color: 'var(--success)' };
    if (j.status === 'covered') return { text: `Already a node: ${j.covered_by?.label}` + (placed.has(j.id) ? ' · placed' : ' · placing it…'), color: 'var(--success)' };
    if (j.status === 'rejected') return { text: 'Rejected: not added', color: 'var(--text-3)' };
    return { text: `Could not implement: ${(j.error ?? '').slice(0, 160)}`, color: 'var(--danger)' };
  };

  return (
    <div>
      <div className="label-caps" style={{ marginBottom: 4 }}>Missing steps, implemented as new nodes</div>
      <div style={{ display: 'grid', gap: 6 }}>
        {items.map(i => {
          const st = status(i);
          const j = i.job_id ? jobs[i.job_id] : undefined;
          return (
            <div key={i.gap} style={{ display: 'grid', gap: 2, paddingLeft: 8, borderLeft: `2px solid ${st.color ?? 'var(--line-strong)'}` }}>
              <div style={{ color: 'var(--text-2)' }}>{i.gap}</div>
              <div style={{ display: 'flex', gap: 8, alignItems: 'baseline', fontSize: 12 }}>
                {j && ACTIVE(j) && j.status !== 'review' && <Loader2 size={11} className="spin" style={{ flexShrink: 0, transform: 'translateY(1px)' }} />}
                <span style={{ color: st.color ?? 'var(--text-3)', flex: 1, minWidth: 0 }}>{st.text}</span>
                {i.job_id && onReview && (
                  <button onClick={() => onReview(i.job_id!)} style={st.review ? { ...btn('primary'), height: 24, fontSize: 12 }
                    : { background: 'none', border: 'none', padding: 0, color: 'var(--accent)', cursor: 'pointer', font: 'inherit', textDecoration: 'underline' }}>
                    {st.review ? 'Review' : 'Open'}
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function List({ title, items }: { title: string; items: string[] }) {
  return (
    <div>
      <div className="label-caps" style={{ marginBottom: 2 }}>{title}</div>
      <ul style={{ margin: 0, paddingLeft: 16, color: 'var(--text-2)' }}>{items.map(i => <li key={i}>{i}</li>)}</ul>
    </div>
  );
}
