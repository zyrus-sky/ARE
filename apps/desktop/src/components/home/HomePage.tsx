import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity as ActivityIcon, ArrowRight, BarChart3, BookOpen, Box, Database, GitBranch, Globe, Layers, Loader2,
  LayoutTemplate, MessageSquare, Mic, Sparkles, Square, Upload, type LucideIcon,
} from 'lucide-react';
import { datasets as datasetsApi } from '../../lib/api';
import { useDatasetStore } from '../../stores/DatasetStore';
import { useUserStore } from '../../stores/UserStore';
import type { AppPage } from '../nav/AppNavRail';
import type { IncomingPipeline } from '../flow/FlowEditor';
import { errorBox } from '../data-sources/styles';
import { AskSessionView } from './AskSessionView';
import { ActivityDrawer } from './ActivityDrawer';
import { ACTIVE, ago, askApi, homeApi, type AskSession, type RecentItem, type RecentKind, type Suggestion } from './homeApi';
import { packsApi, type TemplateSummary } from '../packs/packsApi';

const KIND_ICON: Record<RecentKind, { icon: LucideIcon; color: string; label: string }> = {
  dataset: { icon: Database, color: '#fbbf24', label: 'Dataset' },
  sheet: { icon: BarChart3, color: '#f472b6', label: 'Sheet' },
  dashboard: { icon: Layers, color: '#60a5fa', label: 'Dashboard' },
  pipeline: { icon: GitBranch, color: '#38bdf8', label: 'Pipeline' },
  ask: { icon: MessageSquare, color: '#a78bfa', label: 'Question' },
  paper: { icon: BookOpen, color: '#f59e0b', label: 'Paper' },
  build: { icon: Box, color: '#22d3ee', label: 'Build' },
};
const SUGGESTION_LABEL: Record<Suggestion['kind'], string> = {
  by_category: 'Compare groups', trend: 'Trend', correlation: 'Correlation', outliers: 'Outliers', segments: 'Segments', distribution: 'Distribution',
};
const MAX_RECORDING_MS = 60_000;

interface Props {
  sessionId: string | null;
  onSessionChange: (id: string | null) => void;
  onNavigate: (page: AppPage) => void;
  onOpenItem: (item: RecentItem) => void;
  onOpenInCanvas: (p: IncomingPipeline) => void;
  onOpenTemplates: (id?: string) => void;
}

function greeting(name: string): string {
  const h = new Date().getHours();
  return `${h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'}${name ? `, ${name}` : ''}`;
}

