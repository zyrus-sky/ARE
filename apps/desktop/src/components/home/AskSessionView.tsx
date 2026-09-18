import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, CircleDashed, FileText, GitBranch, GitFork, Loader2, Square, Trash2, X, XCircle } from 'lucide-react';
import { packsApi, type PackTool } from '../packs/packsApi';
import { TailorDialog } from '../packs/TailorDialog';
import { OutputView } from '../flow/OutputView';
import { ReportDialog } from '../reports/ReportDialog';
import type { IncomingPipeline } from '../flow/FlowEditor';
import { btn, errorBox } from '../data-sources/styles';
import { ACTIVE, askApi, type AskSession } from './homeApi';

const STATUS_COLOR: Record<string, string> = {
  planning: 'var(--text-2)', running: 'var(--accent)', repairing: 'var(--warning)', explaining: 'var(--text-2)',
  done: 'var(--success)', cached: 'var(--success)', error: 'var(--danger)', cancelled: 'var(--text-3)', skipped: 'var(--text-3)', pending: 'var(--text-3)',
};
const STATUS_TEXT: Record<string, string> = {
  planning: 'Planning the pipeline', running: 'Running', repairing: 'Fixing a problem', explaining: 'Writing the answer',
  done: 'Done', error: 'Failed', cancelled: 'Cancelled',
};

/** Node ids in the order the engine runs them (sources first). */
function topoOrder(s: AskSession): string[] {
  const nodes = s.graph?.nodes ?? [];
  const edges = s.graph?.edges ?? [];
  const done = new Set<string>(), out: string[] = [];
  while (out.length < nodes.length) {
    const ready = nodes.filter(n => !done.has(n.id) && edges.filter(e => e.target === n.id).every(e => done.has(e.source)));
    if (!ready.length) return [...out, ...nodes.filter(n => !done.has(n.id)).map(n => n.id)];
    for (const n of ready) { done.add(n.id); out.push(n.id); }
  }
  return out;
}

function StepIcon({ status }: { status: string }) {
  const c = STATUS_COLOR[status] ?? 'var(--text-3)';
  if (status === 'running') return <Loader2 size={13} color={c} className="spin" />;
  if (status === 'done' || status === 'cached') return <CheckCircle2 size={13} color={c} />;
  if (status === 'error') return <XCircle size={13} color={c} />;
  return <CircleDashed size={13} color={c} />;
}

interface Props {
  sessionId: string;
  onClose: () => void;
  onChanged?: (s: AskSession) => void;
  onDeleted?: () => void;
  onOpenInCanvas: (p: IncomingPipeline) => void;
}

