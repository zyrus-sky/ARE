import { type LucideIcon, LayoutDashboard, GitBranch, Globe, BarChart3, Database, Telescope, Grid2x2, Layers, Puzzle, BookOpen, Package } from 'lucide-react';
import { useUserStore } from '../../stores/UserStore';

export type AppPage =
  | 'bi_home'
  | 'canvas'
  | 'globe'
  | 'bi_authoring'
  | 'grid'
  | 'dashboard'
  | 'data_sources'
  | 'library'
  | 'plugins'
  | 'packs';

interface NavItem {
  page: AppPage;
  icon: LucideIcon;
  label: string;
  color: string;
}

const NAV_ITEMS: NavItem[] = [
  { page: 'bi_home',     icon: Telescope,  label: 'Home',       color: '#a78bfa' },
  { page: 'canvas',      icon: GitBranch,  label: 'Canvas',     color: '#38bdf8' },
  { page: 'globe',       icon: Globe,      label: 'Globe',      color: '#34d399' },
  { page: 'bi_authoring',icon: BarChart3,  label: 'Authoring',  color: '#f472b6' },
  { page: 'grid',        icon: Grid2x2,    label: 'Grid',       color: '#10b981' },
  { page: 'dashboard',   icon: Layers,     label: 'Dashboard',  color: '#60a5fa' },
  { page: 'data_sources',icon: Database,   label: 'Data',       color: '#fbbf24' },
  { page: 'library',     icon: BookOpen,   label: 'Library',    color: '#f59e0b' },
  { page: 'packs',       icon: Package,    label: 'Packs',      color: '#fb7185' },
  { page: 'plugins',     icon: Puzzle,     label: 'Plugins',    color: '#22d3ee' },
];

interface AppNavRailProps {
  activePage: AppPage;
  onNavigate: (page: AppPage) => void;
}

export function AppNavRail({ activePage, onNavigate }: AppNavRailProps) {
  const { initials, avatarUrl, displayName, openProfile } = useUserStore();

  return (
    <nav style={railStyle}>
      {/* Logo mark */}
      <div style={logoStyle}>
        <LayoutDashboard size={20} color="#a78bfa" />
      </div>

      <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 4, padding: '8px 0' }}>
        {NAV_ITEMS.map(({ page, icon: Icon, label, color }) => {
          const isActive = activePage === page;
          return (
            <button
              key={page}
              onClick={() => onNavigate(page)}
              title={label}
              style={itemStyle(isActive, color)}
            >
              {/* Active indicator bar */}
              {isActive && <div style={activeBar(color)} />}
              <Icon size={18} color={isActive ? color : 'rgba(255,255,255,0.4)'} />
              <span style={labelStyle(isActive, color)}>{label}</span>
            </button>
          );
        })}
      </div>

      {/* User avatar at bottom */}
      <button
        onClick={openProfile}
        title={displayName}
        style={{
          width: 36, height: 36, borderRadius: '50%', flexShrink: 0,
          background: avatarUrl ? 'transparent' : 'linear-gradient(135deg,#6366f1,#8b5cf6)',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          fontSize: 13, fontWeight: 700, color: '#fff',
          overflow: 'hidden', border: '2px solid rgba(167,139,250,0.3)',
          cursor: 'pointer', marginBottom: 8, transition: 'border-color 200ms',
        }}
        onMouseEnter={e => (e.currentTarget.style.borderColor = 'rgba(167,139,250,0.7)')}
        onMouseLeave={e => (e.currentTarget.style.borderColor = 'rgba(167,139,250,0.3)')}
      >
        {avatarUrl
          ? <img src={avatarUrl} alt="" style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
          : initials
        }
      </button>

      {/* Bottom: ARE brand */}
      <div style={brandStyle}>
        <span style={{ fontSize: 9, fontWeight: 800, color: 'rgba(255,255,255,0.2)', letterSpacing: 2, writingMode: 'vertical-rl', transform: 'rotate(180deg)' }}>
          ARE
        </span>
      </div>
    </nav>
  );
}

// ─── Styles ──────────────────────────────────────────────────────────────────

const railStyle: React.CSSProperties = {
  width: 64,
  minWidth: 64,
  height: '100%',
  background: 'rgba(8, 8, 16, 0.95)',
  borderRight: '1px solid rgba(255,255,255,0.06)',
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  zIndex: 100,
  backdropFilter: 'blur(20px)',
  flexShrink: 0,
};

const logoStyle: React.CSSProperties = {
  width: 40,
  height: 40,
  borderRadius: 10,
  background: 'rgba(167,139,250,0.12)',
  border: '1px solid rgba(167,139,250,0.25)',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  margin: '12px 0 4px',
};

function itemStyle(isActive: boolean, color: string): React.CSSProperties {
  return {
    position: 'relative',
    width: 52,
    paddingTop: 8,
    paddingBottom: 8,
    background: isActive ? `${color}18` : 'transparent',
    border: 'none',
    borderRadius: 10,
    cursor: 'pointer',
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'center',
    gap: 4,
    transition: 'background 150ms ease',
    outline: 'none',
  };
}

function activeBar(color: string): React.CSSProperties {
  return {
    position: 'absolute',
    left: 0,
    top: '20%',
    height: '60%',
    width: 3,
    borderRadius: '0 3px 3px 0',
    background: color,
  };
}

function labelStyle(isActive: boolean, color: string): React.CSSProperties {
  return {
    fontSize: 9,
    fontWeight: 700,
    letterSpacing: 0.3,
    color: isActive ? color : 'rgba(255,255,255,0.3)',
    lineHeight: 1,
  };
}

const brandStyle: React.CSSProperties = {
  padding: '12px 0',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
};
