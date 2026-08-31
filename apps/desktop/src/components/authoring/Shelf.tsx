import { useState } from 'react';
import { X } from 'lucide-react';
import type { AggFn, DatePart, ShelfField } from '../../../../../packages/types/src/dataset';

export const FIELD_MIME = 'application/x-are-field';
export interface DragField { field: string; role: 'dimension' | 'measure'; temporal: boolean }

export const AGG_OPTIONS: { id: AggFn | 'none'; label: string }[] = [
  { id: 'sum', label: 'Sum' }, { id: 'avg', label: 'Average' }, { id: 'median', label: 'Median' }, { id: 'min', label: 'Min' },
  { id: 'max', label: 'Max' }, { id: 'count', label: 'Count' }, { id: 'count_distinct', label: 'Count distinct' },
  { id: 'stddev', label: 'Std. dev.' }, { id: 'var', label: 'Variance' }, { id: 'p25', label: '25th pct' }, { id: 'p75', label: '75th pct' },
  { id: 'none', label: 'Row by row' },
];
export const DATE_PARTS: (DatePart | '')[] = ['', 'year', 'quarter', 'month', 'week', 'day', 'hour'];
const AGG_SHORT: Record<string, string> = { sum: 'SUM', avg: 'AVG', median: 'MEDIAN', min: 'MIN', max: 'MAX', count: 'CNT', count_distinct: 'CNTD', stddev: 'STDEV', var: 'VAR', p25: 'P25', p75: 'P75', none: 'ROW' };

export function pillText(f: ShelfField): string {
  if (f.agg) return `${AGG_SHORT[f.agg]}(${f.field})`;
  if (f.date_part) return `${f.date_part.toUpperCase()}(${f.field})`;
  if (f.bin) return `${f.field} (bin ${f.bin})`;
  return f.field;
}

/** Turn a dropped field into a shelf entry: measures get an aggregation, dates a month grouping. */
export function toShelfField(d: DragField): ShelfField {
  if (d.role === 'measure') return { field: d.field, agg: 'sum' };
  if (d.temporal) return { field: d.field, date_part: 'month' };
  return { field: d.field };
}

export function readDrag(e: React.DragEvent): DragField | null {
  try { return JSON.parse(e.dataTransfer.getData(FIELD_MIME)) as DragField; } catch { return null; }
}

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
        style={{ display: 'inline-flex', alignItems: 'center', gap: 4, padding: '3px 6px 3px 9px', borderRadius: 12, fontSize: 11, fontWeight: 600,
          background: `${color}26`, border: `1px solid ${color}66`, color, cursor: 'pointer', whiteSpace: 'nowrap' }}>
        {pillText(value)}
        <span role="button" aria-label="Remove" onClick={e => { e.stopPropagation(); onRemove(); }} style={{ display: 'inline-flex', opacity: 0.7 }}><X size={11} /></span>
      </button>
      {open && (
        <div onMouseLeave={() => setOpen(false)}
          style={{ position: 'absolute', top: '115%', left: 0, zIndex: 30, background: '#0d1220', border: '1px solid rgba(255,255,255,0.12)', borderRadius: 8, padding: 6, minWidth: 170, boxShadow: '0 8px 24px rgba(0,0,0,0.5)' }}>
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

const menuHead: React.CSSProperties = { fontSize: 10, fontWeight: 700, color: 'rgba(255,255,255,0.4)', padding: '4px 6px', textTransform: 'uppercase', letterSpacing: '0.05em' };

function MenuItem({ label, active, onClick }: { label: string; active?: boolean; onClick: () => void }) {
  return (
    <button onClick={onClick} style={{ display: 'block', width: '100%', textAlign: 'left', padding: '5px 8px', fontSize: 12, borderRadius: 5, border: 'none', cursor: 'pointer',
      background: active ? 'rgba(56,189,248,0.15)' : 'transparent', color: active ? '#38bdf8' : '#fff' }}>{label}</button>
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
      style={{ display: 'flex', alignItems: 'center', gap: 6, minHeight: 32, padding: '4px 8px', borderRadius: 7, flexWrap: 'wrap',
        border: `1px dashed ${over ? '#38bdf8' : 'rgba(255,255,255,0.1)'}`, background: over ? 'rgba(56,189,248,0.06)' : 'rgba(255,255,255,0.02)' }}>
      <span style={{ fontSize: 11, fontWeight: 700, color: 'rgba(255,255,255,0.45)', width: single ? 46 : 62, flexShrink: 0 }}>{title}</span>
      {fields.length === 0 && <span style={{ fontSize: 11, color: 'rgba(255,255,255,0.25)' }}>drop a field</span>}
      {fields.map((f, i) => (
        <Pill key={`${f.field}-${i}`} value={f} temporal={isTemporal(f.field)} numeric={isNumeric(f.field)}
          color={f.agg ? '#34d399' : '#38bdf8'}
          onChange={nf => onChange(fields.map((x, j) => (j === i ? nf : x)))}
          onRemove={() => onChange(fields.filter((_, j) => j !== i))} />
      ))}
    </div>
  );
}