/** Home: ask a question about your datasets (planned and run on the canvas engine), suggestions, recent work. */
export function HomePage({ sessionId, onSessionChange, onNavigate, onOpenItem, onOpenInCanvas, onOpenTemplates }: Props) {
  const displayName = useUserStore(s => s.displayName);
  const { datasets, loaded, refresh: refreshDatasets } = useDatasetStore();
  const [query, setQuery] = useState('');
  const [scope, setScope] = useState('');
  const [llm, setLlm] = useState<{ llm: string[]; can_plan: boolean } | null>(null);
  const [suggestions, setSuggestions] = useState<Suggestion[] | null>(null);
  const [recent, setRecent] = useState<RecentItem[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mic, setMic] = useState<'idle' | 'recording' | 'transcribing'>('idle');
  const [showActivity, setShowActivity] = useState(false);
  const [samplesBusy, setSamplesBusy] = useState(false);
  const [templates, setTemplates] = useState<TemplateSummary[] | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const lastStatus = useRef<string | null>(null);

  useEffect(() => { if (!loaded) refreshDatasets(); }, [loaded, refreshDatasets]);
  useEffect(() => { askApi.status().then(setLlm).catch(() => setLlm({ llm: [], can_plan: false })); }, []);
  const loadRecent = useCallback(() => { homeApi.recent(12).then(setRecent).catch(e => { setRecent([]); setError((e as Error).message); }); }, []);
  useEffect(() => { loadRecent(); }, [loadRecent]);
  useEffect(() => { packsApi.templates().then(setTemplates).catch(() => setTemplates([])); }, []);
  useEffect(() => {
    let alive = true;
    askApi.suggestions(scope || undefined).then(s => alive && setSuggestions(s)).catch(() => alive && setSuggestions([]));
    return () => { alive = false; };
  }, [scope, datasets.length]);

  const start = async (body: Parameters<typeof askApi.ask>[0]) => {
    setBusy(true); setError(null);
    try { onSessionChange((await askApi.ask(body)).id); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  };
  const submit = (e?: React.FormEvent) => {
    e?.preventDefault();
    if (query.trim()) start({ question: query.trim(), dataset_ids: scope ? [scope] : [] });
  };
  // Recent items change when a session finishes
  const onChanged = useCallback((s: AskSession) => {
    if (lastStatus.current && ACTIVE.includes(lastStatus.current as AskSession['status']) && !ACTIVE.includes(s.status)) loadRecent();
    lastStatus.current = s.status;
  }, [loadRecent]);

  const toggleMic = async () => {
    if (mic === 'recording') { recorder.current?.stop(); return; }
    if (mic !== 'idle') return;
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mimeType = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'].find(t => MediaRecorder.isTypeSupported(t));
      const rec = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      const chunks: Blob[] = [];
      const limit = setTimeout(() => rec.state === 'recording' && rec.stop(), MAX_RECORDING_MS);
      rec.ondataavailable = ev => { if (ev.data.size) chunks.push(ev.data); };
      rec.onstop = async () => {
        clearTimeout(limit);
        stream.getTracks().forEach(t => t.stop());
        setMic('transcribing');
        try {
          const r = await askApi.transcribe(new Blob(chunks, { type: rec.mimeType || 'audio/webm' }));
          if (r.text) setQuery(q => (q.trim() ? `${q.trim()} ` : '') + r.text);
          else setError('No speech was recognised in the recording.');
        } catch (err) { setError(`Transcription failed: ${(err as Error).message}`); }
        finally { setMic('idle'); }
      };
      rec.start();
      recorder.current = rec;
      setMic('recording');
    } catch (err) { setError(`Microphone unavailable: ${(err as Error).message}`); }
  };

  const loadSamples = async () => {
    setSamplesBusy(true); setError(null);
    try { await datasetsApi.loadSamples(); await refreshDatasets(); loadRecent(); }
    catch (e) { setError((e as Error).message); }
    finally { setSamplesBusy(false); }
  };

  const noData = loaded && datasets.length === 0;
  const planHint = !llm ? '' : llm.can_plan
    ? `Questions are planned with ${llm.llm.join(' → ')}; suggestions run without a model.`
    : 'No language model found (Claude, agy or Ollama), so free-text questions can’t be planned. Suggestions still run.';

  return (
    <div style={page}>
      <header style={topBar}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div style={logo}><Sparkles size={17} color="#38bdf8" /></div>
          <span style={{ fontSize: 13, fontWeight: 800, letterSpacing: '0.06em' }}>ARE</span>
          <span style={{ fontSize: 11, color: 'rgba(255,255,255,0.45)' }}>Agentic Research Engine</span>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          {([['data_sources', Database, 'Data'], ['canvas', GitBranch, 'Canvas'], ['bi_authoring', BarChart3, 'Authoring'], ['globe', Globe, 'Globe']] as const).map(([p, Icon, label]) => (
            <button key={p} onClick={() => onNavigate(p)} style={navBtn}><Icon size={13} /> {label}</button>
          ))}
          <button onClick={() => setShowActivity(v => !v)} style={{ ...navBtn, ...(showActivity ? { color: '#38bdf8', border: '1px solid rgba(56,189,248,0.45)' } : {}) }}>
            <ActivityIcon size={13} /> Activity
          </button>
        </div>
      </header>

      <main style={{ flex: 1, padding: '44px 24px 64px' }}>
        <div style={{ maxWidth: 920, margin: '0 auto' }}>
          <h1 style={heading}>{greeting(displayName)}</h1>
          <p style={sub}>Ask a question about your data. ARE builds a pipeline from its node catalog, runs it, fixes it from real errors, and answers from the results. Every step opens on the Canvas.</p>

          <form onSubmit={submit} style={askForm}>
            <textarea value={query} onChange={e => setQuery(e.target.value)} rows={2} style={askInput} disabled={noData}
              placeholder={noData ? 'Add a dataset first' : 'e.g. Which regions grew fastest last year, and is growth related to price?'}
              onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(); } }} aria-label="Question" />
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '6px 6px 2px' }}>
              <select value={scope} onChange={e => setScope(e.target.value)} style={scopeSelect} aria-label="Datasets in scope">
                <option value="">All datasets ({datasets.length})</option>
                {datasets.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
              <span style={{ flex: 1, fontSize: 11, color: 'rgba(255,255,255,0.4)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {mic === 'recording' ? 'Recording… click the square to stop' : mic === 'transcribing' ? 'Transcribing locally (the first use downloads the speech model)…' : planHint}
              </span>
              <button type="button" onClick={toggleMic} disabled={mic === 'transcribing' || noData} title={mic === 'recording' ? 'Stop recording' : 'Speak your question'}
                style={{ ...micBtn, ...(mic === 'recording' ? { background: 'rgba(248,113,113,0.2)', color: '#f87171' } : {}) }} aria-label="Voice input">
                {mic === 'recording' ? <Square size={13} /> : mic === 'transcribing' ? <Loader2 size={14} className="spin" /> : <Mic size={15} />}
              </button>
              <button type="submit" disabled={busy || !query.trim() || noData} style={{ ...askBtn, opacity: busy || !query.trim() || noData ? 0.5 : 1 }}>
                {busy ? <Loader2 size={15} className="spin" /> : <>Ask <ArrowRight size={14} /></>}
              </button>
            </div>
          </form>
          {error && <div style={{ ...errorBox, marginTop: 10 }}>{error}</div>}

          {sessionId && (
            <div style={{ marginTop: 20 }}>
              <AskSessionView key={sessionId} sessionId={sessionId} onClose={() => onSessionChange(null)} onChanged={onChanged}
                onDeleted={() => { onSessionChange(null); loadRecent(); }} onOpenInCanvas={onOpenInCanvas} />
            </div>
          )}

          {noData ? (
            <div style={{ ...panel, marginTop: 28, textAlign: 'center', padding: 28 }}>
              <Database size={22} color="#fbbf24" />
              <div style={{ fontSize: 15, fontWeight: 700, marginTop: 8 }}>No data yet</div>
              <div style={{ fontSize: 12.5, color: 'rgba(255,255,255,0.55)', margin: '6px auto 14px', maxWidth: 460 }}>
                Import a file, folder, URL or database table, or load the four sample datasets to try things out.
              </div>
              <div style={{ display: 'inline-flex', gap: 8 }}>
                <button style={navBtn} onClick={() => onNavigate('data_sources')}><Upload size={13} /> Add data</button>
                <button style={navBtn} onClick={loadSamples} disabled={samplesBusy}>{samplesBusy ? <Loader2 size={13} className="spin" /> : <Sparkles size={13} />} Load sample data</button>
              </div>
            </div>
          ) : (
            <section style={{ marginTop: 28 }}>
              <div style={sectionTitle}><Sparkles size={12} color="#a78bfa" /> Suggested from your data</div>
              {suggestions === null ? <div style={muted}><Loader2 size={12} className="spin" /> Looking at your datasets…</div>
                : suggestions.length === 0 ? <div style={muted}>No suggestions for this scope: they need at least one numeric column.</div> : (
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: 10 }}>
                    {suggestions.map(s => (
                      <button key={s.id} style={suggestionCard} disabled={busy} onClick={() => start({ suggestion_id: s.id, dataset_ids: [s.dataset_id] })}>
                        <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, marginBottom: 6 }}>
                          <span style={tag('#a78bfa')}>{SUGGESTION_LABEL[s.kind]}</span>
                          <span style={{ fontSize: 10.5, color: 'rgba(255,255,255,0.4)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{s.dataset_name}</span>
                        </div>
                        <div style={{ fontSize: 13, fontWeight: 600, color: '#f1f5f9' }}>{s.title}</div>
                        <div style={{ fontSize: 11.5, color: 'rgba(255,255,255,0.5)', marginTop: 4, lineHeight: 1.45 }}>{s.plan.summary}</div>
                        <div style={{ fontSize: 10.5, color: 'rgba(255,255,255,0.35)', marginTop: 6 }}>{s.plan.nodes.length} nodes · runs without a language model</div>
                      </button>
                    ))}
                  </div>
                )}
            </section>
          )}

          {templates && templates.length > 0 && (
            <section style={{ marginTop: 32 }}>
              <div style={{ ...sectionTitle, justifyContent: 'space-between' }}>
                <span style={{ display: 'flex', gap: 6, alignItems: 'center' }}><LayoutTemplate size={12} color="#fb7185" /> Start from a template</span>
                <button onClick={() => onOpenTemplates()} style={{ ...navBtn, padding: '4px 10px' }}>All {templates.length} templates</button>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))', gap: 10 }}>
                {[...templates].sort((a, b) => Number(b.ready) - Number(a.ready) || (a.pack === 'core' ? 1 : 0) - (b.pack === 'core' ? 1 : 0)).slice(0, 6).map(t => (
                  <button key={t.id} style={suggestionCard} onClick={() => onOpenTemplates(t.id)}>
                    <div style={{ fontSize: 10.5, color: 'rgba(255,255,255,0.45)' }}>{t.icon} {t.pack_name} · {t.category}</div>
                    <div style={{ fontSize: 13, fontWeight: 600, color: '#f1f5f9', margin: '5px 0 3px' }}>{t.name}</div>
                    <div style={{ fontSize: 11.5, color: 'rgba(255,255,255,0.5)', lineHeight: 1.45 }}>{t.description}</div>
                  </button>
                ))}
              </div>
            </section>
          )}

          <section style={{ marginTop: 32 }}>
            <div style={sectionTitle}><Layers size={12} color="#38bdf8" /> Jump back in</div>
            {recent === null ? <div style={muted}><Loader2 size={12} className="spin" /> Loading…</div>
              : recent.length === 0 ? <div style={muted}>Nothing yet. Datasets, sheets, dashboards, pipelines, questions, papers and builds will show up here.</div> : (
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', gap: 10 }}>
                  {recent.map(item => {
                    const k = KIND_ICON[item.kind];
                    return (
                      <button key={`${item.kind}:${item.id}`} style={recentCard} onClick={() => (item.kind === 'ask' ? onSessionChange(item.id) : onOpenItem(item))}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
                          <span style={{ width: 26, height: 26, borderRadius: 6, background: `${k.color}20`, display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }}><k.icon size={14} color={k.color} /></span>
                          <span style={{ fontSize: 10.5, color: k.color, fontWeight: 600 }}>{k.label}</span>
                          <span style={{ marginLeft: 'auto', fontSize: 10, color: 'rgba(255,255,255,0.4)' }}>{ago(item.updated_at)}</span>
                        </div>
                        <div style={{ fontSize: 12.5, fontWeight: 600, color: '#f1f5f9', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{item.title}</div>
                        <div style={{ fontSize: 11, color: 'rgba(255,255,255,0.45)', marginTop: 2, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                          {item.status && item.status !== 'done' && item.status !== 'built' ? `${item.status} · ` : ''}{item.subtitle}
                        </div>
                      </button>
                    );
                  })}
                </div>
              )}
          </section>
        </div>
      </main>
      {showActivity && <ActivityDrawer onClose={() => setShowActivity(false)} />}
    </div>
  );
}

const page: React.CSSProperties = {
  width: '100%', height: '100%', display: 'flex', flexDirection: 'column', overflowY: 'auto', position: 'relative',
  background: 'radial-gradient(ellipse at 50% 15%, #0f172a 0%, #060913 100%)', color: '#f8fafc',
};
const topBar: React.CSSProperties = {
  height: 54, padding: '0 22px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexShrink: 0,
  borderBottom: '1px solid rgba(255,255,255,0.06)', background: 'rgba(8,8,16,0.6)', backdropFilter: 'blur(16px)', position: 'sticky', top: 0, zIndex: 10,
};
const logo: React.CSSProperties = {
  width: 30, height: 30, borderRadius: 8, display: 'flex', alignItems: 'center', justifyContent: 'center',
  background: 'rgba(56,189,248,0.12)', border: '1px solid rgba(56,189,248,0.25)',
};
const navBtn: React.CSSProperties = {
  display: 'inline-flex', alignItems: 'center', gap: 6, padding: '6px 11px', borderRadius: 7, fontSize: 11.5, fontWeight: 600,
  background: 'rgba(255,255,255,0.04)', border: '1px solid rgba(255,255,255,0.08)', color: 'rgba(255,255,255,0.8)', cursor: 'pointer',
};
const heading: React.CSSProperties = {
  fontSize: 36, fontWeight: 800, letterSpacing: '-0.02em', margin: '0 0 10px', textAlign: 'center',
  background: 'linear-gradient(180deg, #fff 0%, rgba(255,255,255,0.72) 100%)', WebkitBackgroundClip: 'text', WebkitTextFillColor: 'transparent',
};
const sub: React.CSSProperties = { fontSize: 14, color: 'rgba(255,255,255,0.55)', maxWidth: 640, margin: '0 auto 28px', lineHeight: 1.6, textAlign: 'center' };
const askForm: React.CSSProperties = {
  background: 'rgba(15,23,42,0.85)', border: '1.5px solid rgba(56,189,248,0.35)', borderRadius: 14, padding: 8,
  boxShadow: '0 12px 40px rgba(0,0,0,0.5), 0 0 20px rgba(56,189,248,0.12)',
};
const askInput: React.CSSProperties = {
  width: '100%', boxSizing: 'border-box', resize: 'vertical', minHeight: 48, background: 'transparent', border: 'none', outline: 'none',
  color: '#fff', fontSize: 14.5, fontFamily: 'inherit', padding: '8px 10px', lineHeight: 1.5,
};
const scopeSelect: React.CSSProperties = {
  maxWidth: 220, padding: '5px 8px', borderRadius: 7, fontSize: 11.5, color: '#e2e8f0', background: 'rgba(255,255,255,0.05)',
  border: '1px solid rgba(255,255,255,0.1)', outline: 'none',
};
const micBtn: React.CSSProperties = {
  width: 34, height: 34, borderRadius: 8, border: 'none', display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
  background: 'rgba(255,255,255,0.06)', color: 'rgba(255,255,255,0.7)', cursor: 'pointer',
};
const askBtn: React.CSSProperties = {
  display: 'inline-flex', alignItems: 'center', gap: 6, padding: '8px 16px', borderRadius: 10, border: 'none', cursor: 'pointer',
  background: 'linear-gradient(135deg, #a78bfa 0%, #38bdf8 100%)', color: '#fff', fontSize: 12.5, fontWeight: 700,
  boxShadow: '0 4px 14px rgba(56,189,248,0.3)',
};
const sectionTitle: React.CSSProperties = {
  fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.08em', color: 'rgba(255,255,255,0.45)',
  marginBottom: 10, display: 'flex', alignItems: 'center', gap: 6,
};
const muted: React.CSSProperties = { fontSize: 12, color: 'rgba(255,255,255,0.5)' };
const panel: React.CSSProperties = { background: 'rgba(15,23,42,0.65)', border: '1px solid rgba(255,255,255,0.07)', borderRadius: 12 };
const suggestionCard: React.CSSProperties = {
  textAlign: 'left', padding: '13px 15px', borderRadius: 10, cursor: 'pointer', background: 'rgba(15,23,42,0.6)',
  border: '1px solid rgba(255,255,255,0.07)', color: 'inherit', font: 'inherit',
};
const recentCard: React.CSSProperties = {
  textAlign: 'left', padding: 13, borderRadius: 10, cursor: 'pointer', background: 'rgba(15,23,42,0.65)',
  border: '1px solid rgba(255,255,255,0.06)', color: 'inherit', font: 'inherit', minWidth: 0,
};
const tag = (c: string): React.CSSProperties => ({ fontSize: 9.5, fontWeight: 700, color: c, background: `${c}18`, padding: '2px 8px', borderRadius: 4, whiteSpace: 'nowrap' });
