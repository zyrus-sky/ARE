import { TRUST_STYLE } from '../flow/flowApi';

/** A tool's or block's trust level as a small badge. */
export function Trust({ level }: { level: string }) {
  const t = TRUST_STYLE[level] ?? TRUST_STYLE.unverified;
  return <span title={t.hint} style={{ fontSize: 11, fontWeight: 600, color: t.color, border: `1px solid color-mix(in srgb, ${t.color} 40%, transparent)`, background: `color-mix(in srgb, ${t.color} 8%, transparent)`, borderRadius: 'var(--radius-tag)', padding: '0 6px', lineHeight: '18px', whiteSpace: 'nowrap' }}>{t.label}</span>;
}
