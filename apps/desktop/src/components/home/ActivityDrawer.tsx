import { useEffect, useState } from 'react';
import { Activity as ActivityIcon, ChevronDown, ChevronRight, Loader2, X } from 'lucide-react';
import { errorBox } from '../data-sources/styles';
import { AnimatedList } from '../ui/AnimatedList';
import { ago, homeApi, type Activity } from './homeApi';

const KIND_LABEL: Record<Activity['kind'], string> = { run: 'Pipeline run', ask: 'Ask', paper: 'Paper intake', build: 'Sandbox build' };
const KIND_COLOR: Record<Activity['kind'], string> = { run: 'var(--viz-1)', ask: 'var(--viz-5)', paper: 'var(--viz-2)', build: 'var(--viz-3)' };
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
      <header style={{ display: 'flex', alignItems: 'center', gap: 8, height: 44, padding: '0 14px', borderBottom: '1px solid var(--line-strong)' }}>
        <ActivityIcon size={15} color="var(--text-3)" />
        <h2 style={{ fontWeight: 600, fontSize: 14, flex: 1, margin: 0 }}>Activity</h2>
        <button onClick={onClose} aria-label="Close activity" style={{ background: 'none', border: 'none', color: 'var(--text-2)', cursor: 'pointer', display: 'inline-flex' }}><X size={15} /></button>
      </header>
      <div style={{ flex: 1, overflowY: 'auto' }}>
        {error && <div style={errorBox}>{error}</div>}
        {!items && !error && <div style={{ fontSize: 12, color: 'var(--text-3)' }}><Loader2 size={12} className="spin" /> Loading…</div>}
        {items?.length === 0 && <div style={{ fontSize: 12, color: 'var(--text-3)', padding: 8 }}>Nothing has run yet. Pipeline runs, questions, paper intake and builds appear here with their timings.</div>}
        {items && <AnimatedList items={items} keyOf={a => `${a.kind}:${a.id}`} render={a => {
          const key = `${a.kind}:${a.id}`, isOpen = !!open[key];
          const total = a.spans.reduce((m, s) => Math.max(m, s.duration_ms ?? 0), 0);
          const color = BAD.has(a.status) ? 'var(--danger)' : RUNNING.has(a.status) ? 'var(--accent)' : 'var(--success)';
          return (
            <div style={{ borderBottom: '1px solid var(--line)' }}>
              <button onClick={() => setOpen(m => ({ ...m, [key]: !isOpen }))} style={row}>
                {isOpen ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                <span style={{ width: 7, height: 7, borderRadius: 'var(--radius-control)', background: color, flexShrink: 0 }} />
                <span style={{ flex: 1, minWidth: 0, textAlign: 'left' }}>
                  <span style={{ display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontWeight: 500 }}>{a.title}</span>
                  <span style={{ fontSize: 12, color: 'var(--text-3)' }}>{KIND_LABEL[a.kind]} · {a.status} · {ago(a.start)}</span>
                </span>
                <span className="num" style={{ fontSize: 12, color: 'var(--text-3)' }}>{duration(a)}</span>
              </button>
              {isOpen && (
                <div style={{ padding: '0 10px 10px 30px', display: 'grid', gap: 4 }}>
                  {a.spans.length === 0 && <div style={{ fontSize: 12, color: 'var(--text-3)' }}>No parts recorded.</div>}
                  {a.spans.map((s, i) => (
                    <div key={i} title={s.detail || undefined}>
                      <div style={{ display: 'flex', gap: 6, fontSize: 12, color: BAD.has(s.status) ? 'var(--danger)' : 'var(--text-2)' }}>
                        <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{s.name}</span>
                        <span style={{ color: 'var(--text-3)' }}>{s.status}{s.duration_ms != null ? ` · ${s.duration_ms < 1000 ? `${Math.round(s.duration_ms)} ms` : `${(s.duration_ms / 1000).toFixed(1)} s`}` : ''}</span>
                      </div>
                      {total > 0 && s.duration_ms != null && (
                        <div style={{ height: 3, borderRadius: 'var(--radius-tag)', background: 'var(--surface-2)', marginTop: 2 }}>
                          <div style={{ width: `${Math.max(2, (s.duration_ms / total) * 100)}%`, height: '100%', borderRadius: 'var(--radius-tag)', background: KIND_COLOR[a.kind] }} />
                        </div>
                      )}
                      {s.detail && BAD.has(s.status) && <div style={{ fontSize: 11, color: 'var(--danger)', marginTop: 2, wordBreak: 'break-word' }}>{s.detail}</div>}
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        }} />}
      </div>
    </aside>
  );
}

const drawer: React.CSSProperties = {
  position: 'absolute', top: 0, right: 0, bottom: 0, width: 380, maxWidth: '100%', zIndex: 20, display: 'flex', flexDirection: 'column',
  background: 'var(--surface)', borderLeft: '1px solid var(--line-strong)', boxShadow: 'var(--shadow-float)', color: 'var(--text)',
};
const row: React.CSSProperties = {
  width: '100%', display: 'flex', alignItems: 'center', gap: 8, padding: '8px 12px', fontSize: 13, color: 'var(--text)', textAlign: 'left',
  background: 'none', border: 'none', cursor: 'pointer',
};
