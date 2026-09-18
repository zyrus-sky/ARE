/** The status bar (docs/DESIGN.md): the instrument's state at a glance. The container engine that runs tools and
 *  paper blocks, the model backends Ask and the agents use, work in progress, and the theme. */
import { useEffect, useState } from 'react';
import { Activity, Box, Cpu, Monitor, Moon, Sun } from 'lucide-react';
import { api } from '../../lib/api';
import { useTheme, type ThemeChoice } from '../../lib/theme';

interface SystemStatus {
  engine: { name: string | null; available: boolean; version: string | null };
  llm: string[];
  running: { kind: string; title: string; status: string }[];
}

const THEMES: { id: ThemeChoice; icon: typeof Sun; label: string }[] = [
  { id: 'light', icon: Sun, label: 'Light' }, { id: 'dark', icon: Moon, label: 'Dark' }, { id: 'system', icon: Monitor, label: 'System' },
];

export function StatusBar({ onOpenActivity }: { onOpenActivity: () => void }) {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [failed, setFailed] = useState(false);
  const { choice, setChoice } = useTheme();
  useEffect(() => {
    let alive = true;
    const load = () => api<SystemStatus>('/api/system/status')
      .then(s => { if (alive) { setStatus(s); setFailed(false); } })
      .catch(() => alive && setFailed(true));
    load();
    const t = setInterval(load, 15_000);
    return () => { alive = false; clearInterval(t); };
  }, []);

  const engine = status?.engine;
  return (
    <footer style={bar} role="status">
      {failed ? <Item dot="var(--danger)" icon={Cpu} text="Backend unreachable" title="The ARE backend (port 8000) is not answering" /> : (
        <>
          <Item dot={engine?.available ? 'var(--success)' : 'var(--warning)'} icon={Box}
            text={engine?.available ? `${engine.name} ${engine.version}` : engine?.name ? `${engine.name} not running` : 'No container engine'}
            title={engine?.available ? 'Container engine for tools and paper blocks' : 'Start the Podman machine (podman machine start) or Docker Desktop to run tools and blocks'} />
          <Item icon={Cpu} text={status?.llm.length ? status.llm.join(' · ') : 'No model backend'}
            title={status?.llm.length ? 'Model backends, in the order Ask and the agents try them' : 'No Claude, agy or Ollama found: Ask can only run suggestions'} />
          <button onClick={onOpenActivity} style={{ ...itemStyle, cursor: 'pointer', background: 'none', border: 'none' }} title="Activity">
            <Activity size={12} />
            {status?.running.length ? <span style={{ color: 'var(--accent)' }}>{status.running.length} running</span> : 'Activity'}
          </button>
        </>
      )}
      <span style={{ flex: 1 }} />
      <span style={itemStyle}><kbd style={kbd}>Ctrl K</kbd> commands</span>
      <div style={{ display: 'flex', border: '1px solid var(--line)', borderRadius: 'var(--radius-control)', overflow: 'hidden' }} role="radiogroup" aria-label="Theme">
        {THEMES.map(t => (
          <button key={t.id} role="radio" aria-checked={choice === t.id} title={`${t.label} theme`} onClick={() => setChoice(t.id)}
            style={{ height: 18, width: 24, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', border: 'none', cursor: 'pointer',
                     background: choice === t.id ? 'var(--surface-3)' : 'transparent', color: choice === t.id ? 'var(--text)' : 'var(--text-3)' }}>
            <t.icon size={11} />
          </button>
        ))}
      </div>
    </footer>
  );
}

function Item({ icon: Icon, text, title, dot }: { icon: typeof Cpu; text: string; title: string; dot?: string }) {
  return (
    <span style={itemStyle} title={title}>
      {dot && <span style={{ width: 7, height: 7, borderRadius: '50%', background: dot, flexShrink: 0 }} />}
      <Icon size={12} />
      <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: 260 }}>{text}</span>
    </span>
  );
}

const bar: React.CSSProperties = {
  height: 26, flexShrink: 0, display: 'flex', alignItems: 'center', gap: 16, padding: '0 10px', fontSize: 12,
  color: 'var(--text-2)', background: 'var(--surface-2)', borderTop: '1px solid var(--line-strong)',
};
const itemStyle: React.CSSProperties = { display: 'inline-flex', alignItems: 'center', gap: 6, color: 'var(--text-2)', fontSize: 12, padding: 0 };
const kbd: React.CSSProperties = {
  fontFamily: '"IBM Plex Mono", monospace', fontSize: 11, border: '1px solid var(--line)', borderRadius: 'var(--radius-tag)', padding: '0 4px', background: 'var(--surface)',
};
