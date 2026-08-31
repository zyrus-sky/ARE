import { TRUST_STYLE } from '../flow/flowApi';

/** A tool's or block's trust level as a small badge. */
export function Trust({ level }: { level: string }) {
  const t = TRUST_STYLE[level] ?? TRUST_STYLE.unverified;
  return <span title={t.hint} style={{ fontSize: 10.5, fontWeight: 700, color: t.color, border: `1px solid ${t.color}66`, background: `${t.color}14`, borderRadius: 5, padding: '1px 7px', whiteSpace: 'nowrap' }}>{t.label}</span>;
}
