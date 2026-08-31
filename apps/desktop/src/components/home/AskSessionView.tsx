import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, CircleDashed, GitBranch, Loader2, Sparkles, Square, Trash2, X, XCircle } from 'lucide-react';
import { packsApi, type PackTool } from '../packs/packsApi';
import { TailorDialog } from '../packs/TailorDialog';
import { OutputView } from '../flow/OutputView';
import type { IncomingPipeline } from '../flow/FlowEditor';
import { btn, errorBox } from '../data-sources/styles';
import { ACTIVE, askApi, type AskSession } from './homeApi';

const STATUS_COLOR: Record<string, string> = {
  planning: '#a78bfa', running: '#38bdf8', repairing: '#fbbf24', explaining: '#a78bfa',
  done: '#34d399', cached: '#34d399', error: '#f87171', cancelled: '#94a3b8', skipped: '#94a3b8', pending: '#64748b',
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
  const c = STATUS_COLOR[status] ?? '#64748b';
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
  if (!s) return <div style={{ padding: 16, fontSize: 12, color: 'rgba(255,255,255,0.5)' }}><Loader2 size={12} className="spin" /> Loading…</div>;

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
          <div style={{ fontSize: 10.5, fontWeight: 700, letterSpacing: '0.06em', textTransform: 'uppercase', color: 'rgba(255,255,255,0.4)' }}>
            {s.origin === 'suggestion' ? 'Suggested analysis' : 'Question'}
          </div>
          <div style={{ fontSize: 16, fontWeight: 700, marginTop: 2, lineHeight: 1.35 }}>{s.question}</div>
          {s.summary && <div style={{ fontSize: 12.5, color: 'rgba(255,255,255,0.6)', marginTop: 4 }}>{s.summary}</div>}
        </div>
        <div style={{ display: 'flex', gap: 6, flexShrink: 0 }}>
          {s.graph && (
            <button style={btn()} onClick={() => onOpenInCanvas({ name: s.title || s.question.slice(0, 60), graph: s.graph!, run: s.run ?? undefined })}>
              <GitBranch size={12} /> Open in Canvas
            </button>
          )}
          {active
            ? <button style={btn('danger')} onClick={() => askApi.cancel(s.id).catch(e => setError((e as Error).message))}><Square size={11} /> Stop</button>
            : <button style={btn('ghost')} title="Delete this question" aria-label="Delete"
                onClick={async () => { try { await askApi.remove(s.id); onDeleted?.(); } catch (e) { setError((e as Error).message); } }}><Trash2 size={12} /></button>}
          <button style={btn('ghost')} onClick={onClose} aria-label="Close"><X size={12} /></button>
        </div>
      </header>

      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 10, fontSize: 11.5, color: 'rgba(255,255,255,0.55)', flexWrap: 'wrap' }}>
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
        <div style={{ marginTop: 14, padding: '12px 14px', borderRadius: 10, background: 'rgba(52,211,153,0.07)', border: '1px solid rgba(52,211,153,0.25)' }}>
          <div style={{ fontSize: 13.5, lineHeight: 1.6, whiteSpace: 'pre-wrap' }}>{s.answer}</div>
          {s.caveats.length > 0 && (
            <ul style={{ margin: '8px 0 0', paddingLeft: 18, fontSize: 11.5, color: 'rgba(255,255,255,0.55)', lineHeight: 1.5 }}>
              {s.caveats.map((c, i) => <li key={i}>{c}</li>)}
            </ul>
          )}
        </div>
      )}

      {(s.tailor ?? []).length > 0 && (
        <div style={{ marginTop: 10, display: 'grid', gap: 6 }}>
          {(s.tailor ?? []).map(t => (
            <div key={t.tool + t.request} style={{ display: 'flex', gap: 10, alignItems: 'center', padding: '8px 12px', borderRadius: 9, background: 'rgba(196,181,253,0.06)', border: '1px solid rgba(196,181,253,0.22)', fontSize: 12 }}>
              <Sparkles size={13} color="#c4b5fd" />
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
            <div key={`${o.id}.${o.port}`} style={{ padding: 12, borderRadius: 10, background: 'rgba(255,255,255,0.025)', border: '1px solid rgba(255,255,255,0.06)' }}>
              <div style={{ fontSize: 11.5, fontWeight: 700, marginBottom: 8, color: 'rgba(255,255,255,0.75)' }}>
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
                    <span style={{ width: 16, textAlign: 'right', color: 'rgba(255,255,255,0.35)', fontSize: 10.5 }}>{i + 1}</span>
                    <StepIcon status={status} />
                    <span style={{ fontWeight: 600 }}>{n?.data.label ?? id}</span>
                    <span style={{ color: 'rgba(255,255,255,0.4)', fontSize: 11 }}>{n?.type}</span>
                    <span style={{ flex: 1, color: 'rgba(255,255,255,0.55)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', textAlign: 'left' }}>{s.why[id]}</span>
                    {st?.duration_ms != null && <span style={{ color: 'rgba(255,255,255,0.4)', fontSize: 11 }}>{st.status === 'cached' ? 'cached' : `${Math.round(st.duration_ms)} ms`}</span>}
                    {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                  </button>
                  {open && (
                    <div style={{ margin: '2px 0 8px 46px', fontSize: 11.5, color: 'rgba(255,255,255,0.65)', display: 'grid', gap: 4 }}>
                      {s.why[id] && <div>{s.why[id]}</div>}
                      {st?.error && <div style={{ color: '#fca5a5' }}>{st.error}</div>}
                      <code style={{ fontSize: 10.5, color: 'rgba(255,255,255,0.5)', whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
                        {JSON.stringify(n?.data.params ?? {}, null, 0)}
                      </code>
                      {Object.entries(st?.outputs ?? {}).map(([port, o]) => (
                        <div key={port} style={{ color: 'rgba(255,255,255,0.45)' }}>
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
            <div style={{ marginTop: 6, display: 'grid', gap: 2, fontSize: 11.5, fontFamily: 'ui-monospace, monospace' }}>
              {s.log.map((e, i) => (
                <div key={i} style={{ display: 'flex', gap: 10, color: e.text.startsWith('Problem') || e.text.startsWith('Failed') ? '#fca5a5' : 'rgba(255,255,255,0.65)' }}>
                  <span style={{ color: 'rgba(255,255,255,0.35)', minWidth: 52, textAlign: 'right' }}>+{(e.t - s.created).toFixed(1)} s</span>
                  <span style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>{e.text}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}

const card: React.CSSProperties = {
  textAlign: 'left', padding: 18, borderRadius: 14, background: 'rgba(15,23,42,0.75)',
  border: '1px solid rgba(56,189,248,0.2)', boxShadow: '0 12px 40px rgba(0,0,0,0.35)',
};
const sectionLabel: React.CSSProperties = {
  fontSize: 10.5, fontWeight: 700, letterSpacing: '0.06em', textTransform: 'uppercase', color: 'rgba(255,255,255,0.4)', marginBottom: 6,
};
const stepRow: React.CSSProperties = {
  width: '100%', display: 'flex', alignItems: 'center', gap: 8, padding: '6px 8px', borderRadius: 7, fontSize: 12.5,
  color: '#e2e8f0', background: 'rgba(255,255,255,0.02)', border: '1px solid transparent', cursor: 'pointer',
};
