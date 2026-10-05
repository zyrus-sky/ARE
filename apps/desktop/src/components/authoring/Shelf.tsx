import { useState } from 'react';
import { X } from 'lucide-react';
import type { ShelfField } from '../../../../../packages/types/src/dataset';
import { AGG_OPTIONS, DATE_PARTS, pillText, toShelfField, readDrag } from './shelfFields';

interface PillProps {
  value: ShelfField;
  temporal: boolean;
  numeric: boolean;
  color: string;
  onChange: (f: ShelfField) => void;
  onRemove: () => void;
}

export function Pill({ value, temporal, numeric, color, onChange, onRemove }: PillProps) {
  const [open, setOpen] = useState(false);
  return (
    <span style={{ position: 'relative', display: 'inline-flex', alignItems: 'center' }}>
      <button onClick={() => setOpen(o => !o)} title="Change aggregation or grouping"
        style={{ display: 'inline-flex', alignItems: 'center', gap: 4, padding: '3px 6px 3px 9px', borderRadius: 'var(--radius-panel)', fontSize: 12, fontWeight: 600,
          background: `color-mix(in srgb, ${color} 15%, transparent)`, border: `1px solid color-mix(in srgb, ${color} 40%, transparent)`, color, cursor: 'pointer', whiteSpace: 'nowrap' }}>
        {pillText(value)}
        <span role="button" aria-label="Remove" onClick={e => { e.stopPropagation(); onRemove(); }} style={{ display: 'inline-flex', opacity: 0.7 }}><X size={11} /></span>
      </button>
      {open && (
        <div onMouseLeave={() => setOpen(false)}
          style={{ position: 'absolute', top: '115%', left: 0, zIndex: 30, background: 'var(--surface)', border: '1px solid var(--line-strong)', borderRadius: 'var(--radius-panel)', padding: 6, minWidth: 170, boxShadow: 'var(--shadow-float)' }}>
          {(value.agg !== undefined && value.agg !== null) || numeric ? (
            <>
              <div style={menuHead}>Aggregation</div>
              {!value.agg && <MenuItem active label="Dimension (group by)" onClick={() => { setOpen(false); }} />}
              {AGG_OPTIONS.map(a => (
                <MenuItem key={a.id} active={value.agg === a.id} label={a.label}
                  onClick={() => { onChange({ field: value.field, agg: a.id }); setOpen(false); }} />
              ))}
              {value.agg && <MenuItem label="Use as dimension" onClick={() => { onChange({ field: value.field }); setOpen(false); }} />}
            </>
          ) : null}
          {temporal && !value.agg && (
            <>
              <div style={menuHead}>Group dates by</div>
              {DATE_PARTS.map(p => (
                <MenuItem key={p || 'exact'} active={(value.date_part ?? '') === p} label={p || 'Exact date'}
                  onClick={() => { onChange({ field: value.field, date_part: p || null }); setOpen(false); }} />
              ))}
            </>
          )}
          {!temporal && !value.agg && !numeric && (
            <>
              <div style={menuHead}>Field</div>
              <MenuItem label="Count values (as measure)" onClick={() => { onChange({ field: value.field, agg: 'count' }); setOpen(false); }} />
              <MenuItem label="Count distinct (as measure)" onClick={() => { onChange({ field: value.field, agg: 'count_distinct' }); setOpen(false); }} />
            </>
          )}
        </div>
      )}
    </span>
  );
}

const menuHead: React.CSSProperties = { fontSize: 11, fontWeight: 600, color: 'var(--text-3)', padding: '4px 6px', textTransform: 'uppercase', letterSpacing: '0.05em' };

function MenuItem({ label, active, onClick }: { label: string; active?: boolean; onClick: () => void }) {
  return (
    <button onClick={onClick} style={{ display: 'block', width: '100%', textAlign: 'left', padding: '5px 8px', fontSize: 12, borderRadius: 'var(--radius-control)', border: 'none', cursor: 'pointer',
      background: active ? 'var(--accent-soft)' : 'transparent', color: active ? 'var(--accent)' : 'var(--text)' }}>{label}</button>
  );
}

interface ShelfProps {
  title: string;
  fields: ShelfField[];
  single?: boolean;
  isTemporal: (f: string) => boolean;
  isNumeric: (f: string) => boolean;
  onChange: (fields: ShelfField[]) => void;
}

/** A drop target holding field pills (Columns, Rows, Color, Size, Label). */
export function Shelf({ title, fields, single, isTemporal, isNumeric, onChange }: ShelfProps) {
  const [over, setOver] = useState(false);
  return (
    <div onDragOver={e => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
      onDrop={e => {
        e.preventDefault(); setOver(false);
        const d = readDrag(e);
        if (d) onChange(single ? [toShelfField(d)] : [...fields, toShelfField(d)]);
      }}
      style={{ display: 'flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '4px 8px', borderRadius: 'var(--radius-panel)', flexWrap: 'wrap',
        border: `1px dashed ${over ? 'var(--accent)' : 'var(--line-strong)'}`, background: over ? 'var(--accent-soft)' : 'var(--surface)' }}>
      <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-3)', width: single ? 46 : 62, flexShrink: 0 }}>{title}</span>
      {fields.length === 0 && <span style={{ fontSize: 12, color: 'var(--text-3)' }}>drop a field</span>}
      {fields.map((f, i) => (
        <Pill key={`${f.field}-${i}`} value={f} temporal={isTemporal(f.field)} numeric={isNumeric(f.field)}
          color={f.agg ? 'var(--success)' : 'var(--accent)'}
          onChange={nf => onChange(fields.map((x, j) => (j === i ? nf : x)))}
          onRemove={() => onChange(fields.filter((_, j) => j !== i))} />
      ))}
    </div>
  );
}
