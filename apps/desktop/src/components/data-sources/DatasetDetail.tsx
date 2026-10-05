import { useCallback, useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight, Download, Globe2, Grid3x3, Loader2, Pencil, RefreshCw, Trash2 } from 'lucide-react';
import type { ColumnProfile, DatasetInfo, QueryResult } from '../../../../../packages/types/src/dataset';
import { datasets as api, formatBytes, formatCount } from '../../lib/api';
import { Segmented } from '../ui/Segmented';
import { KIND_COLORS, MUTED, btn, displayValue, errorBox, input, pill, table, td, th } from './styles';

const PAGE = 100;

interface Props {
  dataset: DatasetInfo;
  onChanged: (d: DatasetInfo) => void;
  onDeleted: (id: string) => void;
  onOpenInGrid?: (ref: string, label: string) => void;
  onOpenOnGlobe?: (ref: string, label: string) => void;
}

export function DatasetDetail({ dataset, onChanged, onDeleted, onOpenInGrid, onOpenOnGlobe }: Props) {
  const [full, setFull] = useState<DatasetInfo | null>(null);
  const [tab, setTab] = useState<'preview' | 'profile'>('preview');
  const [page, setPage] = useState(0);
  const [preview, setPreview] = useState<{ key: string; data: QueryResult } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState({ name: '', description: '', tags: '' });
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [dbUrl, setDbUrl] = useState('');

  const load = useCallback(async () => {
    try { const info = await api.get(dataset.id); setFull(info); setError(null); }
    catch (e) { setError((e as Error).message); }
  }, [dataset.id]);

  // the dataset changed (edited, refreshed): start again from its first page
  const [seen, setSeen] = useState(dataset.updated_at);
  if (seen !== dataset.updated_at) {
    setSeen(dataset.updated_at); setFull(null); setPage(0); setEditing(false); setConfirmDelete(false);
  }
  useEffect(() => { load(); }, [load, dataset.updated_at]);

  const previewKey = `${dataset.id}:${dataset.updated_at}:${page}`;
  const rows = preview?.key === previewKey ? preview.data : null;     // null while this page loads
  useEffect(() => {
    let alive = true;
    api.preview(dataset.id, PAGE, page * PAGE).then(r => { if (alive) setPreview({ key: previewKey, data: r }); })
      .catch(e => alive && setError((e as Error).message));
    return () => { alive = false; };
  }, [dataset.id, page, previewKey]);

  const d = full ?? dataset;
  const color = KIND_COLORS[d.kind] ?? 'var(--text-3)';
  const refreshable = ['file', 'url', 'database', 'sample'].includes(d.kind) && (d.kind !== 'file' || !!d.source.path);
  const needsDbUrl = d.kind === 'database' && (d.source.database ?? '').includes('***');
  const sourceText = d.source.path ?? d.source.url ?? (d.source.database ? `${d.source.database}${d.source.table ? ` › ${d.source.table}` : ''}` : null);

  const act = async (name: string, fn: () => Promise<void>) => {
    setBusy(name); setError(null);
    try { await fn(); } catch (e) { setError((e as Error).message); } finally { setBusy(null); }
  };

  const save = () => act('save', async () => {
    const updated = await api.update(d.id, {
      name: draft.name.trim(), description: draft.description,
      tags: draft.tags.split(',').map(t => t.trim()).filter(Boolean),
    });
    setFull(updated); onChanged(updated); setEditing(false);
  });

  const refresh = () => act('refresh', async () => {
    const updated = await api.refresh(d.id, needsDbUrl ? dbUrl.trim() || undefined : undefined);
    setFull(updated); onChanged(updated);
  });

  const remove = () => act('delete', async () => { await api.remove(d.id); onDeleted(d.id); });

  const pages = Math.max(1, Math.ceil(d.row_count / PAGE));

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
      <div style={{ padding: '14px 20px', borderBottom: '1px solid var(--line-strong)', background: 'var(--surface)' }}>
        {editing ? (
          <div style={{ display: 'grid', gap: 8 }}>
            <input name="datasetdetail-name" style={input} value={draft.name} onChange={e => setDraft({ ...draft, name: e.target.value })} placeholder="Name" />
            <textarea name="datasetdetail-description" style={{ ...input, height: 'auto', padding: '6px 8px', resize: 'vertical', minHeight: 50 }} value={draft.description} onChange={e => setDraft({ ...draft, description: e.target.value })} placeholder="Description" />
            <input name="datasetdetail-tags-comma-separated" style={input} value={draft.tags} onChange={e => setDraft({ ...draft, tags: e.target.value })} placeholder="tags, comma, separated" />
            <div style={{ display: 'flex', gap: 6 }}>
              <button style={btn('primary', !draft.name.trim())} disabled={!draft.name.trim() || !!busy} onClick={save}>Save</button>
              <button style={btn()} onClick={() => setEditing(false)}>Cancel</button>
            </div>
          </div>
        ) : (
          <>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <h2 className="serif" style={{ fontSize: 18, fontWeight: 600, lineHeight: 1.25, color: 'var(--text)', minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{d.name}</h2>
              <button style={{ ...btn(), width: 28, padding: 0, marginLeft: 'auto' }} aria-label="Edit name, description and tags" title="Edit details"
                onClick={() => { setDraft({ name: d.name, description: d.description, tags: d.tags.join(', ') }); setEditing(true); }}>
                <Pencil size={13} />
              </button>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', marginTop: 4, fontSize: 12, color: 'var(--text-2)' }}>
              <span style={{ width: 8, height: 8, borderRadius: 2, background: color }} />
              <span>{d.kind}</span><span style={{ color: MUTED }}>·</span><span>{d.format}</span>
              {d.geo && <><span style={{ color: MUTED }}>·</span><span>geo</span></>}
              {d.tags.filter(t => t !== d.kind).map(t => <span key={t} style={pill('var(--text-2)', false)}>{t}</span>)}
            </div>
            {d.description && <div style={{ fontSize: 13, color: 'var(--text-2)', marginTop: 6, maxWidth: '72ch' }}>{d.description}</div>}
            <div className="num" style={{ fontSize: 12, color: MUTED, marginTop: 4 }}>
              {formatCount(d.row_count)} rows · {d.columns.length} columns · {formatBytes(d.size_bytes)} · updated {new Date(d.updated_at).toLocaleString()}
              {sourceText && <div style={{ marginTop: 2, wordBreak: 'break-all' }}>source: {sourceText}</div>}
            </div>
          </>
        )}
        <div style={{ display: 'flex', gap: 6, marginTop: 12, flexWrap: 'wrap', alignItems: 'center' }}>
          <button style={btn()} onClick={() => onOpenInGrid?.(d.id, d.name)}><Grid3x3 size={13} /> Open in Grid</button>
          <button style={btn('ghost', !d.geo)} disabled={!d.geo} title={d.geo ? '' : 'No latitude/longitude columns found'}
            onClick={() => d.geo && onOpenOnGlobe?.(d.id, d.name)}><Globe2 size={13} /> View on Globe</button>
          {refreshable && (
            <button style={btn('ghost', !!busy)} disabled={!!busy || (needsDbUrl && !dbUrl.trim())} onClick={refresh}>
              {busy === 'refresh' ? <Loader2 size={13} className="spin" /> : <RefreshCw size={13} />} Refresh
            </button>
          )}
          <ExportMenu id={d.id} />
          {!confirmDelete ? (
            <button style={{ ...btn('danger'), marginLeft: 'auto' }} onClick={() => setConfirmDelete(true)}><Trash2 size={13} /> Delete</button>
          ) : (
            <span style={{ marginLeft: 'auto', display: 'flex', gap: 6, alignItems: 'center', fontSize: 12, color: 'var(--danger)' }}>
              Delete “{d.name}” and its stored copy?
              <button style={btn('danger', !!busy)} disabled={!!busy} onClick={remove}>Delete</button>
              <button style={btn()} onClick={() => setConfirmDelete(false)}>Keep</button>
            </span>
          )}
        </div>
        {needsDbUrl && refreshable && (
          <input name="datasetdetail-re-enter-the-connection" style={{ ...input, marginTop: 8 }} value={dbUrl} onChange={e => setDbUrl(e.target.value)}
            placeholder="Re-enter the connection URL (with password) to refresh" />
        )}
        {error && <div style={{ ...errorBox, marginTop: 10 }}>{error}</div>}
      </div>

      <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '10px 20px 0' }}>
        <Segmented label="Dataset view" value={tab} onChange={setTab} options={[['preview', 'Rows'], ['profile', 'Columns & profile']]} />
        {tab === 'preview' && (
          <span className="num" style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 4, fontSize: 12, color: MUTED }}>
            {formatCount(Math.min(page * PAGE + 1, d.row_count))}–{formatCount(Math.min((page + 1) * PAGE, d.row_count))} of {formatCount(d.row_count)}
            <button style={{ ...btn('ghost', page === 0), width: 28, padding: 0, marginLeft: 6 }} disabled={page === 0} onClick={() => setPage(p => p - 1)} aria-label="Previous page"><ChevronLeft size={14} /></button>
            <button style={{ ...btn('ghost', page >= pages - 1), width: 28, padding: 0 }} disabled={page >= pages - 1} onClick={() => setPage(p => p + 1)} aria-label="Next page"><ChevronRight size={14} /></button>
          </span>
        )}
      </div>

      <div style={{ flex: 1, minHeight: 0, overflow: 'auto', padding: '8px 20px 20px' }}>
        {tab === 'preview' ? (
          !rows ? <div style={{ color: MUTED, fontSize: 12, padding: 12 }}><Loader2 size={13} className="spin" /> Loading…</div> : (
            <table style={table}>
              <thead><tr>{rows.columns.map(c => <th key={c.name} style={{ ...th, textAlign: c.role === 'measure' ? 'right' : 'left' }} title={c.type}>{c.name}<span style={{ color: MUTED, fontWeight: 400 }}> {shortType(c.type)}</span></th>)}</tr></thead>
              <tbody>
                {rows.rows.map((r, i) => (
                  <tr key={i}>{rows.columns.map(c => <td key={c.name} style={{ ...td, textAlign: c.role === 'measure' ? 'right' : 'left', color: r[c.name] == null ? MUTED : td.color }}>{displayValue(r[c.name])}</td>)}</tr>
                ))}
              </tbody>
            </table>
          )
        ) : (
          <ProfileTable profile={full?.profile ?? null} rowCount={d.row_count} />
        )}
      </div>
    </div>
  );
}

