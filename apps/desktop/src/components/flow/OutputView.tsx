import { useEffect, useState } from 'react';
import { Database, Download, Loader2 } from 'lucide-react';
import type { QueryResult, SheetResult } from '../../../../../packages/types/src/dataset';
import { useDatasetStore } from '../../stores/DatasetStore';
import { ChartView } from '../viz/ChartView';
import { btn, displayValue, errorBox, input, table, td, th } from '../data-sources/styles';
import { flowApi, outputFileUrl, type OutputSummary } from './flowApi';

const PAGE = 100;

interface ReportBlock { type: 'text' | 'heading' | 'table' | 'chart'; text?: string; columns?: string[]; rows?: unknown[][]; total_rows?: number; chart?: SheetResult }
interface ReportValue { title: string; blocks: ReportBlock[] }

export function OutputView({ cacheKey, port, summary }: { cacheKey: string; port: string; summary: OutputSummary }) {
  const [page, setPage] = useState(0);
  const [data, setData] = useState<QueryResult | null>(null);
  const [value, setValue] = useState<unknown>(summary.kind === 'table' ? null : summary.value);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveName, setSaveName] = useState('');
  const [status, setStatus] = useState<string | null>(null);
  const upsert = useDatasetStore(s => s.upsert);

  useEffect(() => {
    let alive = true;
    setError(null);
    if (summary.kind === 'table') {
      setData(null);
      flowApi.output(cacheKey, port, PAGE, page * PAGE)
        .then(r => { if (alive && r.kind === 'table') setData(r.table); })
        .catch(e => alive && setError((e as Error).message));
    } else if (value == null) {
      flowApi.output(cacheKey, port).then(r => { if (alive && r.kind !== 'table') setValue(r.value); }).catch(e => alive && setError((e as Error).message));
    }
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cacheKey, port, page, summary.kind]);

  if (error) return <div style={errorBox}>{error}</div>;

  if (summary.kind === 'table') {
    const total = summary.rows ?? 0;
    const pages = Math.max(1, Math.ceil(total / PAGE));
    return (
      <div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6, fontSize: 12, color: 'var(--text-3)', flexWrap: 'wrap' }}>
          {total.toLocaleString()} rows × {summary.columns.length} columns
          <span style={{ marginLeft: 'auto', display: 'flex', gap: 4, alignItems: 'center' }}>
            {page + 1}/{pages}
            <button style={btn('ghost', page === 0)} disabled={page === 0} onClick={() => setPage(p => p - 1)}>‹</button>
            <button style={btn('ghost', page >= pages - 1)} disabled={page >= pages - 1} onClick={() => setPage(p => p + 1)}>›</button>
          </span>
        </div>
        <div style={{ maxHeight: 320, overflow: 'auto', border: '1px solid var(--line)', borderRadius: 'var(--radius-control)' }}>
          {!data ? <div style={{ padding: 10, fontSize: 12, color: 'var(--text-3)' }}><Loader2 size={12} className="spin" /> Loading…</div> : (
            <table style={table}>
              <thead><tr>{data.columns.map(c => <th key={c.name} style={th} title={c.type}>{c.name}</th>)}</tr></thead>
              <tbody>{data.rows.map((r, i) => <tr key={i}>{data.columns.map(c => <td key={c.name} style={{ ...td, textAlign: c.role === 'measure' ? 'right' : 'left' }}>{displayValue(r[c.name])}</td>)}</tr>)}</tbody>
            </table>
          )}
        </div>
        <div style={{ display: 'flex', gap: 6, marginTop: 8, alignItems: 'center' }}>
          {saving ? (
            <>
              <input name="outputview-dataset-name" style={{ ...input, flex: 1 }} value={saveName} onChange={e => setSaveName(e.target.value)} placeholder="Dataset name" autoFocus />
              <button style={btn('primary', !saveName.trim())} disabled={!saveName.trim()} onClick={async () => {
                try { const d = await flowApi.saveOutput(cacheKey, port, saveName.trim()); upsert(d); setStatus(`Saved as “${d.name}”`); setSaving(false); }
                catch (e) { setError((e as Error).message); }
              }}>Save</button>
              <button style={btn()} onClick={() => setSaving(false)}>Cancel</button>
            </>
          ) : <button style={btn()} onClick={() => setSaving(true)}><Database size={12} /> Save as dataset</button>}
          {status && <span style={{ fontSize: 12, color: 'var(--success)' }}>{status}</span>}
        </div>
      </div>
    );
  }
  if (value == null) return <div style={{ fontSize: 12, color: 'var(--text-3)' }}><Loader2 size={12} className="spin" /> Loading…</div>;
  if (summary.kind === 'chart') {
    const sheet = value as SheetResult & { title?: string };
    return <div style={{ height: 280 }}><ChartView sheet={sheet} /></div>;
  }
  if (summary.kind === 'report') return <ReportView report={value as ReportValue} />;
  if (summary.kind === 'files') return <FilesView cacheKey={cacheKey} port={port} value={value as FilesValue} />;
  if (summary.kind === 'model') {
    const m = value as { task: string; algorithm: string; target: string; features: string[]; metrics: Record<string, number> };
    return (
      <div style={{ fontSize: 12, lineHeight: 1.6 }}>
        <div><b>{m.algorithm}</b> {m.task} predicting <b>{m.target}</b> from {m.features.length} features</div>
        {Object.entries(m.metrics ?? {}).map(([k, v]) => <div key={k}>{k}: {displayValue(v)}</div>)}
      </div>
    );
  }
  return <pre style={{ whiteSpace: 'pre-wrap', fontSize: 12, margin: 0, maxHeight: 320, overflow: 'auto' }}>{typeof value === 'string' ? value : JSON.stringify(value, null, 1)}</pre>;
}

