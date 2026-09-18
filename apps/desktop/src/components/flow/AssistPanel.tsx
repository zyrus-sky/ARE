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
}

export function AssistPanel({ ref, datasets, getCanvas, onApply, onUndo, undoable, placing, onClose, onImplement }: Props) {
  const [conv, setConv] = useState<Conversation | null>(null);
  const [text, setText] = useState('');
  const [scope, setScope] = useState('');
  const [attached, setAttached] = useState<Paper | null>(null);
  const [menu, setMenu] = useState<null | 'menu' | 'library'>(null);
  const [library, setLibrary] = useState<IntakeJob[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const applied = useRef(new Set<string>());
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
        if (turn.status !== 'working') applied.current.add(turn.id);
      }).catch(e => setError((e as Error).message));
    }, 700);
    return () => clearInterval(t);
  }, [convId, working, onApply]);

  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [conv?.updated, conv?.turns.length, placing?.done]);

  const send = useCallback(async (message: string, paper: Paper | null, ids: string[] | null) => {
    setError(null); setSending(true);
    try {
      let attach = paper;
      let msg = message.trim();
      if (!attach && looksLikePaper(msg.split(/\s+/)[0] ?? '')) {        // a pasted paper link becomes an attachment
        const link = msg.split(/\s+/)[0];
        const job = await intakeApi.fromQuery(link);
        attach = { job_id: job.id, title: link };
        msg = msg.slice(link.length).trim();
      }
      const body = { message: msg, ...getCanvas(), dataset_ids: ids, paper_job: attach?.job_id ?? null };
      let c: Conversation;
      try {
        c = await assistApi.send({ ...body, conversation_id: conv?.id ?? null });
      } catch (e) {
        if (!conv || (e as { status?: number }).status !== 404) throw e;
        c = await assistApi.send(body);       // the conversation was deleted elsewhere: start a new one
      }
      setConv(c); setText(''); setAttached(null); remember(c);
    } catch (e) { setError((e as Error).message); } finally { setSending(false); }
  }, [conv, getCanvas]);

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
        <textarea value={text} onChange={e => setText(e.target.value)} rows={3} aria-label="Message to the assistant"
          placeholder={attached ? 'Optional: what to focus on, which variables to use…' : 'Ask for a change, or about the pipeline. Paste a paper link to build its analysis.'}
          onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(); } }}
          style={{ width: '100%', resize: 'vertical', minHeight: 60, padding: '6px 8px', fontSize: 13, lineHeight: 1.45, color: 'var(--text)', background: 'var(--surface)', border: '1px solid var(--line-control)', borderRadius: 'var(--radius-control)' }} />
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <button style={{ ...btn(), width: 28, padding: 0 }} onClick={() => setMenu(m => (m ? null : 'menu'))} title="Attach a paper" aria-label="Attach a paper" aria-expanded={!!menu}><Paperclip size={13} /></button>
          <select value={scope} onChange={e => setScope(e.target.value)} aria-label="Data the assistant may use"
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
        <input ref={fileRef} type="file" accept="application/pdf,.pdf" hidden onChange={e => { const f = e.target.files?.[0]; e.target.value = ''; if (f) attachPdf(f); }} />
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

function TurnView({ turn: t, placing, canUndo, onUndo, onRetry, onStop, onImplement }: {
  turn: AssistTurn; placing: { done: number; total: number } | null; canUndo: boolean; onUndo: () => void; onRetry: () => void; onStop: () => void;
  onImplement?: (gap: string) => void;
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
              {ch.gaps.length > 0 && (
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

function List({ title, items }: { title: string; items: string[] }) {
  return (
    <div>
      <div className="label-caps" style={{ marginBottom: 2 }}>{title}</div>
      <ul style={{ margin: 0, paddingLeft: 16, color: 'var(--text-2)' }}>{items.map(i => <li key={i}>{i}</li>)}</ul>
    </div>
  );
}