function shortType(t: string): string {
  const u = t.toUpperCase();
  if (u.includes('INT')) return 'int';
  if (u.startsWith('DOUBLE') || u.startsWith('FLOAT') || u.startsWith('DECIMAL') || u.startsWith('REAL')) return 'num';
  if (u.startsWith('TIMESTAMP')) return 'time';
  if (u === 'DATE') return 'date';
  if (u === 'BOOLEAN') return 'bool';
  if (u === 'VARCHAR') return 'text';
  return u.toLowerCase();
}

function ProfileTable({ profile, rowCount }: { profile: ColumnProfile[] | null; rowCount: number }) {
  if (!profile) return <div style={{ color: MUTED, fontSize: 12, padding: 12 }}>Loading profile…</div>;
  return (
    <table style={table}>
      <thead><tr>{['Column', 'Type', 'Missing', 'Distinct', 'Min', 'Max', 'Mean', 'Median', 'Most frequent'].map(h => <th key={h} style={th}>{h}</th>)}</tr></thead>
      <tbody>
        {profile.map(p => {
          const missingPct = rowCount ? (p.nulls / rowCount) * 100 : 0;
          return (
            <tr key={p.name}>
              <td style={{ ...td, fontWeight: 600 }}>{p.name}</td>
              <td style={{ ...td, color: MUTED }}>{p.type}</td>
              <td style={{ ...td, color: missingPct > 20 ? 'var(--warning)' : td.color }}>{p.nulls ? `${formatCount(p.nulls)} (${missingPct.toFixed(missingPct < 1 ? 1 : 0)}%)` : '—'}</td>
              <td style={td}>{p.distinct != null ? `~${formatCount(p.distinct)}` : '—'}</td>
              <td style={td}>{displayValue(p.min)}</td>
              <td style={td}>{displayValue(p.max)}</td>
              <td style={td}>{p.mean != null ? displayValue(p.mean) : '—'}</td>
              <td style={td}>{p.q50 != null ? displayValue(p.q50) : '—'}</td>
              <td style={{ ...td, maxWidth: 340 }} title={p.top.map(([v, n]) => `${displayValue(v)} (${n})`).join('\n')}>
                {p.top.length ? p.top.slice(0, 3).map(([v, n]) => `${displayValue(v)} (${formatCount(n)})`).join(', ') : '—'}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function ExportMenu({ id }: { id: string }) {
  const [open, setOpen] = useState(false);
  return (
    <span style={{ position: 'relative' }}>
      <button style={btn()} onClick={() => setOpen(o => !o)}><Download size={13} /> Export</button>
      {open && (
        <div role="menu" style={{ position: 'absolute', top: '110%', left: 0, zIndex: 20, background: 'var(--surface)', border: '1px solid var(--line-strong)', borderRadius: 'var(--radius-panel)', boxShadow: 'var(--shadow-float)', padding: 4, minWidth: 140 }}
          onMouseLeave={() => setOpen(false)}>
          {(['csv', 'xlsx', 'parquet', 'json'] as const).map(f => (
            <a key={f} role="menuitem" href={api.exportUrl(id, f)} download onClick={() => setOpen(false)}
              style={{ display: 'block', padding: '6px 10px', fontSize: 12, color: 'var(--text)', textDecoration: 'none', borderRadius: 'var(--radius-control)' }}>
              {f === 'xlsx' ? 'Excel (.xlsx)' : f.toUpperCase()}
            </a>
          ))}
        </div>
      )}
    </span>
  );
}
