/** A modal dialog (docs/DESIGN.md): scrim, one bordered panel with a title bar, a scrolling body and an optional footer
 *  of actions on the right. Esc and a click on the scrim close it unless `busy`. `flush` hands the body's layout to the
 *  children (no padding, no scrolling: for split views that scroll their own panes). */
import { useEffect, useRef, type ReactNode } from 'react';
import { X } from 'lucide-react';

export function Dialog({ title, context, onClose, busy = false, width = 460, height, flush = false, footer, children }: {
  title: ReactNode; context?: ReactNode; onClose: () => void; busy?: boolean; width?: number | string; height?: string; flush?: boolean;
  footer?: ReactNode; children: ReactNode;
}) {
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Keep focus inside the dialog for keyboard and screen-reader users (an autoFocus field inside wins)
    if (panel.current && !panel.current.contains(document.activeElement)) panel.current.focus();
  }, []);
  return (
    <div style={{ position: 'fixed', inset: 0, zIndex: 1000, background: 'var(--scrim)', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}
      onMouseDown={e => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div ref={panel} role="dialog" aria-modal="true" aria-label={typeof title === 'string' ? title : undefined} tabIndex={-1}
        onKeyDown={e => { if (e.key === 'Escape' && !busy) { e.stopPropagation(); onClose(); } }}
        style={{ width, height, maxWidth: '100%', maxHeight: '90vh', display: 'flex', flexDirection: 'column', outline: 'none', color: 'var(--text)',
                 background: 'var(--surface)', border: '1px solid var(--line-strong)', borderRadius: 'var(--radius-panel)', boxShadow: 'var(--shadow-float)' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '12px 12px 12px 20px', borderBottom: '1px solid var(--line)' }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <h2 style={{ fontSize: 15, fontWeight: 600, lineHeight: 1.3 }}>{title}</h2>
            {context && <div style={{ fontSize: 12.5, color: 'var(--text-3)', marginTop: 1 }}>{context}</div>}
          </div>
          <button onClick={onClose} disabled={busy} aria-label="Close"
            style={{ width: 28, height: 28, display: 'inline-flex', alignItems: 'center', justifyContent: 'center', border: 'none', borderRadius: 'var(--radius-control)',
                     background: 'transparent', color: 'var(--text-2)', cursor: busy ? 'not-allowed' : 'pointer' }}>
            <X size={15} />
          </button>
        </div>
        {flush
          ? <div style={{ flex: 1, minHeight: 0, display: 'flex' }}>{children}</div>
          : <div style={{ padding: '16px 20px', overflowY: 'auto', minHeight: 0 }}>{children}</div>}
        {footer && (
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: 8, padding: '12px 20px', borderTop: '1px solid var(--line)', background: 'var(--surface-2)',
                        borderRadius: '0 0 var(--radius-panel) var(--radius-panel)' }}>
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}
