import { useEffect, useState } from 'react';
import { Loader2, X } from 'lucide-react';
import type { DashboardSpec } from '../../../../../packages/types/src/dataset';
import { dashboards } from '../../lib/api';
import { btn, errorBox, input } from '../data-sources/styles';

interface Props {
  sheetId: string;
  title: string;
  onDone: (dash: DashboardSpec) => void;
  onClose: () => void;
}

/** Add a saved sheet to an existing or a new dashboard, below its current widgets. */
export function PinDialog({ sheetId, title, onDone, onClose }: Props) {
  const [list, setList] = useState<DashboardSpec[] | null>(null);
  const [target, setTarget] = useState<string>('new');
  const [newName, setNewName] = useState('My dashboard');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    dashboards.list().then(l => { setList(l); if (l[0]?.id) setTarget(l[0].id); }).catch(e => setError((e as Error).message));
  }, []);

  const pin = async () => {
    setBusy(true); setError(null);
    try {
      const base: DashboardSpec = target === 'new'
        ? { name: newName.trim() || 'Dashboard', widgets: [], filters: [] }
        : await dashboards.get(target);
      const bottom = base.widgets.reduce((m, w) => Math.max(m, w.y + w.h), 0);
      const saved = await dashboards.save({
        ...base,
        widgets: [...base.widgets, { id: crypto.randomUUID().replace(/-/g, '').slice(0, 12), kind: 'sheet', sheet_id: sheetId, title, x: 0, y: bottom, w: 6, h: 5 }],
      });
      onDone(saved);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ position: 'fixed', inset: 0, zIndex: 1000, background: 'rgba(0,0,0,0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
      onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}>
      <div style={{ width: 380, background: '#0b0f19', border: '1px solid rgba(255,255,255,0.1)', borderRadius: 12, padding: 16, color: '#fff' }}>
        <div style={{ display: 'flex', alignItems: 'center', marginBottom: 12 }}>
          <div style={{ fontSize: 14, fontWeight: 800 }}>Pin “{title}” to a dashboard</div>
          <button style={{ ...btn(), marginLeft: 'auto', padding: 4 }} onClick={onClose} aria-label="Close"><X size={13} /></button>
        </div>
        {!list && !error && <div style={{ fontSize: 12, color: 'rgba(255,255,255,0.5)' }}><Loader2 size={12} className="spin" /> Loading dashboards…</div>}
        <div style={{ display: 'grid', gap: 6 }}>
          {list?.map(d => (
            <label key={d.id} style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13, cursor: 'pointer' }}>
              <input type="radio" checked={target === d.id} onChange={() => setTarget(d.id!)} /> {d.name}
              <span style={{ fontSize: 11, color: 'rgba(255,255,255,0.4)' }}>{d.widgets.length} widgets</span>
            </label>
          ))}
          <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13, cursor: 'pointer' }}>
            <input type="radio" checked={target === 'new'} onChange={() => setTarget('new')} /> New dashboard
          </label>
          {target === 'new' && <input style={input} value={newName} onChange={e => setNewName(e.target.value)} placeholder="Dashboard name" />}
        </div>
        {error && <div style={{ ...errorBox, marginTop: 10 }}>{error}</div>}
        <div style={{ display: 'flex', gap: 8, marginTop: 14, justifyContent: 'flex-end' }}>
          <button style={btn()} onClick={onClose}>Cancel</button>
          <button style={btn('primary', busy)} disabled={busy} onClick={pin}>{busy && <Loader2 size={12} className="spin" />} Pin</button>
        </div>
      </div>
    </div>
  );
}
