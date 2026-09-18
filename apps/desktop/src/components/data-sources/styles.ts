/** Shared inline styles, built on the design tokens in index.css (docs/DESIGN.md). */
import type React from 'react';

export const ACCENT = 'var(--accent)';
export const MUTED = 'var(--text-3)';
export const BORDER = 'var(--line)';

/** A translucent tint of a colour token, e.g. tint('var(--success)', 12) for a soft background. */
export const tint = (color: string, percent: number) => `color-mix(in srgb, ${color} ${percent}%, transparent)`;

export const KIND_COLORS: Record<string, string> = {
  upload: 'var(--viz-1)', file: 'var(--viz-3)', url: 'var(--viz-5)', database: 'var(--viz-2)', derived: 'var(--viz-4)', sample: 'var(--viz-7)',
};

export const btn = (variant: 'primary' | 'ghost' | 'danger' = 'ghost', disabled = false): React.CSSProperties => ({
  display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: 6, height: 28, padding: '0 10px',
  borderRadius: 'var(--radius-control)', fontSize: 12.5, fontWeight: 500, lineHeight: 1, whiteSpace: 'nowrap',
  cursor: disabled ? 'not-allowed' : 'pointer', opacity: disabled ? 0.5 : 1, transition: 'background 120ms, border-color 120ms',
  ...(variant === 'primary'
    ? { background: 'var(--accent)', color: 'var(--on-accent)', border: '1px solid var(--accent)' }
    : variant === 'danger'
      ? { background: 'var(--surface)', color: 'var(--danger)', border: '1px solid var(--danger)' }
      : { background: 'var(--surface)', color: 'var(--text)', border: '1px solid var(--line-strong)' }),
});

export const input: React.CSSProperties = {
  width: '100%', boxSizing: 'border-box', height: 30, padding: '0 8px', borderRadius: 'var(--radius-control)', fontSize: 13,
  color: 'var(--text)', background: 'var(--surface)', border: '1px solid var(--line-control)', outline: 'none',
};

export const label: React.CSSProperties = { fontSize: 12, fontWeight: 500, color: 'var(--text-2)', marginBottom: 4, display: 'block' };

export const pill = (color: string, active = true): React.CSSProperties => ({
  display: 'inline-flex', alignItems: 'center', gap: 4, padding: '1px 6px', borderRadius: 'var(--radius-tag)', fontSize: 11,
  fontWeight: 500, whiteSpace: 'nowrap', color, background: active ? tint(color, 12) : 'transparent', border: `1px solid ${tint(color, 35)}`,
});

export const errorBox: React.CSSProperties = {
  padding: '8px 10px', borderRadius: 'var(--radius-control)', fontSize: 12.5, color: 'var(--danger)',
  background: 'var(--danger-soft)', border: `1px solid ${tint('var(--danger)', 35)}`,
};

export const table: React.CSSProperties = { width: '100%', borderCollapse: 'collapse', fontSize: 12.5, fontVariantNumeric: 'tabular-nums' };
export const th: React.CSSProperties = {
  position: 'sticky', top: 0, background: 'var(--surface-2)', textAlign: 'left', padding: '6px 8px', fontWeight: 600,
  fontSize: 12, color: 'var(--text-2)', borderBottom: '1px solid var(--line-strong)', whiteSpace: 'nowrap',
};
export const td: React.CSSProperties = {
  padding: '5px 8px', borderBottom: '1px solid var(--line)', color: 'var(--text)',
  whiteSpace: 'nowrap', maxWidth: 280, overflow: 'hidden', textOverflow: 'ellipsis',
};

export function displayValue(v: unknown): string {
  if (v === null || v === undefined) return '∅';
  if (typeof v === 'number') return Number.isInteger(v) ? v.toLocaleString() : v.toLocaleString(undefined, { maximumFractionDigits: 4 });
  if (typeof v === 'object') return JSON.stringify(v);
  return String(v);
}
