/**
 * Choose a dataset with the Data page's search (name, description, tag or column). Used where a plain list grows
 * long: the Grid and Authoring. Keyboard: type to search, arrows to move, Enter to choose, Escape to close.
 */
import { useEffect, useRef, useState } from 'react';
import { ChevronDown, Search } from 'lucide-react';
import type { DatasetInfo } from '../../../../../packages/types/src/dataset';
import { matchesDataset } from './datasetSearch';

interface Props {
  datasets: DatasetInfo[];
  value: string;
  onChange: (id: string) => void;
  width?: number | string;
  name?: string;
  /** which edge of the button the list lines up with */
  align?: 'left' | 'right';
}

export function DatasetPicker({ datasets, value, onChange, width = 280, name = 'dataset-picker', align = 'right' }: Props) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const [active, setActive] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  const current = datasets.find(d => d.id === value);
  const shown = datasets.filter(d => matchesDataset(d, q));

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    document.addEventListener('mousedown', away);
    return () => document.removeEventListener('mousedown', away);
  }, [open]);

  const choose = (id: string) => { onChange(id); setOpen(false); setQ(''); };
  const toggle = () => { setOpen(o => !o); setQ(''); setActive(0); };

  return (
    <div ref={box} style={{ position: 'relative', width }}>
      <button type="button" onClick={toggle} aria-haspopup="listbox" aria-expanded={open} aria-label="Dataset"
        style={{ width: '100%', height: 28, display: 'flex', alignItems: 'center', gap: 6, background: 'var(--surface)', border: '1px solid var(--line-control)',
          color: 'var(--text)', borderRadius: 'var(--radius-control)', padding: '0 8px', fontSize: 12.5, cursor: 'pointer', textAlign: 'left' }}>
        <span style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {current ? current.name : datasets.length ? 'Choose a dataset' : 'No datasets: add one on the Data page'}
        </span>
        {current && <span className="num" style={{ color: 'var(--text-3)', fontSize: 11.5 }}>{current.row_count.toLocaleString()} rows</span>}
        <ChevronDown size={13} color="var(--text-3)" />
      </button>
      {open && (
        <div style={{ position: 'absolute', top: 'calc(100% + 4px)', [align]: 0, minWidth: '100%', width: 360, maxWidth: '90vw', zIndex: 40, background: 'var(--surface)',
          border: '1px solid var(--line-strong)', borderRadius: 'var(--radius-panel)', boxShadow: 'var(--shadow-float)', display: 'flex', flexDirection: 'column', maxHeight: 380 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '6px 8px', borderBottom: '1px solid var(--line)' }}>
            <Search size={13} color="var(--text-3)" />
            <input name={name} autoFocus value={q} placeholder="Search by name, column or tag" aria-label="Search datasets"
              onChange={e => { setQ(e.target.value); setActive(0); }}
              onKeyDown={e => {
                if (e.key === 'Escape') setOpen(false);
                else if (e.key === 'ArrowDown') { e.preventDefault(); setActive(a => Math.min(a + 1, shown.length - 1)); }
                else if (e.key === 'ArrowUp') { e.preventDefault(); setActive(a => Math.max(a - 1, 0)); }
                else if (e.key === 'Enter' && shown[active]) choose(shown[active].id);
              }}
              style={{ flex: 1, minWidth: 0, border: 'none', outline: 'none', background: 'transparent', color: 'var(--text)', fontSize: 12.5 }} />
          </div>
          <div role="listbox" aria-label="Datasets" style={{ overflowY: 'auto', padding: 4 }}>
            {shown.length === 0 && <div style={{ padding: 10, fontSize: 12, color: 'var(--text-3)' }}>No dataset matches.</div>}
            {shown.map((d, i) => (
              <div key={d.id} role="option" aria-selected={d.id === value} onMouseEnter={() => setActive(i)} onClick={() => choose(d.id)}
                style={{ display: 'flex', alignItems: 'baseline', gap: 8, padding: '6px 8px', borderRadius: 'var(--radius-control)', cursor: 'pointer', fontSize: 12.5,
                  background: i === active ? 'var(--surface-2)' : 'transparent', fontWeight: d.id === value ? 600 : 400 }}>
                <span style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{d.name}</span>
                <span className="num" style={{ color: 'var(--text-3)', fontSize: 11.5, whiteSpace: 'nowrap' }}>{d.row_count.toLocaleString()} rows · {d.columns.length} cols</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