export function AskSessionView({ sessionId, onClose, onChanged, onDeleted, onOpenInCanvas }: Props) {
  const [s, setS] = useState<AskSession | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showLog, setShowLog] = useState(false);
  const [report, setReport] = useState(false);
  const [openSteps, setOpenSteps] = useState<Record<string, boolean>>({});
  const [tailoring, setTailoring] = useState<{ tool: PackTool; request: string } | null>(null);
  const openTailor = (key: string, request: string) => packsApi.get(key.split('.')[0])
    .then(p => { const tool = p.tools.find(t => t.key === key); if (tool) setTailoring({ tool, request }); })
    .catch(e => setError((e as Error).message));

  useEffect(() => {
    let alive = true, timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      try {
        const next = await askApi.get(sessionId);
        if (!alive) return;
        setS(next); setError(null); onChanged?.(next);
        if (ACTIVE.includes(next.status)) timer = setTimeout(tick, 700);
      } catch (e) { if (alive) setError((e as Error).message); }
    };
    setS(null);
    tick();
    return () => { alive = false; if (timer) clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  const order = useMemo(() => (s ? topoOrder(s) : []), [s]);
  if (error && !s) return <div style={errorBox}>{error}</div>;
  if (!s) return <div style={{ padding: 16, fontSize: 12, color: 'var(--text-3)' }}><Loader2 size={12} className="spin" /> Loading…</div>;

  const active = ACTIVE.includes(s.status);
  const states = s.run?.states ?? {};
  const byId = Object.fromEntries((s.graph?.nodes ?? []).map(n => [n.id, n]));
  const lastLog = s.log[s.log.length - 1]?.text;
  const answerOutputs = s.answer_nodes.flatMap(id => {
    const st = states[id];
    if (!st?.key || !(st.status === 'done' || st.status === 'cached')) return [];
    return Object.entries(st.outputs).map(([port, summary]) => ({ id, port, key: st.key!, summary }));
  });

  return (
    <section style={card}>
      <header style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div className="label-caps">{s.origin === 'suggestion' ? 'Suggested analysis' : 'Question'}</div>
          <h2 className="serif" style={{ fontSize: 17, fontWeight: 600, marginTop: 2, lineHeight: 1.35 }}>{s.question}</h2>
          {s.summary && <div style={{ fontSize: 12.5, color: 'var(--text-2)', marginTop: 4 }}>{s.summary}</div>}
        </div>
        <div style={{ display: 'flex', gap: 6, flexShrink: 0 }}>
          {s.graph && (
            <button style={btn()} onClick={() => onOpenInCanvas({ name: s.title || s.question.slice(0, 60), graph: s.graph!, run: s.run ?? undefined })}>
              <GitBranch size={12} /> Open in Canvas
            </button>
          )}
          {s.graph && s.status === 'done' && (
            <button style={btn()} onClick={() => setReport(true)} title="A report of this answer: data, steps, results and sources"><FileText size={12} /> Report</button>
          )}
          {active
            ? <button style={btn('danger')} onClick={() => askApi.cancel(s.id).catch(e => setError((e as Error).message))}><Square size={11} /> Stop</button>
            : <button style={{ ...btn('ghost'), width: 28, padding: 0 }} title="Delete this question" aria-label="Delete this question"
                onClick={async () => { try { await askApi.remove(s.id); onDeleted?.(); } catch (e) { setError((e as Error).message); } }}><Trash2 size={12} /></button>}
          <button style={{ ...btn('ghost'), width: 28, padding: 0 }} onClick={onClose} aria-label="Close" title="Close"><X size={13} /></button>
        </div>
      </header>

      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 10, fontSize: 12, color: 'var(--text-3)', flexWrap: 'wrap' }}>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, color: STATUS_COLOR[s.status] }}>
          {active ? <Loader2 size={12} className="spin" /> : s.status === 'done' ? <CheckCircle2 size={12} /> : <AlertTriangle size={12} />}
          {STATUS_TEXT[s.status] ?? s.status}
        </span>
        {active && lastLog && <span>· {lastLog}</span>}
        {s.attempts > 1 && <span>· {s.attempts} attempts</span>}
        {s.backend && <span>· {s.origin === 'suggestion' ? 'answer written by' : 'planned by'} {s.backend}</span>}
      </div>

      {s.error && <div style={{ ...errorBox, marginTop: 10 }}>{s.error}</div>}
      {error && <div style={{ ...errorBox, marginTop: 10 }}>{error}</div>}

      {s.answer && (
        <div style={{ marginTop: 14, padding: '10px 14px', borderRadius: '0 var(--radius-control) var(--radius-control) 0', background: 'var(--surface-2)', borderLeft: '3px solid var(--success)' }}>
          <div className="label-caps" style={{ marginBottom: 4 }}>Answer</div>
          <div style={{ fontSize: 14, lineHeight: 1.6, whiteSpace: 'pre-wrap', maxWidth: '80ch' }}>{s.answer}</div>
          {s.caveats.length > 0 && (
            <ul style={{ margin: '8px 0 0', paddingLeft: 18, fontSize: 12, color: 'var(--text-3)', lineHeight: 1.5 }}>
              {s.caveats.map((c, i) => <li key={i}>{c}</li>)}
            </ul>
          )}
        </div>
      )}

      {(s.tailor ?? []).length > 0 && (
        <div style={{ marginTop: 10, display: 'grid', gap: 6 }}>
          {(s.tailor ?? []).map(t => (
            <div key={t.tool + t.request} style={{ display: 'flex', gap: 10, alignItems: 'center', padding: '8px 12px', borderRadius: 'var(--radius-panel)', background: 'var(--surface)', border: '1px solid var(--line-strong)', fontSize: 12.5 }}>
              <GitFork size={13} color="var(--text-3)" />
              <span style={{ flex: 1 }}><b>{t.name}</b> would fit better if changed: {t.request}</span>
              <button style={btn('ghost')} onClick={() => openTailor(t.tool, t.request)}>Tailor…</button>
            </div>
          ))}
        </div>
      )}
      {tailoring && <TailorDialog tool={tailoring.tool} initialRequest={tailoring.request} onClose={() => setTailoring(null)} onInstalled={() => undefined} />}

      {answerOutputs.length > 0 && (
        <div style={{ display: 'grid', gap: 12, marginTop: 14 }}>
          {answerOutputs.map(o => (
            <div key={`${o.id}.${o.port}`} style={{ padding: 12, borderRadius: 'var(--radius-panel)', background: 'var(--surface)', border: '1px solid var(--line)' }}>
              <div style={{ fontSize: 12.5, fontWeight: 600, marginBottom: 8, color: 'var(--text)' }}>
                {byId[o.id]?.data.label ?? o.id}{Object.keys(states[o.id]?.outputs ?? {}).length > 1 ? ` · ${o.port}` : ''}
              </div>
              <OutputView cacheKey={o.key} port={o.port} summary={o.summary} />
            </div>
          ))}
        </div>
      )}

      {order.length > 0 && (
        <div style={{ marginTop: 16 }}>
          <div style={sectionLabel}>Pipeline · {order.length} steps</div>
          <ol style={{ listStyle: 'none', margin: 0, padding: 0, display: 'grid', gap: 2 }}>
            {order.map((id, i) => {
              const n = byId[id], st = states[id], status = st?.status ?? 'pending';
              const open = openSteps[id] ?? status === 'error';
              return (
                <li key={id}>
                  <button onClick={() => setOpenSteps(m => ({ ...m, [id]: !open }))} style={stepRow}>
                    <span className="num" style={{ width: 16, textAlign: 'right', color: 'var(--text-3)', fontSize: 12 }}>{i + 1}</span>
                    <StepIcon status={status} />
                    <span style={{ fontWeight: 500 }}>{n?.data.label ?? id}</span>
                    <span className="mono" style={{ color: 'var(--text-3)', fontSize: 11.5 }}>{n?.type}</span>
                    <span style={{ flex: 1, color: 'var(--text-3)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', textAlign: 'left' }}>{s.why[id]}</span>
                    {st?.duration_ms != null && <span className="num" style={{ color: 'var(--text-3)', fontSize: 12 }}>{st.status === 'cached' ? 'cached' : `${Math.round(st.duration_ms)} ms`}</span>}
                    {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                  </button>
                  {open && (
                    <div style={{ margin: '2px 0 8px 46px', fontSize: 12, color: 'var(--text-2)', display: 'grid', gap: 4 }}>
                      {s.why[id] && <div>{s.why[id]}</div>}
                      {st?.error && <div style={{ color: 'var(--danger)' }}>{st.error}</div>}
                      <code style={{ fontSize: 11.5, color: 'var(--text-3)', whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
                        {JSON.stringify(n?.data.params ?? {}, null, 0)}
                      </code>
                      {Object.entries(st?.outputs ?? {}).map(([port, o]) => (
                        <div key={port} style={{ color: 'var(--text-3)' }}>
                          → {port}: {o.kind}{o.rows != null ? `, ${o.rows.toLocaleString()} rows × ${o.columns.length} columns` : ''}
                        </div>
                      ))}
                    </div>
                  )}
                </li>
              );
            })}
          </ol>
        </div>
      )}

      {s.log.length > 0 && (
        <div style={{ marginTop: 12 }}>
          <button onClick={() => setShowLog(v => !v)} style={{ ...sectionLabel, background: 'none', border: 'none', cursor: 'pointer', padding: 0, display: 'flex', alignItems: 'center', gap: 4 }}>
            {showLog ? <ChevronDown size={11} /> : <ChevronRight size={11} />} Log · {s.log.length} events
          </button>
          {showLog && (
            <div style={{ marginTop: 6, display: 'grid', gap: 2, fontSize: 12, fontFamily: '"IBM Plex Mono", Consolas, monospace' }}>
              {s.log.map((e, i) => (
                <div key={i} style={{ display: 'flex', gap: 10, color: e.text.startsWith('Problem') || e.text.startsWith('Failed') ? 'var(--danger)' : 'var(--text-2)' }}>
                  <span style={{ color: 'var(--text-3)', minWidth: 52, textAlign: 'right' }}>+{(e.t - s.created).toFixed(1)} s</span>
                  <span style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>{e.text}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
      {report && <ReportDialog from={{ kind: 'ask', sessionId: s.id, title: s.title || s.question.slice(0, 120) }} onClose={() => setReport(false)} />}
    </section>
  );
}

const card: React.CSSProperties = {
  textAlign: 'left', padding: '16px 18px', borderRadius: 'var(--radius-panel)', background: 'var(--surface)', border: '1px solid var(--line-strong)',
};
const sectionLabel: React.CSSProperties = {
  fontSize: 11, fontWeight: 600, letterSpacing: '0.04em', textTransform: 'uppercase', color: 'var(--text-3)', marginBottom: 6,
};
const stepRow: React.CSSProperties = {
  width: '100%', display: 'flex', alignItems: 'center', gap: 8, padding: '5px 8px', borderRadius: 'var(--radius-control)', fontSize: 12.5,
  color: 'var(--text)', background: 'transparent', border: 'none', cursor: 'pointer',
};
