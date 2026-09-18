/** A page's header (docs/DESIGN.md): serif title, one line of context, actions on the right. */
import type { ReactNode } from 'react';

export function PageHeader({ title, context, actions, children }: { title: string; context?: ReactNode; actions?: ReactNode; children?: ReactNode }) {
  return (
    <header style={{ flexShrink: 0, borderBottom: '1px solid var(--line-strong)', background: 'var(--surface)' }}>
      <div style={{ minHeight: 52, display: 'flex', alignItems: 'center', gap: 16, padding: '8px 20px' }}>
        <div style={{ minWidth: 0, flex: 1 }}>
          <h1 className="serif" style={{ fontSize: 20, fontWeight: 600, lineHeight: 1.2, margin: 0 }}>{title}</h1>
          {context && <div style={{ fontSize: 12.5, color: 'var(--text-3)', marginTop: 2, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{context}</div>}
        </div>
        {actions && <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>{actions}</div>}
      </div>
      {children}
    </header>
  );
}
