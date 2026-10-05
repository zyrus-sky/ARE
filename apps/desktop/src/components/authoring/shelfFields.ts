/** Shelf fields for Authoring: drag data, aggregation and date-part options, and pill labels. */
import type React from 'react';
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
