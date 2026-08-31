import type React from 'react';

export const ACCENT = '#34d399';
export const MUTED = 'rgba(255,255,255,0.45)';
export const BORDER = 'rgba(255,255,255,0.08)';

export const KIND_COLORS: Record<string, string> = {
  upload: '#38bdf8', file: '#34d399', url: '#a78bfa', database: '#fbbf24', derived: '#f472b6', sample: '#94a3b8',
};

export const btn = (variant: 'primary' | 'ghost' | 'danger' = 'ghost', disabled = false): React.CSSProperties => ({
  display: 'inline-flex', alignItems: 'center', gap: 6, padding: '6px 12px', borderRadius: 7, fontSize: 12,
  fontWeight: 600, cursor: disabled ? 'not-allowed' : 'pointer', opacity: disabled ? 0.5 : 1, whiteSpace: 'nowrap',
  ...(variant === 'primary'
    ? { background: 'linear-gradient(135deg, #34d399, #059669)', color: '#021810', border: 'none' }
    : variant === 'danger'
      ? { background: 'rgba(248,113,113,0.1)', color: '#f87171', border: '1px solid rgba(248,113,113,0.3)' }
      : { background: 'rgba(255,255,255,0.04)', color: 'rgba(255,255,255,0.8)', border: `1px solid ${BORDER}` }),
});

export const input: React.CSSProperties = {
  width: '100%', boxSizing: 'border-box', padding: '7px 10px', borderRadius: 7, fontSize: 12, color: '#fff',
  background: 'rgba(255,255,255,0.04)', border: `1px solid ${BORDER}`, outline: 'none',
};

export const label: React.CSSProperties = { fontSize: 11, fontWeight: 600, color: MUTED, marginBottom: 4, display: 'block' };

export const pill = (color: string, active = true): React.CSSProperties => ({
  padding: '2px 8px', borderRadius: 10, fontSize: 10, fontWeight: 700, whiteSpace: 'nowrap',
  background: active ? `${color}1f` : 'transparent', border: `1px solid ${color}55`, color,
});

export const errorBox: React.CSSProperties = {
  padding: '8px 10px', borderRadius: 7, fontSize: 12, color: '#fca5a5',
  background: 'rgba(248,113,113,0.08)', border: '1px solid rgba(248,113,113,0.25)',
};

export const table: React.CSSProperties = { width: '100%', borderCollapse: 'collapse', fontSize: 11.5 };
export const th: React.CSSProperties = {
  position: 'sticky', top: 0, background: '#0d1220', textAlign: 'left', padding: '6px 8px', fontWeight: 700,
  color: 'rgba(255,255,255,0.7)', borderBottom: `1px solid ${BORDER}`, whiteSpace: 'nowrap',
};
export const td: React.CSSProperties = {
  padding: '5px 8px', borderBottom: '1px solid rgba(255,255,255,0.04)', color: 'rgba(255,255,255,0.85)',
  whiteSpace: 'nowrap', maxWidth: 280, overflow: 'hidden', textOverflow: 'ellipsis',
};

export function displayValue(v: unknown): string {
  if (v === null || v === undefined) return '∅';
  if (typeof v === 'number') return Number.isInteger(v) ? v.toLocaleString() : v.toLocaleString(undefined, { maximumFractionDigits: 4 });
  if (typeof v === 'object') return JSON.stringify(v);
  return String(v);
}
