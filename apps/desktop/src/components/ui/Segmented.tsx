/** A segmented control for switching views within a page (docs/DESIGN.md): one bordered group, the selected segment
 *  on the raised surface. Arrow keys move between segments. */
export function Segmented<T extends string>({ value, options, onChange, label }: {
  value: T; options: [T, string][]; onChange: (v: T) => void; label?: string;
}) {
  const move = (dir: number) => {
    const i = options.findIndex(([v]) => v === value);
    onChange(options[(i + dir + options.length) % options.length][0]);
  };
  return (
    <div role="tablist" aria-label={label} style={{ display: 'inline-flex', flexWrap: 'wrap', maxWidth: '100%', padding: 2, gap: 2, borderRadius: 'var(--radius-control)', background: 'var(--surface-2)', border: '1px solid var(--line-strong)' }}
      onKeyDown={e => { if (e.key === 'ArrowRight') move(1); if (e.key === 'ArrowLeft') move(-1); }}>
      {options.map(([v, text]) => {
        const on = v === value;
        return (
          <button key={v} role="tab" aria-selected={on} tabIndex={on ? 0 : -1} onClick={() => onChange(v)}
            style={{ height: 24, padding: '0 10px', border: 'none', borderRadius: 3, cursor: 'pointer', fontSize: 12.5,
                     fontWeight: on ? 600 : 400, color: on ? 'var(--text)' : 'var(--text-2)', background: on ? 'var(--surface)' : 'transparent',
                     boxShadow: on ? '0 0 0 1px var(--line-strong)' : 'none' }}>
            {text}
          </button>
        );
      })}
    </div>
  );
}
