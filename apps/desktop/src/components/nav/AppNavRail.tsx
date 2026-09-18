/** The app sidebar (docs/DESIGN.md): labelled, grouped navigation, collapsible to icons, with a command-palette entry. */
import { useState } from 'react';
import { PanelLeftClose, PanelLeftOpen, Search } from 'lucide-react';
import { NAV_GROUPS, type AppPage } from './navItems';
import { useUserStore } from '../../stores/UserStore';

export type { AppPage } from './navItems';

const KEY = 'are.sidebar.collapsed';

interface Props {
  activePage: AppPage;
  onNavigate: (page: AppPage) => void;
  onOpenPalette?: () => void;
}

export function AppNavRail({ activePage, onNavigate, onOpenPalette }: Props) {
  const { initials, avatarUrl, displayName, openProfile } = useUserStore();
  const [collapsed, setCollapsed] = useState(() => { try { return localStorage.getItem(KEY) === '1'; } catch { return false; } });
  const toggle = () => setCollapsed(c => {
    try { localStorage.setItem(KEY, c ? '0' : '1'); } catch { /* per-session only */ }
    return !c;
  });
  const w = collapsed ? 52 : 200;

  return (
    <nav style={{ width: w, minWidth: w, height: '100%', display: 'flex', flexDirection: 'column', background: 'var(--surface-2)',
                  borderRight: '1px solid var(--line-strong)', transition: 'width 160ms var(--ease), min-width 160ms var(--ease)' }} aria-label="Main">
      <div style={{ height: 44, display: 'flex', alignItems: 'center', gap: 8, padding: collapsed ? 0 : '0 14px', justifyContent: collapsed ? 'center' : 'space-between' }}>
        {!collapsed && (
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 6 }}>
            <span className="serif" style={{ fontSize: 16, fontWeight: 600, letterSpacing: '0.02em' }}>ARE</span>
            <span style={{ fontSize: 12, color: 'var(--text-3)' }}>Research Engine</span>
          </div>
        )}
        <button onClick={toggle} style={iconBtn} title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}>
          {collapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
        </button>
      </div>

      <div style={{ padding: collapsed ? '0 8px 6px' : '0 10px 6px' }}>
        <button onClick={onOpenPalette} style={{ ...searchBtn, justifyContent: collapsed ? 'center' : 'flex-start' }} title="Search or jump to… (Ctrl K)">
          <Search size={14} color="var(--text-3)" />
          {!collapsed && <><span style={{ flex: 1, textAlign: 'left', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>Search…</span><kbd style={kbd}>Ctrl K</kbd></>}
        </button>
      </div>

      <div style={{ flex: 1, overflowY: 'auto', padding: collapsed ? '0 8px' : '0 10px' }}>
        {NAV_GROUPS.map((g, gi) => (
          <div key={gi} style={{ marginTop: gi ? 14 : 4 }}>
            {g.label && !collapsed && <div className="label-caps" style={{ padding: '0 8px 4px' }}>{g.label}</div>}
            {g.label && collapsed && <div style={{ height: 1, background: 'var(--line)', margin: '0 6px 8px' }} />}
            {g.items.map(({ page, icon: Icon, label, hint }) => {
              const active = activePage === page;
              return (
                <button key={page} onClick={() => onNavigate(page)} title={collapsed ? label : hint} aria-current={active ? 'page' : undefined}
                  style={{ ...navItem, justifyContent: collapsed ? 'center' : 'flex-start', padding: collapsed ? 0 : '0 8px',
                           background: active ? 'var(--surface)' : 'transparent', color: active ? 'var(--text)' : 'var(--text-2)',
                           fontWeight: active ? 600 : 400, boxShadow: active ? 'inset 0 0 0 1px var(--line-strong)' : 'none' }}>
                  <Icon size={16} color={active ? 'var(--accent)' : 'var(--text-3)'} strokeWidth={1.75} />
                  {!collapsed && label}
                </button>
              );
            })}
          </div>
        ))}
      </div>

      <button onClick={openProfile} title={displayName} style={{ ...navItem, height: 44, margin: collapsed ? '0 8px 6px' : '0 10px 6px',
              padding: collapsed ? 0 : '0 8px', justifyContent: collapsed ? 'center' : 'flex-start', color: 'var(--text-2)', width: 'auto' }}>
        <span style={{ width: 24, height: 24, borderRadius: '50%', flexShrink: 0, overflow: 'hidden', display: 'inline-flex', alignItems: 'center',
                       justifyContent: 'center', fontSize: 11, fontWeight: 600, background: 'var(--surface-3)', color: 'var(--text)',
                       border: '1px solid var(--line-strong)' }}>
          {avatarUrl ? <img src={avatarUrl} alt="" style={{ width: '100%', height: '100%', objectFit: 'cover' }} /> : initials}
        </span>
        {!collapsed && <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{displayName || 'Profile'}</span>}
      </button>
    </nav>
  );
}

const iconBtn: React.CSSProperties = {
  width: 28, height: 28, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', borderRadius: 'var(--radius-control)',
  border: 'none', background: 'transparent', color: 'var(--text-3)', cursor: 'pointer',
};
const searchBtn: React.CSSProperties = {
  width: '100%', height: 30, display: 'flex', alignItems: 'center', gap: 8, padding: '0 8px', borderRadius: 'var(--radius-control)',
  border: '1px solid var(--line-strong)', background: 'var(--surface)', color: 'var(--text-3)', cursor: 'pointer', fontSize: 12.5,
};
const kbd: React.CSSProperties = {
  fontFamily: '"IBM Plex Mono", monospace', fontSize: 11, color: 'var(--text-3)', border: '1px solid var(--line)', borderRadius: 'var(--radius-tag)',
  padding: '0 4px', background: 'var(--surface-2)',
};
const navItem: React.CSSProperties = {
  width: '100%', height: 30, display: 'flex', alignItems: 'center', gap: 9, borderRadius: 'var(--radius-control)', border: 'none',
  cursor: 'pointer', fontSize: 13, textAlign: 'left', marginBottom: 1, transition: 'background 120ms var(--ease)',
};
