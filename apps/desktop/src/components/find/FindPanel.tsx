/**
 * Find data and papers online (implementation_plan.md §19). The user describes what they need; agy searches the web
 * and ARE checks every result itself (the quote and file link on the page, the file's type and size from its server)
 * before it is listed. Nothing is downloaded until the user asks: add a dataset to ARE, download it, open its page,
 * or drag it onto the Canvas; open a paper in the Library or drag it onto the Canvas.
 */
import { useEffect, useState } from 'react';
import { BookOpen, Check, Download, ExternalLink, GripVertical, Loader2, Plus, Search, ShieldCheck } from 'lucide-react';
import type { DatasetInfo } from '../../../../../packages/types/src/dataset';
import { btn, errorBox, input } from '../data-sources/styles';
import { Segmented } from '../ui/Segmented';
import { Stepper } from '../ui/Stepper';
import { FIND_MIME, findApi, formatBytes, type FindJob, type FindKind, type FindResult } from './findApi';

const EXAMPLES: Record<FindKind, string> = {
  datasets: 'e.g. daily air quality (PM2.5) for Indian cities, 2020–2024',
  papers: 'e.g. recent methods for estimating heterogeneous treatment effects',
};

export function FindPanel({ kind: initialKind, allowKindSwitch = false, compact = false, draggable = false, onImported, onOpenPaper }: {
  kind: FindKind; allowKindSwitch?: boolean; compact?: boolean; draggable?: boolean;
  onImported?: (datasets: DatasetInfo[]) => void;
  onOpenPaper?: (url: string, title: string) => void;
}) {
  const [kind, setKind] = useState<FindKind>(initialKind);
  const [query, setQuery] = useState('');
  const [job, setJob] = useState<FindJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  const [recent, setRecent] = useState<FindJob[]>([]);
  useEffect(() => { findApi.recent().then(setRecent).catch(() => undefined); }, []);
  const earlier = recent.filter(j => j.kind === kind && j.status === 'done').slice(0, 5);

  const running = job?.status === 'running';
  const jobId = job?.id;
  useEffect(() => {
    if (!jobId || !running) return;
    const t = setInterval(() => findApi.get(jobId).then(setJob).catch(e => setError((e as Error).message)), 1500);
    return () => clearInterval(t);
  }, [jobId, running]);

  const search = async () => {
    if (!query.trim() || running) return;
    setError(null);
    try { setJob(await findApi.start(query, kind)); } catch (e) { setError((e as Error).message); }
  };

  const add = async (i: number) => {
    if (!job) return;
    setBusy(i); setError(null);
    try {
      const added = await findApi.importResult(job.id, i);
      setJob(await findApi.get(job.id));
      onImported?.(added);
    } catch (e) { setError((e as Error).message); } finally { setBusy(null); }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10, minHeight: 0, height: '100%' }}>
      {allowKindSwitch && (
        <Segmented label="Find" value={kind} onChange={k => { setKind(k); setJob(null); }} options={[['datasets', 'Datasets'], ['papers', 'Papers']]} />
      )}
      <div style={{ display: 'flex', gap: 6, flexDirection: compact ? 'column' : 'row' }}>
        <div style={{ position: 'relative', flex: 1 }}>
          <Search size={13} style={{ position: 'absolute', left: 9, top: 9, color: 'var(--text-3)' }} />
          <input name="find-query" value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') search(); }}
            placeholder={EXAMPLES[kind]} aria-label={`Describe the ${kind} you need`} style={{ ...input, paddingLeft: 28 }} />
        </div>
        <button style={btn('primary', running || !query.trim())} disabled={running || !query.trim()} onClick={search}>
          {running ? <Loader2 size={13} className="spin" /> : <Search size={13} />} {running ? 'Searching…' : 'Find'}
        </button>
      </div>
      {!job && (
        <div style={{ fontSize: 12.5, color: 'var(--text-3)', lineHeight: 1.5 }}>
          agy searches {kind === 'datasets' ? 'open-data sites, repositories and statistics offices' : 'arXiv, journals and paper indexes'}. ARE then
          opens each result's page itself to confirm it{kind === 'datasets' ? ', and asks the file’s server for its type and size' : ''}. Nothing is
          downloaded until you choose.
        </div>
      )}
      {!job && earlier.length > 0 && (
        <div>
          <div className="label-caps" style={{ marginBottom: 4 }}>Earlier searches</div>
          <div className="list-rows">
            {earlier.map(j => (
              <button key={j.id} className="row-hover" onClick={() => { setJob(j); setQuery(j.query); }}
                style={{ display: 'flex', gap: 8, alignItems: 'baseline', width: '100%', textAlign: 'left', padding: '7px 10px', border: 'none', background: 'transparent', color: 'inherit', cursor: 'pointer', font: 'inherit', fontSize: 12.5 }}>
                <span style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{j.query}</span>
                <span className="num" style={{ color: 'var(--text-3)', whiteSpace: 'nowrap' }}>{j.results.length} found</span>
              </button>
            ))}
          </div>
        </div>
      )}
      {job && running && <div style={{ padding: '8px 10px', border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)' }}><Stepper steps={job.stages} /></div>}
      {job?.status === 'failed' && <div style={errorBox}>{job.error}</div>}
      {error && <div style={errorBox}>{error}</div>}
      {job?.status === 'done' && (
        <div style={{ flex: 1, minHeight: 0, overflowY: 'auto' }}>
          <div className="num" style={{ fontSize: 12, color: 'var(--text-3)', marginBottom: 6 }}>
            {job.results.length} found · {job.results.filter(r => r.verified).length} confirmed on their page · {job.backend}
          </div>
          {!job.results.length && <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}>Nothing found. Try describing it differently.</div>}
          <div className="list-rows">
            {job.results.map((r, i) => (
              <ResultRow key={`${r.page_url}${i}`} r={r} compact={compact} busy={busy === i} onAdd={onImported ? () => add(i) : undefined}
                onOpenPaper={onOpenPaper} drag={draggable ? { job: job.id, index: i } : undefined} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function ResultRow({ r, compact, busy, onAdd, onOpenPaper, drag }: {
  r: FindResult; compact: boolean; busy: boolean; onAdd?: () => void; onOpenPaper?: (url: string, title: string) => void;
  drag?: { job: string; index: number };
}) {
  const canDrag = !!drag && (r.kind === 'paper' || r.importable);
  const meta = r.kind === 'dataset'
    ? [r.site, r.format?.toUpperCase(), r.file_url ? formatBytes(r.size) : null, r.license].filter(Boolean).join(' · ')
    : [r.authors.slice(0, 3).join(', ') + (r.authors.length > 3 ? ' et al.' : ''), r.year, r.site].filter(Boolean).join(' · ');
  return (
    <div draggable={canDrag} title={canDrag ? 'Drag onto the canvas' : undefined}
      onDragStart={e => {
        if (!drag) return;
        if (r.kind === 'paper') { e.dataTransfer.setData('text/uri-list', r.page_url); e.dataTransfer.setData('text/plain', r.page_url); }
        else e.dataTransfer.setData(FIND_MIME, JSON.stringify({ job: drag.job, index: drag.index, title: r.title }));
      }}
      style={{ display: 'grid', gridTemplateColumns: canDrag ? '14px minmax(0, 1fr)' : 'minmax(0, 1fr)', gap: 6, padding: '9px 12px', cursor: canDrag ? 'grab' : 'default' }}>
      {canDrag && <GripVertical size={13} color="var(--text-3)" style={{ marginTop: 2 }} />}
      <div style={{ display: 'grid', gap: 3, minWidth: 0 }}>
        <div style={{ fontSize: 13, fontWeight: 600, lineHeight: 1.35 }}>{r.title}</div>
        <div className="num" style={{ fontSize: 12, color: 'var(--text-3)', overflowWrap: 'anywhere' }}>{meta}</div>
        {r.description && <div style={{ fontSize: 12.5, color: 'var(--text-2)', lineHeight: 1.45 }}>{r.description}</div>}
        {r.coverage && !compact && <div style={{ fontSize: 12, color: 'var(--text-3)' }}>{r.coverage}</div>}
        <div style={{ fontSize: 12, display: 'flex', gap: 5, alignItems: 'baseline', color: r.verified ? 'var(--success)' : 'var(--text-3)' }}>
          {r.verified && <ShieldCheck size={12} style={{ flexShrink: 0, transform: 'translateY(2px)' }} />}
          <span>{r.verified ? 'Confirmed on its page' : ''}{r.verified && r.note ? '; ' : ''}{r.note && <span style={{ color: 'var(--text-3)' }}>{r.note}</span>}</span>
        </div>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 2 }}>
          {r.kind === 'dataset' && onAdd && r.file_url && !r.needs_login && (r.imported.length
            ? <span style={{ fontSize: 12, color: 'var(--success)', display: 'inline-flex', gap: 4, alignItems: 'center' }}><Check size={12} /> Added to ARE</span>
            : <button style={{ ...btn('primary', !r.importable || busy), height: 26 }} disabled={!r.importable || busy} onClick={onAdd}
                title={r.importable ? 'Import it into the data catalog' : r.note}>
                {busy ? <Loader2 size={12} className="spin" /> : <Plus size={12} />} Add to ARE
              </button>)}
          {r.kind === 'dataset' && r.file_url && !r.needs_login && (
            <a href={r.file_url} download target="_blank" rel="noreferrer" style={{ ...btn(), height: 26, textDecoration: 'none' }}><Download size={12} /> Download</a>
          )}
          {r.kind === 'paper' && onOpenPaper && (
            <button style={{ ...btn('primary'), height: 26 }} onClick={() => onOpenPaper(r.page_url, r.title)}><BookOpen size={12} /> Open in the Library</button>
          )}
          <a href={r.page_url} target="_blank" rel="noreferrer" style={{ ...btn('ghost'), height: 26, textDecoration: 'none' }}><ExternalLink size={12} /> Page</a>
        </div>
      </div>
    </div>
  );
}