interface FilesValue { data_type: string | null; files: string[]; count: number; bytes: number }
const VIEWABLE = /\.(png|jpe?g|gif|webp|bmp|tiff?)$/i;

/** A folder output: image thumbnails (label maps stretched so they are visible) and download links for the rest. */
function FilesView({ cacheKey, port, value }: { cacheKey: string; port: string; value: FilesValue }) {
  const images = value.files.filter(f => VIEWABLE.test(f));
  const others = value.files.filter(f => !VIEWABLE.test(f));
  const [shown, setShown] = useState(24);
  return (
    <div>
      <div style={{ fontSize: 12, color: 'var(--text-3)', marginBottom: 6 }}>
        {value.count.toLocaleString()} {value.data_type ?? 'file'}{value.count === 1 ? '' : 's'} · {(value.bytes / 1e6).toFixed(value.bytes > 1e7 ? 0 : 2)} MB
        {value.count > value.files.length && ` (first ${value.files.length} listed)`}
      </div>
      {images.length > 0 && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(110px, 1fr))', gap: 6, maxHeight: 360, overflow: 'auto' }}>
          {images.slice(0, shown).map(f => (
            <a key={f} href={outputFileUrl(cacheKey, port, f, true)} target="_blank" rel="noreferrer" title={f}
              style={{ display: 'block', background: 'var(--bg)', borderRadius: 'var(--radius-control)', overflow: 'hidden', border: '1px solid var(--line)' }}>
              <img src={outputFileUrl(cacheKey, port, f, true)} alt={f} loading="lazy" style={{ width: '100%', height: 96, objectFit: 'contain', display: 'block' }} />
              <div style={{ fontSize: 11, padding: '2px 5px', color: 'var(--text-3)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{f}</div>
            </a>
          ))}
        </div>
      )}
      {images.length > shown && <button style={{ ...btn(), marginTop: 6 }} onClick={() => setShown(n => n + 48)}>Show more</button>}
      {others.length > 0 && (
        <div style={{ marginTop: 8, display: 'grid', gap: 2, maxHeight: 200, overflow: 'auto', fontSize: 12 }}>
          {others.slice(0, 200).map(f => (
            <a key={f} href={outputFileUrl(cacheKey, port, f)} style={{ color: 'var(--accent)', textDecoration: 'none' }} download>
              <Download size={10} /> {f}
            </a>
          ))}
        </div>
      )}
    </div>
  );
}

export function ReportView({ report }: { report: ReportValue }) {
  const download = () => {
    const esc = (s: unknown) => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!));
    const tableHtml = (cols: string[], rows: unknown[][]) =>
      `<table><thead><tr>${cols.map(c => `<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map(v => `<td>${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
    const body = report.blocks.map(b => {
      if (b.type === 'heading') return `<h2>${esc(b.text)}</h2>`;
      if (b.type === 'text') return (b.text ?? '').split('\n').map(l => `<p>${esc(l)}</p>`).join('');
      if (b.type === 'table') return tableHtml(b.columns ?? [], b.rows ?? []) + (b.total_rows && b.total_rows > (b.rows?.length ?? 0) ? `<p class="note">First ${b.rows?.length} of ${b.total_rows} rows.</p>` : '');
      if (b.type === 'chart' && b.chart) {
        const cols = b.chart.result.columns.map(c => c.name);
        return `<p class="note">Chart (${esc(b.chart.mark)}) — data:</p>` + tableHtml(cols, b.chart.result.rows.map(r => cols.map(c => r[c])));
      }
      return '';
    }).join('\n');
    const html = `<!doctype html><html><head><meta charset="utf-8"><title>${esc(report.title)}</title><style>body{font-family:system-ui,sans-serif;max-width:900px;margin:40px auto;padding:0 16px;color:#111}table{border-collapse:collapse;margin:8px 0 16px;font-size:13px}td,th{border:1px solid #ccc;padding:4px 8px;text-align:left}.note{color:#666;font-size:12px}</style></head><body><h1>${esc(report.title)}</h1>${body}</body></html>`;
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
    a.download = `${report.title || 'report'}.html`;
    a.click();
    URL.revokeObjectURL(a.href);
  };
  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', marginBottom: 8 }}>
        <div style={{ fontSize: 15, fontWeight: 600, flex: 1 }}>{report.title}</div>
        <button style={btn()} onClick={download}><Download size={12} /> HTML</button>
      </div>
      {report.blocks.map((b, i) => {
        if (b.type === 'heading') return <div key={i} style={{ fontSize: 13.5, fontWeight: 600, margin: '12px 0 4px' }}>{b.text}</div>;
        if (b.type === 'text') return <div key={i} style={{ fontSize: 12.5, whiteSpace: 'pre-wrap', lineHeight: 1.5 }}>{b.text}</div>;
        if (b.type === 'chart' && b.chart) return <div key={i} style={{ height: 240 }}><ChartView sheet={b.chart} compact /></div>;
        if (b.type === 'table') return (
          <div key={i} style={{ maxHeight: 220, overflow: 'auto', margin: '6px 0' }}>
            <table style={table}><thead><tr>{(b.columns ?? []).map(c => <th key={c} style={th}>{c}</th>)}</tr></thead>
              <tbody>{(b.rows ?? []).map((r, k) => <tr key={k}>{r.map((v, j) => <td key={j} style={td}>{displayValue(v)}</td>)}</tr>)}</tbody></table>
          </div>
        );
        return null;
      })}
    </div>
  );
}
