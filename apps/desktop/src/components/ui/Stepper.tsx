/**
 * Progress of a multi-step job (docs/DESIGN.md): one row per stage with its state, detail and time. A stage that can
 * count its work (nodes run, nodes placed) shows a bar of done / total; a stage that cannot (a model thinking) shows
 * only its elapsed time and a moving bar, never an invented percentage.
 *
 * The idea of a vertical step indicator comes from React Bits "Stepper" (https://reactbits.dev, MIT + Commons Clause);
 * this is a smaller component of our own for read-only progress.
 */
import { useEffect, useState } from 'react';
import { Check, Loader2, Minus, X } from 'lucide-react';

export interface Step {
  key: string; label: string; state: 'pending' | 'running' | 'done' | 'failed' | 'skipped'; detail?: string | null;
  started?: number | null; finished?: number | null;   // seconds since the epoch
  done?: number; total?: number;
}

function seconds(s: number): string {
  return s < 60 ? `${s.toFixed(s < 10 ? 1 : 0)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
}

export function Stepper({ steps }: { steps: Step[] }) {
  const running = steps.some(s => s.state === 'running');
  const [now, setNow] = useState(() => Date.now() / 1000);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => setNow(Date.now() / 1000), 250);
    return () => clearInterval(t);
  }, [running]);
  return (
    <ol style={{ listStyle: 'none', margin: 0, padding: 0, display: 'grid', gap: 6 }} aria-label="Progress">
      {steps.map(s => {
        const took = s.started ? ((s.finished ?? (s.state === 'running' ? now : s.started)) - s.started) : null;
        const counted = s.state === 'running' && s.total != null && s.total > 0;
        return (
          <li key={s.key} style={{ display: 'grid', gridTemplateColumns: '16px 1fr auto', columnGap: 8, alignItems: 'start', fontSize: 12.5 }}
            aria-current={s.state === 'running' ? 'step' : undefined}>
            <span style={{ display: 'inline-flex', marginTop: 2 }}><StepIcon state={s.state} /></span>
            <span style={{ minWidth: 0 }}>
              <span style={{ color: s.state === 'pending' || s.state === 'skipped' ? 'var(--text-3)' : 'var(--text)', fontWeight: s.state === 'running' ? 600 : 400 }}>{s.label}</span>
              {s.detail && <span style={{ display: 'block', fontSize: 12, color: s.state === 'failed' ? 'var(--danger)' : 'var(--text-3)', overflowWrap: 'anywhere' }}>{s.detail}</span>}
              {s.state === 'running' && (
                <span role="progressbar" aria-label={s.label} aria-valuemin={0} aria-valuemax={counted ? s.total : undefined} aria-valuenow={counted ? s.done : undefined}
                  style={{ display: 'block', position: 'relative', height: 3, marginTop: 5, borderRadius: 2, background: 'var(--surface-3)', overflow: 'hidden' }}>
                  {counted
                    ? <span style={{ position: 'absolute', inset: 0, width: `${Math.round(((s.done ?? 0) / s.total!) * 100)}%`, background: 'var(--accent)', transition: 'width 200ms var(--ease)' }} />
                    : <span className="progress-indeterminate" style={{ position: 'absolute', top: 0, bottom: 0, width: '35%', background: 'var(--accent)' }} />}
                </span>
              )}
            </span>
            <span className="num" style={{ fontSize: 12, color: 'var(--text-3)', whiteSpace: 'nowrap' }}>
              {counted ? `${s.done ?? 0} of ${s.total}` : took != null && s.state !== 'skipped' && s.state !== 'pending' ? seconds(took) : ''}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

function StepIcon({ state }: { state: Step['state'] }) {
  if (state === 'running') return <Loader2 size={13} className="spin" color="var(--accent)" />;
  if (state === 'done') return <Check size={13} strokeWidth={2.25} color="var(--success)" />;
  if (state === 'failed') return <X size={13} strokeWidth={2.25} color="var(--danger)" />;
  if (state === 'skipped') return <Minus size={13} color="var(--text-3)" />;
  return <span style={{ width: 9, height: 9, margin: 2, borderRadius: '50%', border: '1.5px solid var(--line-control)' }} />;
}
