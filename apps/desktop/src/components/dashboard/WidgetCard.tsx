import { useCallback, useEffect, useState } from 'react';
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Download, ExternalLink, Loader2, Maximize2, Minimize2, RefreshCw, X } from 'lucide-react';
import type { DashboardWidget, QueryFilter, SheetResult, SheetSpec } from '../../../../../packages/types/src/dataset';
import { sheets as sheetsApi } from '../../lib/api';
import { ChartView } from '../viz/ChartView';

interface Props {
  widget: DashboardWidget;
  sheet?: SheetSpec;
  filters: QueryFilter[];
  refreshKey: number;
  editing: boolean;
  onChange: (w: DashboardWidget) => void;
  onRemove: () => void;
  onMove: (dir: 'up' | 'down') => void;
  onOpenSheet?: (sheetId: string) => void;
}

const iconBtn: React.CSSProperties = { display: 'inline-flex', padding: 4, borderRadius: 5, border: 'none', background: 'transparent', color: 'rgba(255,255,255,0.55)', cursor: 'pointer' };

export function WidgetCard({ widget, sheet, filters, refreshKey, editing, onChange, onRemove, onMove, onOpenSheet }: Props) {
  const [result, setResult] = useState<SheetResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const filterKey = JSON.stringify(filters);

  const load = useCallback(() => {
    if (widget.kind !== 'sheet' || !widget.sheet_id) return;
    setLoading(true);
    sheetsApi.runSaved(widget.sheet_id, filters)
      .then(r => { setResult(r); setError(null); })
      .catch(e => setError((e as Error).message))
      .finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [widget.sheet_id, widget.kind, filterKey]);

  useEffect(() => { load(); }, [load, refreshKey]);

  const exportCsv = () => {
    if (!result) return;
    const cols = result.result.columns.map(c => c.name);
    const esc = (v: unknown) => { const s = v == null ? '' : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
    const csv = [cols.map(esc).join(','), ...result.result.rows.map(r => cols.map(c => esc(r[c])).join(','))].join('\n');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }));
    a.download = `${widget.title || sheet?.name || 'widget'}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  const title = widget.title || sheet?.name || (widget.kind === 'text' ? 'Note' : 'Sheet');
  return (
    <div className="dash-widget" style={{ gridColumn: `${widget.x + 1} / span ${widget.w}`, gridRow: `${widget.y + 1} / span ${widget.h}`, display: 'flex', flexDirection: 'column', minWidth: 0, minHeight: 0,
      background: 'rgba(255,255,255,0.025)', border: `1px solid ${editing ? 'rgba(56,189,248,0.35)' : 'rgba(255,255,255,0.07)'}`, borderRadius: 10, overflow: 'hidden' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 4, padding: '6px 8px 4px 12px' }}>
        {editing ? (
          <input value={widget.title ?? ''} placeholder={title} onChange={e => onChange({ ...widget, title: e.target.value })}
            style={{ flex: 1, minWidth: 0, background: 'rgba(255,255,255,0.05)', border: '1px solid rgba(255,255,255,0.1)', borderRadius: 5, color: '#fff', fontSize: 12, padding: '3px 6px' }} />
        ) : (
          <div style={{ flex: 1, minWidth: 0, fontSize: 12.5, fontWeight: 700, color: '#fff', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{title}</div>
        )}
        {loading && <Loader2 size={12} className="spin" color="rgba(255,255,255,0.5)" />}
        {editing ? (
          <span className="no-print" style={{ display: 'flex' }}>
            <button style={iconBtn} title="Move left" disabled={widget.x === 0} onClick={() => onChange({ ...widget, x: Math.max(0, widget.x - 1) })}><ArrowLeft size={12} /></button>
            <button style={iconBtn} title="Move right" disabled={widget.x + widget.w >= 12} onClick={() => onChange({ ...widget, x: Math.min(12 - widget.w, widget.x + 1) })}><ArrowRight size={12} /></button>
            <button style={iconBtn} title="Move up" onClick={() => onMove('up')}><ArrowUp size={12} /></button>
            <button style={iconBtn} title="Move down" onClick={() => onMove('down')}><ArrowDown size={12} /></button>
            <button style={iconBtn} title="Narrower" disabled={widget.w <= 2} onClick={() => onChange({ ...widget, w: widget.w - 1 })}><Minimize2 size={12} /></button>
            <button style={iconBtn} title="Wider" disabled={widget.x + widget.w >= 12} onClick={() => onChange({ ...widget, w: widget.w + 1 })}><Maximize2 size={12} /></button>
            <button style={iconBtn} title="Shorter" disabled={widget.h <= 2} onClick={() => onChange({ ...widget, h: widget.h - 1 })}>−</button>
            <button style={iconBtn} title="Taller" disabled={widget.h >= 12} onClick={() => onChange({ ...widget, h: widget.h + 1 })}>+</button>
            <button style={{ ...iconBtn, color: '#f87171' }} title="Remove from dashboard" onClick={onRemove}><X size={13} /></button>
          </span>
        ) : (
          <span className="no-print" style={{ display: 'flex' }}>
            {widget.kind === 'sheet' && <button style={iconBtn} title="Refresh" onClick={load}><RefreshCw size={12} /></button>}
            {widget.kind === 'sheet' && <button style={iconBtn} title="Download data (CSV)" disabled={!result} onClick={exportCsv}><Download size={12} /></button>}
            {widget.kind === 'sheet' && widget.sheet_id && onOpenSheet && <button style={iconBtn} title="Edit in Authoring" onClick={() => onOpenSheet(widget.sheet_id!)}><ExternalLink size={12} /></button>}
          </span>
        )}
      </div>
      <div style={{ flex: 1, minHeight: 0, padding: '0 8px 8px' }}>
        {widget.kind === 'text' ? (
          editing ? (
            <textarea value={widget.text ?? ''} onChange={e => onChange({ ...widget, text: e.target.value })} placeholder="# Heading, - bullet, **bold**"
              style={{ width: '100%', height: '100%', boxSizing: 'border-box', resize: 'none', background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)', borderRadius: 6, color: '#fff', fontSize: 12, padding: 8 }} />
          ) : <TextBlock text={widget.text ?? ''} />
        ) : error ? (
          <div style={{ fontSize: 12, color: '#fca5a5', padding: 8 }}>{error}</div>
        ) : result ? (
          <ChartView sheet={result} palette={sheet?.palette} compact />
        ) : null}
      </div>
    </div>
  );
}

/** Small, safe markdown subset: # headings, - bullets, **bold**; everything else is plain text. */
function TextBlock({ text }: { text: string }) {
  const inline = (s: string) => s.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith('**') && part.endsWith('**') ? <b key={i}>{part.slice(2, -2)}</b> : <span key={i}>{part}</span>);
  return (
    <div style={{ height: '100%', overflow: 'auto', fontSize: 12.5, color: 'rgba(255,255,255,0.85)', lineHeight: 1.55, padding: '2px 4px' }}>
      {text.split('\n').map((line, i) => {
        if (line.startsWith('### ')) return <div key={i} style={{ fontWeight: 700, fontSize: 13, marginTop: 4 }}>{inline(line.slice(4))}</div>;
        if (line.startsWith('## ')) return <div key={i} style={{ fontWeight: 800, fontSize: 14, marginTop: 4 }}>{inline(line.slice(3))}</div>;
        if (line.startsWith('# ')) return <div key={i} style={{ fontWeight: 800, fontSize: 16, marginTop: 4 }}>{inline(line.slice(2))}</div>;
        if (/^[-*] /.test(line)) return <div key={i} style={{ paddingLeft: 12 }}>• {inline(line.slice(2))}</div>;
        return line.trim() ? <div key={i}>{inline(line)}</div> : <div key={i} style={{ height: 6 }} />;
      })}
    </div>
  );
}
