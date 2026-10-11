/** Home, a workbench (docs/DESIGN.md): ask a question about your datasets (planned and run on the canvas engine),
 *  reopen recent work, or start from a suggestion or a template. Lists, not card grids; no hero. */
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ArrowRight, BarChart3, BookMarked, BookOpen, Box, ChevronRight, Database, GitBranch, Layers, Loader2, MessageSquare, Mic, Square, Upload, Wrench,
  type LucideIcon,
} from 'lucide-react';
import { datasets as datasetsApi } from '../../lib/api';
import { useDatasetStore } from '../../stores/DatasetStore';
import type { AppPage } from '../nav/AppNavRail';
import type { IncomingPipeline } from '../flow/FlowEditor';
import { btn, errorBox } from '../data-sources/styles';
import { PageHeader } from '../shell/PageHeader';
import { AskSessionView } from './AskSessionView';
import { ACTIVE, ago, askApi, homeApi, type AskSession, type RecentItem, type RecentKind, type Suggestion } from './homeApi';
import { packsApi, type TemplateSummary } from '../packs/packsApi';

const KIND: Record<RecentKind, { icon: LucideIcon; label: string }> = {
  dataset: { icon: Database, label: 'Dataset' },
  sheet: { icon: BarChart3, label: 'Sheet' },
  dashboard: { icon: Layers, label: 'Dashboard' },
  pipeline: { icon: GitBranch, label: 'Pipeline' },
  ask: { icon: MessageSquare, label: 'Question' },
  paper: { icon: BookOpen, label: 'Paper' },
  build: { icon: Box, label: 'Build' },
  reference: { icon: BookMarked, label: 'Reference' },
  tool: { icon: Wrench, label: 'Tool' },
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

export function HomePage({ sessionId, onSessionChange, onNavigate, onOpenItem, onOpenInCanvas, onOpenTemplates }: Props) {
  const { datasets, loaded, refresh: refreshDatasets } = useDatasetStore();
  const [query, setQuery] = useState('');
  const [scope, setScope] = useState('');
  const [llm, setLlm] = useState<{ llm: string[]; can_plan: boolean } | null>(null);
  const [suggestions, setSuggestions] = useState<Suggestion[] | null>(null);
  const [recent, setRecent] = useState<RecentItem[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mic, setMic] = useState<'idle' | 'recording' | 'transcribing'>('idle');
  const [samplesBusy, setSamplesBusy] = useState(false);
  const [templates, setTemplates] = useState<TemplateSummary[] | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const lastStatus = useRef<string | null>(null);

  useEffect(() => { if (!loaded) refreshDatasets(); }, [loaded, refreshDatasets]);
  useEffect(() => { askApi.status().then(setLlm).catch(() => setLlm({ llm: [], can_plan: false })); }, []);
  const loadRecent = useCallback(() => { homeApi.recent(14).then(setRecent).catch(e => { setRecent([]); setError((e as Error).message); }); }, []);
  useEffect(() => { loadRecent(); }, [loadRecent]);
  useEffect(() => { packsApi.templates().then(setTemplates).catch(() => setTemplates([])); }, []);
  useEffect(() => {
    let alive = true;
    askApi.suggestions(scope || undefined).then(s => alive && setSuggestions(s)).catch(() => alive && setSuggestions([]));
    return () => { alive = false; };
  }, [scope, datasets.length]);

  const start = useCallback(async (body: Parameters<typeof askApi.ask>[0]) => {
    setBusy(true); setError(null);
    try { onSessionChange((await askApi.ask(body)).id); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }, [onSessionChange]);
  const submit = (e?: React.FormEvent) => {
    e?.preventDefault();
    if (query.trim()) start({ question: query.trim(), dataset_ids: scope ? [scope] : [] });
  };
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
    ? `Planned with ${llm.llm.join(' → ')}; suggestions run without a model.`
    : 'No language model found (Claude, agy or Ollama): questions can’t be planned, suggestions still run.';
  const shownTemplates = templates
    ? [...templates].sort((a, b) => Number(b.ready) - Number(a.ready) || (a.pack === 'core' ? 1 : 0) - (b.pack === 'core' ? 1 : 0)).slice(0, 7)
    : null;

  return (
    <div style={{ height: '100%', display: 'flex', flexDirection: 'column', background: 'var(--bg)' }}>
      <PageHeader title="Home" context={`${datasets.length} dataset${datasets.length === 1 ? '' : 's'} · ask a question, reopen recent work, or start from a template`} />
      <div style={{ flex: 1, overflowY: 'auto' }}>
        <div style={{ maxWidth: 1240, margin: '0 auto', padding: '20px 24px 40px' }}>
          <form onSubmit={submit} style={askForm}>
            <label htmlFor="ask" className="label-caps" style={{ display: 'block', padding: '10px 12px 0' }}>Ask about your data</label>
            <textarea id="ask" value={query} onChange={e => setQuery(e.target.value)} rows={2} style={askInput} disabled={noData}
              placeholder={noData ? 'Add a dataset first' : 'e.g. Which regions grew fastest last year, and is growth related to price?'}
              onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(); } }} />
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '8px 10px', borderTop: '1px solid var(--line)', background: 'var(--surface-2)' }}>
              <select name="homepage-datasets-in-scope" value={scope} onChange={e => setScope(e.target.value)} style={scopeSelect} aria-label="Datasets in scope">
                <option value="">All datasets ({datasets.length})</option>
                {datasets.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
              <span style={{ flex: 1, fontSize: 12, color: 'var(--text-3)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {mic === 'recording' ? 'Recording… press the square to stop' : mic === 'transcribing' ? 'Transcribing locally (the first use downloads the speech model)…' : planHint}
              </span>
              <button type="button" onClick={toggleMic} disabled={mic === 'transcribing' || noData} title={mic === 'recording' ? 'Stop recording' : 'Speak your question'}
                style={{ ...btn('ghost', mic === 'transcribing' || noData), width: 28, padding: 0, ...(mic === 'recording' ? { color: 'var(--danger)', borderColor: 'var(--danger)' } : {}) }} aria-label="Voice input">
                {mic === 'recording' ? <Square size={13} /> : mic === 'transcribing' ? <Loader2 size={14} className="spin" /> : <Mic size={14} />}
              </button>
              <button type="submit" disabled={busy || !query.trim() || noData} style={btn('primary', busy || !query.trim() || noData)}>
                {busy ? <Loader2 size={14} className="spin" /> : <>Ask <ArrowRight size={13} /></>}
              </button>
            </div>
          </form>
          {error && <div style={{ ...errorBox, marginTop: 10 }}>{error}</div>}

          {sessionId && (
            <div style={{ marginTop: 16 }}>
              <AskSessionView key={sessionId} sessionId={sessionId} onClose={() => onSessionChange(null)} onChanged={onChanged}
                onDeleted={() => { onSessionChange(null); loadRecent(); }} onOpenInCanvas={onOpenInCanvas} />
            </div>
          )}

          {noData && (
            <div style={{ ...panel, marginTop: 20, padding: '18px 20px', display: 'flex', alignItems: 'center', gap: 16 }}>
              <Database size={20} color="var(--text-3)" />
              <div style={{ flex: 1 }}>
                <div style={{ fontWeight: 600 }}>No data yet</div>
                <div style={{ color: 'var(--text-3)', marginTop: 2 }}>Import a file, folder, URL or database table, or load the four sample datasets to try things out.</div>
              </div>
              <button style={btn()} onClick={() => onNavigate('data_sources')}><Upload size={13} /> Add data</button>
              <button style={btn()} onClick={loadSamples} disabled={samplesBusy}>{samplesBusy && <Loader2 size={13} className="spin" />} Load sample data</button>
            </div>
          )}

          <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1.35fr) minmax(300px, 1fr)', gap: 20, marginTop: 24, alignItems: 'start' }}>
            <section style={panel} aria-label="Recent work">
              <SectionHead title="Recent work" />
              {recent === null ? <div style={empty}><Loader2 size={12} className="spin" /> Loading…</div>
                : recent.length === 0 ? <div style={empty}>Nothing yet. Datasets, sheets, dashboards, pipelines, questions, papers and builds appear here.</div> : (
                  <div role="list">
                    {recent.map(item => {
                      const k = KIND[item.kind];
                      return (
                        <button key={`${item.kind}:${item.id}`} role="listitem" style={listRow} onClick={() => (item.kind === 'ask' ? onSessionChange(item.id) : onOpenItem(item))}>
                          <k.icon size={15} color="var(--text-3)" strokeWidth={1.75} style={{ flexShrink: 0 }} />
                          <span style={{ minWidth: 0, flex: 1 }}>
                            <span style={rowTitle}>{item.title}</span>
                            <span style={rowMeta}>{k.label}{item.status && item.status !== 'done' && item.status !== 'built' ? ` · ${item.status}` : ''}{item.subtitle ? ` · ${item.subtitle}` : ''}</span>
                          </span>
                          <span style={{ fontSize: 12, color: 'var(--text-3)', whiteSpace: 'nowrap' }}>{ago(item.updated_at)}</span>
                        </button>
                      );
                    })}
                  </div>
                )}
            </section>

            <div style={{ display: 'grid', gap: 20 }}>
              {!noData && (
                <section style={panel} aria-label="Suggested analyses">
                  <SectionHead title="Suggested from your data" note="run without a language model" />
                  {suggestions === null ? <div style={empty}><Loader2 size={12} className="spin" /> Looking at your datasets…</div>
                    : suggestions.length === 0 ? <div style={empty}>No suggestions for this scope: they need at least one numeric column.</div> : (
                      suggestions.map(s => (
                        <button key={s.id} style={listRow} disabled={busy} onClick={() => start({ suggestion_id: s.id, dataset_ids: [s.dataset_id] })}
                          title={s.plan.summary}>
                          <span style={{ minWidth: 0, flex: 1 }}>
                            <span style={rowTitle}>{s.title}</span>
                            <span style={rowMeta}>{SUGGESTION_LABEL[s.kind]} · {s.dataset_name} · {s.plan.nodes.length} nodes</span>
                          </span>
                          <ChevronRight size={14} color="var(--text-3)" />
                        </button>
                      ))
                    )}
                </section>
              )}
              {shownTemplates && shownTemplates.length > 0 && (
                <section style={panel} aria-label="Templates">
                  <SectionHead title="Templates" action={<button onClick={() => onOpenTemplates()} style={linkBtn}>All {templates?.length}</button>} />
                  {shownTemplates.map(t => (
                    <button key={t.id} style={listRow} onClick={() => onOpenTemplates(t.id)} title={t.description}>
                      <span style={{ minWidth: 0, flex: 1 }}>
                        <span style={rowTitle}>{t.name}</span>
                        <span style={rowMeta}>{t.pack_name} · {t.category}{t.ready ? '' : ' · needs setup'}</span>
                      </span>
                      <ChevronRight size={14} color="var(--text-3)" />
                    </button>
                  ))}
                </section>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function SectionHead({ title, note, action }: { title: string; note?: string; action?: React.ReactNode }) {
  return (
    <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, padding: '10px 14px', borderBottom: '1px solid var(--line)' }}>
      <h2 style={{ fontSize: 13, fontWeight: 600, margin: 0 }}>{title}</h2>
      {note && <span style={{ fontSize: 12, color: 'var(--text-3)' }}>{note}</span>}
      {action && <span style={{ marginLeft: 'auto' }}>{action}</span>}
    </div>
  );
}

const panel: React.CSSProperties = { background: 'var(--surface)', border: '1px solid var(--line-strong)', borderRadius: 'var(--radius-panel)', overflow: 'hidden' };
const askForm: React.CSSProperties = { ...panel, border: '1px solid var(--line-control)' };
const askInput: React.CSSProperties = {
  width: '100%', resize: 'vertical', minHeight: 52, background: 'transparent', border: 'none', outline: 'none',
  fontSize: 15, padding: '6px 12px 10px', lineHeight: 1.5,
};
const scopeSelect: React.CSSProperties = {
  maxWidth: 240, height: 28, padding: '0 6px', borderRadius: 'var(--radius-control)', fontSize: 12.5, background: 'var(--surface)',
  border: '1px solid var(--line-control)', outline: 'none',
};
const listRow: React.CSSProperties = {
  width: '100%', display: 'flex', alignItems: 'center', gap: 10, padding: '8px 14px', background: 'transparent', border: 'none',
  borderBottom: '1px solid var(--line)', cursor: 'pointer', textAlign: 'left', color: 'var(--text)',
};
const rowTitle: React.CSSProperties = { display: 'block', fontWeight: 500, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' };
const rowMeta: React.CSSProperties = { display: 'block', fontSize: 12, color: 'var(--text-3)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', marginTop: 1 };
const empty: React.CSSProperties = { padding: '12px 14px', color: 'var(--text-3)' };
const linkBtn: React.CSSProperties = { background: 'none', border: 'none', color: 'var(--accent)', cursor: 'pointer', fontSize: 12.5, padding: 0 };
