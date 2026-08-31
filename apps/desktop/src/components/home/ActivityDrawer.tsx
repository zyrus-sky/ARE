import { useEffect, useState } from 'react';
import { Activity as ActivityIcon, ChevronDown, ChevronRight, Loader2, X } from 'lucide-react';
import { errorBox } from '../data-sources/styles';
import { ago, homeApi, type Activity } from './homeApi';

const KIND_LABEL: Record<Activity['kind'], string> = { run: 'Pipeline run', ask: 'Ask', paper: 'Paper intake', build: 'Sandbox build' };
const KIND_COLOR: Record<Activity['kind'], string> = { run: '#38bdf8', ask: '#a78bfa', paper: '#f59e0b', build: '#22d3ee' };
const BAD = new Set(['error', 'failed', 'blocked', 'unavailable']);
const RUNNING = new Set(['running', 'queued', 'planning', 'repairing', 'explaining']);

function duration(a: { start: number | null; end: number | null }): string {
  if (!a.start) return '';
  const s = ((a.end ?? Date.now() / 1000) - a.start);
  return s < 1 ? `${Math.round(s * 1000)} ms` : s < 120 ? `${s.toFixed(1)} s` : `${Math.round(s / 60)} min`;
}

/** Recent work across the app with its parts and real timings (flow engine, Ask, paper intake, builds). */
export function ActivityDrawer({ onClose }: { onClose: () => void }) {
  const [items, setItems] = useState<Activity[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<Record<string, boolean>>({});

  useEffect(() => {
    let alive = true;
    const load = () => homeApi.activity(60).then(a => { if (alive) { setItems(a); setError(null); } }).catch(e => alive && setError((e as Error).message));
    load();
    const t = setInterval(load, 3000);
    return () => { alive = false; clearInterval(t); };
  }, []);

  return (
    <aside style={drawer} aria-label="Activity">
      <header style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '14px 16px', borderBottom: '1px solid rgba(255,255,255,0.06)' }}>
        <ActivityIcon size={15} color="#38bdf8" />
        <div style={{ fontWeight: 700, fontSize: 13.5, flex: 1 }}>Activity</div>
        <button onClick={onClose} aria-label="Close activity" style={{ background: 'none', border: 'none', color: 'rgba(255,255,255,0.6)', cursor: 'pointer' }}><X size={15} /></button>
      </header>
      <div style={{ flex: 1, overflowY: 'auto', padding: 12, display: 'grid', gap: 6, alignContent: 'start' }}>
        {error && <div style={errorBox}>{error}</div>}
        {!items && !error && <div style={{ fontSize: 12, color: 'rgba(255,255,255,0.5)' }}><Loader2 size={12} className="spin" /> Loading…</div>}
        {items?.length === 0 && <div style={{ fontSize: 12, color: 'rgba(255,255,255,0.5)', padding: 8 }}>Nothing has run yet. Pipeline runs, questions, paper intake and builds appear here with their timings.</div>}
        {items?.map(a => {
          const key = `${a.kind}:${a.id}`, isOpen = !!open[key];
          const total = a.spans.reduce((m, s) => Math.max(m, s.duration_ms ?? 0), 0);
          const color = BAD.has(a.status) ? '#f87171' : RUNNING.has(a.status) ? '#38bdf8' : '#34d399';
          return (
            <div key={key} style={{ borderRadius: 9, background: 'rgba(255,255,255,0.025)', border: '1px solid rgba(255,255,255,0.05)' }}>
              <button onClick={() => setOpen(m => ({ ...m, [key]: !isOpen }))} style={row}>
                {isOpen ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                <span style={{ width: 7, height: 7, borderRadius: 4, background: color, flexShrink: 0 }} />
                <span style={{ flex: 1, minWidth: 0, textAlign: 'left' }}>
                  <span style={{ display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontWeight: 600 }}>{a.title}</span>
                  <span style={{ fontSize: 10.5, color: KIND_COLOR[a.kind] }}>{KIND_LABEL[a.kind]}</span>
                  <span style={{ fontSize: 10.5, color: 'rgba(255,255,255,0.4)' }}> · {a.status} · {ago(a.start)}</span>
                </span>
                <span style={{ fontSize: 11, color: 'rgba(255,255,255,0.5)' }}>{duration(a)}</span>
              </button>
              {isOpen && (
                <div style={{ padding: '0 10px 10px 30px', display: 'grid', gap: 4 }}>
                  {a.spans.length === 0 && <div style={{ fontSize: 11, color: 'rgba(255,255,255,0.4)' }}>No parts recorded.</div>}
                  {a.spans.map((s, i) => (
                    <div key={i} title={s.detail || undefined}>
                      <div style={{ display: 'flex', gap: 6, fontSize: 11, color: BAD.has(s.status) ? '#fca5a5' : 'rgba(255,255,255,0.7)' }}>
                        <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{s.name}</span>
                        <span style={{ color: 'rgba(255,255,255,0.4)' }}>{s.status}{s.duration_ms != null ? ` · ${s.duration_ms < 1000 ? `${Math.round(s.duration_ms)} ms` : `${(s.duration_ms / 1000).toFixed(1)} s`}` : ''}</span>
                      </div>
                      {total > 0 && s.duration_ms != null && (
                        <div style={{ height: 3, borderRadius: 2, background: 'rgba(255,255,255,0.05)', marginTop: 2 }}>
                          <div style={{ width: `${Math.max(2, (s.duration_ms / total) * 100)}%`, height: '100%', borderRadius: 2, background: KIND_COLOR[a.kind] }} />
                        </div>
                      )}
                      {s.detail && BAD.has(s.status) && <div style={{ fontSize: 10.5, color: '#fca5a5', marginTop: 2, wordBreak: 'break-word' }}>{s.detail}</div>}
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </aside>
  );
}

const drawer: React.CSSProperties = {
  position: 'absolute', top: 0, right: 0, bottom: 0, width: 380, maxWidth: '100%', zIndex: 20, display: 'flex', flexDirection: 'column',
  background: 'rgba(9,12,22,0.97)', borderLeft: '1px solid rgba(255,255,255,0.08)', boxShadow: '-12px 0 40px rgba(0,0,0,0.45)', color: '#e2e8f0',
};
const row: React.CSSProperties = {
  width: '100%', display: 'flex', alignItems: 'center', gap: 8, padding: '8px 10px', fontSize: 12, color: '#e2e8f0',
  background: 'none', border: 'none', cursor: 'pointer',
};
