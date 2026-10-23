/** Paper blocks in the Library (P3/P4): wrap a built paper, follow verification, browse and edit registered blocks. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { CheckCircle, ChevronDown, ChevronRight, Circle, Code2, GitBranch, Loader2, RefreshCw, Trash2, XCircle } from 'lucide-react';
import { Stepper } from '../ui/Stepper';
import { BlockChecks, type BlockCheckResults } from './BlockChecks';
import { PublishDialog, SharedBlocks } from './SharedBlocks';
import type { BlockManifest, BlockVerification, WrapJob } from '../../../../../packages/types/src/block';
import { api } from '../../lib/api';
import { btn, errorBox } from '../data-sources/styles';
import type { IncomingPipeline } from '../flow/FlowEditor';
import { TRUST_STYLE } from '../flow/flowApi';

export interface BlockSummary { manifest: BlockManifest; verification: BlockVerification }
export interface BlockDetailData extends BlockSummary { adapter: string; method_card: unknown }

const blocksApi = {
  wrap: (buildId: string) => api<WrapJob>('/api/blocks/wrap', { method: 'POST', body: JSON.stringify({ build_id: buildId }) }),
  wraps: () => api<WrapJob[]>('/api/blocks/wraps?limit=100'),
  registry: () => api<BlockSummary[]>('/api/blocks/registry'),
  block: (id: string) => api<BlockDetailData>(`/api/blocks/registry/${encodeURIComponent(id)}`),
  editAdapter: (id: string, code: string) =>
    api<BlockSummary>(`/api/blocks/registry/${encodeURIComponent(id)}/adapter`, { method: 'PUT', body: JSON.stringify({ code }) }),
  verify: (id: string) => api<WrapJob>(`/api/blocks/registry/${encodeURIComponent(id)}/verify`, { method: 'POST' }),
  remove: (id: string) => api<{ deleted: string }>(`/api/blocks/registry/${encodeURIComponent(id)}`, { method: 'DELETE' }),
};

const FILE_PORT = new Set(['Raster', 'Volume', 'Image2D', 'LabelMap', 'Geometry', 'Sequence', 'Structure', 'Audio', 'Document']);
const ACTIVE = (j: WrapJob) => j.status === 'queued' || j.status === 'running';
const STAGE_TEXT: Record<WrapJob['stage'], string> = {
  queued: 'queued', inspecting: 'reading the built repository', writing: 'writing the adapter', verifying: 'verifying in the sandbox',
  repairing: 'fixing the adapter from the sandbox error', registering: 'registering', done: 'done', failed: 'failed',
};

/** A canvas graph that feeds the block: a File folder (or Dataset) node per input, then the block. */
function canvasGraphFor(m: BlockManifest): IncomingPipeline {
  const nodes: NonNullable<IncomingPipeline['graph']>['nodes'] = [];
  const edges: NonNullable<IncomingPipeline['graph']>['edges'] = [];
  m.inputs.forEach((p, k) => {
    const id = `${p.name}_source`;
    nodes.push(FILE_PORT.has(p.type)
      ? { id, type: 'file_source', position: { x: 0, y: k * 170 }, data: { label: `${p.name} files`, params: { folder: '', pattern: '*', data_type: p.type } } }
      : { id, type: 'dataset_source', position: { x: 0, y: k * 170 }, data: { label: p.name, params: {} } });
    edges.push({ source: id, sourceHandle: 'out', target: 'block', targetHandle: p.name });
  });
  nodes.push({ id: 'block', type: `block:${m.id}`, position: { x: 340, y: 0 },
    data: { label: m.name.slice(0, 60), params: Object.fromEntries(m.params.map(p => [p.name, p.default])) } });
  return { name: m.name.slice(0, 60), graph: { nodes, edges } };
}

export function TrustBadge({ level }: { level?: string | null }) {
  const t = TRUST_STYLE[level ?? 'unverified'] ?? TRUST_STYLE.unverified;
  return <span title={t.hint} style={{ fontSize: 11, fontWeight: 600, color: t.color, border: `1px solid color-mix(in srgb, ${t.color} 40%, transparent)`, background: `color-mix(in srgb, ${t.color} 8%, transparent)`, borderRadius: 'var(--radius-control)', padding: '1px 7px' }}>{t.label}</span>;
}

function useWraps(filter: (j: WrapJob) => boolean) {
  const [jobs, setJobs] = useState<WrapJob[]>([]);
  const load = useCallback(() => blocksApi.wraps().then(setJobs).catch(() => undefined), []);
  useEffect(() => { load(); }, [load]);
  const mine = useMemo(() => jobs.filter(filter), [jobs, filter]);
  const active = mine.some(ACTIVE);
  useEffect(() => {
    if (!active) return;
    const t = setInterval(load, 1500);
    return () => clearInterval(t);
  }, [active, load]);
  return { jobs: mine, reload: load, setJobs };
}

function Levels({ v }: { v: BlockVerification | null | undefined }) {
  if (!v?.levels?.length) return null;
  return (
    <div style={{ display: 'grid', gap: 3, marginTop: 6 }}>
      {v.levels.map(l => (
        <div key={l.level}>
        <div style={{ display: 'flex', gap: 6, fontSize: 12, alignItems: 'flex-start' }}>
          {l.status === 'pass' || l.status === 'ran' ? <CheckCircle size={12} color="var(--success)" style={{ marginTop: 2 }} />
            : l.status === 'fail' ? <XCircle size={12} color="var(--danger)" style={{ marginTop: 2 }} /> : <Circle size={12} color="var(--text-3)" style={{ marginTop: 2 }} />}
          <span style={{ fontWeight: 600, minWidth: 22 }}>{l.level}</span>
          <span style={{ color: 'var(--text-2)' }}>{l.level === 'L0' ? 'synthetic input' : 'repository example'}: {l.status}</span>
          <span style={{ color: 'var(--text-3)', flex: 1, wordBreak: 'break-word' }}>{l.detail}</span>
          {l.seconds > 0 && <span style={{ color: 'var(--text-3)' }}>{l.seconds} s</span>}
        </div>
        {l.measured && Object.keys(l.measured).length > 0 && (
          <div style={{ fontSize: 12, color: 'var(--text-3)', paddingLeft: 40 }}>
            {'precision' in l.measured ? "Against the authors' annotated boxes" : "Dice against the authors' ground truth"}:{' '}
            {Object.entries(l.measured).map(([f, d]) => `${f} ${d === null ? 'no match' : Number.isInteger(d) ? d : d.toFixed(3)}`).join(' · ')}
          </div>
        )}
        </div>
      ))}
    </div>
  );
}

/** The wrap of one build: start button, live stage and log, verification result. */
export function WrapSection({ buildId, onOpenInCanvas }: { buildId: string; onOpenInCanvas?: (p: IncomingPipeline) => void }) {
  const filter = useCallback((j: WrapJob) => j.build_id === buildId, [buildId]);
  const { jobs, reload, setJobs } = useWraps(filter);
  const [error, setError] = useState<string | null>(null);
  const [showLog, setShowLog] = useState(false);
  const latest = jobs[0];
  const start = async () => {
    setError(null);
    try { const j = await blocksApi.wrap(buildId); setJobs(prev => [j, ...prev]); setTimeout(reload, 500); }
    catch (e) { setError((e as Error).message); }
  };
  const openCanvas = async () => {
    if (!latest?.block_id || !onOpenInCanvas) return;
    try { onOpenInCanvas(canvasGraphFor((await blocksApi.block(latest.block_id)).manifest)); }
    catch (e) { setError((e as Error).message); }
  };
  return (
    <div style={card}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <Code2 size={15} color="var(--warning)" />
        <div style={{ fontSize: 13, fontWeight: 600 }}>Paper block</div>
        {latest?.trust && <TrustBadge level={latest.trust} />}
        <span style={{ marginLeft: 'auto', display: 'flex', gap: 6 }}>
          {latest?.status === 'done' && latest.block_id && onOpenInCanvas && <button style={btn()} onClick={openCanvas}><GitBranch size={12} /> Open on Canvas</button>}
          <button style={btn(latest ? 'ghost' : 'primary', !!latest && ACTIVE(latest))} disabled={!!latest && ACTIVE(latest)} onClick={start}>
            {latest && ACTIVE(latest) ? <><Loader2 size={12} className="spin" /> Wrapping…</> : latest ? 'Wrap again' : 'Wrap as block'}
          </button>
        </span>
      </div>
      {!latest && <p style={muted}>Writes an adapter that runs the paper's code on your data, checks it on a synthetic input and on the repository's own example in the sandbox, then adds it to the Canvas as a node.</p>}
      {latest && (
        <>
          {latest.stages?.length ? (
            <div style={{ margin: '8px 0 2px' }}><Stepper steps={latest.stages} /></div>
          ) : null}
          <div style={{ fontSize: 12, color: 'var(--text-2)', marginTop: 6 }}>
            {ACTIVE(latest) ? (latest.stages?.length ? 'Wrapping…' : `${STAGE_TEXT[latest.stage]}…`) : latest.status === 'done' ? `Registered as ${latest.block_id}` : 'Wrapping failed'}
            {latest.attempts > 1 && ` · ${latest.attempts} attempts`}{latest.backend && ` · adapter by ${latest.backend}`}
          </div>
          <Levels v={latest.verification} />
          {latest.error && <div style={{ ...errorBox, marginTop: 6 }}>{latest.error}</div>}
          {(latest.verification?.notes ?? []).map(n => <div key={n} style={{ ...muted, marginTop: 4 }}>Note: {n}</div>)}
          <button onClick={() => setShowLog(v => !v)} style={{ ...linkBtn, marginTop: 6 }}>{showLog ? <ChevronDown size={11} /> : <ChevronRight size={11} />} Log · {latest.log.length}</button>
          {showLog && <pre style={pre}>{latest.log.map(l => l.text).join('\n')}</pre>}
        </>
      )}
      {error && <div style={{ ...errorBox, marginTop: 6 }}>{error}</div>}
    </div>
  );
}

/** Every registered block: ports, parameters with their evidence, verification, adapter (editable). */
export function BlocksPanel({ onOpenInCanvas }: { onOpenInCanvas?: (p: IncomingPipeline) => void }) {
  const [blocks, setBlocks] = useState<BlockSummary[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<BlockDetailData | null>(null);
  const [code, setCode] = useState('');
  const [publishing, setPublishing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const filter = useCallback((j: WrapJob) => j.mode === 'verify' && j.block_id === selected, [selected]);
  const { jobs: verifies, setJobs } = useWraps(filter);
  const verifying = verifies[0] && ACTIVE(verifies[0]);

  const load = useCallback(() => blocksApi.registry().then(b => { setBlocks(b); setSelected(s => s ?? b[0]?.manifest.id ?? null); })
    .catch(e => { setBlocks([]); setError((e as Error).message); }), []);
  useEffect(() => { load(); }, [load]);
  const loadDetail = useCallback((id: string) => blocksApi.block(id).then(d => { setDetail(d); setCode(d.adapter); }).catch(e => setError((e as Error).message)), []);
  useEffect(() => { if (selected) loadDetail(selected); }, [selected, loadDetail]);
  const checksChanged = useCallback(() => { if (selected) { loadDetail(selected); load(); } }, [selected, loadDetail, load]);
  useEffect(() => { if (verifies[0] && !verifying && selected) { loadDetail(selected); load(); } }, [verifying]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!blocks) return <div style={muted}><Loader2 size={12} className="spin" /> Loading blocks…</div>;
  if (!blocks.length) return <><div style={muted}>No paper blocks yet. Build a paper in the sandbox, then use "Wrap as block", or install one shared by someone else.</div><SharedBlocks onInstalled={load} /></>;
  const m = detail?.manifest;
  const dirty = detail && code !== detail.adapter;
  return (
    <>
    <div style={{ display: 'grid', gridTemplateColumns: '240px 1fr', gap: 14, minHeight: 0 }}>
      <div style={{ display: 'grid', gap: 6, alignContent: 'start' }}>
        {blocks.map(b => (
          <button key={b.manifest.id} onClick={() => setSelected(b.manifest.id)}
            style={{ ...listItem, border: `1px solid ${selected === b.manifest.id ? 'color-mix(in srgb, var(--warning) 53%, transparent)' : 'var(--line)'}` }}>
            <div style={{ fontWeight: 600, fontSize: 12.5, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{b.manifest.name}</div>
            <div style={{ display: 'flex', gap: 6, alignItems: 'center', marginTop: 4 }}>
              <TrustBadge level={b.manifest.trust.level} />
              <span style={{ fontSize: 11, color: 'var(--text-3)' }}>{b.manifest.inputs.map(p => p.type).join(', ')} → {b.manifest.outputs.map(p => p.type).join(', ')}</span>
            </div>
          </button>
        ))}
      </div>
      {m && detail && (
        <div style={{ ...card, minWidth: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <div style={{ fontSize: 14, fontWeight: 600 }}>{m.name}</div>
            <TrustBadge level={m.trust.level} />
            <code style={{ fontSize: 11, color: 'var(--text-3)' }}>{m.id} · {m.version}</code>
            <span style={{ marginLeft: 'auto', display: 'flex', gap: 6 }}>
              {onOpenInCanvas && <button style={btn()} onClick={() => onOpenInCanvas(canvasGraphFor(m))}><GitBranch size={12} /> Open on Canvas</button>}
              <button style={btn()} onClick={() => setPublishing(true)} title="A signed bundle for your index repository">Publish…</button>
              <button style={btn('ghost', !!verifying)} disabled={!!verifying}
                onClick={async () => { try { const j = await blocksApi.verify(m.id); setJobs(p => [j, ...p]); } catch (e) { setError((e as Error).message); } }}>
                {verifying ? <Loader2 size={12} className="spin" /> : <RefreshCw size={12} />} Verify again
              </button>
              <button style={btn('danger')} aria-label="Delete block" onClick={async () => {
                if (!confirm(`Delete the block ${m.name}? Pipelines that use it will stop working.`)) return;
                try { await blocksApi.remove(m.id); setSelected(null); setDetail(null); load(); } catch (e) { setError((e as Error).message); }
              }}><Trash2 size={12} /></button>
            </span>
          </div>
          {m.trust.summary && <p style={{ fontSize: 12.5, color: 'var(--text-2)', margin: '8px 0 0' }}>{m.trust.summary}</p>}
          <div style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 6 }}>
            {m.source.repo && <>Code <a href={m.source.repo.url} target="_blank" rel="noreferrer" style={{ color: 'var(--accent)' }}>{m.source.repo.url.replace('https://github.com/', '')}</a> @ {m.source.repo.commit.slice(0, 7)} · </>}
            licence {m.license.code ?? 'unknown'}{m.license.weights ? ` (weights ${m.license.weights})` : ''} · image <code>{m.runtime.image}</code>
          </div>
          {(m.source.weights?.length ?? 0) > 0 && (
            <>
              <div style={sectionLabel}>Weights</div>
              {m.source.weights!.map(w => (
                <div key={w.file ?? w.uri} style={{ fontSize: 12, display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  <code>{w.file ?? w.uri}</code>
                  {w.bytes && <span className="num" style={{ color: 'var(--text-3)' }}>{(Number(w.bytes) / 1e6).toFixed(1)} MB</span>}
                  {w.sha256 && <span className="num" title={`SHA-256 ${w.sha256}`} style={{ color: 'var(--text-3)' }}>sha256 {w.sha256.slice(0, 16)}…</span>}
                </div>
              ))}
            </>
          )}
          <div style={sectionLabel}>Ports</div>
          {[...m.inputs.map(p => ({ ...p, dir: 'in' })), ...m.outputs.map(p => ({ ...p, dir: 'out' }))].map(p => (
            <div key={`${p.dir}${p.name}`} style={{ fontSize: 12, display: 'flex', gap: 8 }}>
              <span style={{ color: 'var(--text-3)', minWidth: 26 }}>{p.dir}</span><code>{p.name}</code>
              <span style={{ color: 'var(--warning)' }}>{p.type}</span><span style={{ color: 'var(--text-3)' }}>{p.doc}</span>
            </div>
          ))}
          {m.params.length > 0 && <div style={sectionLabel}>Parameters</div>}
          {m.params.map(p => (
            <div key={p.name} style={{ fontSize: 12, display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <code>{p.name}</code><span style={{ color: 'var(--text-3)' }}>{p.type} = {String(p.default)}{p.range ? ` (${p.range[0]}–${p.range[1]})` : ''}{p.choices ? ` [${p.choices.join(', ')}]` : ''}</span>
              <span style={{ color: 'var(--text-2)' }}>{p.doc}</span>{p.evidence && <span style={{ color: 'var(--success)' }}>{p.evidence}</span>}
            </div>
          ))}
          <div style={sectionLabel}>Verification</div>
          <Levels v={verifies[0] && ACTIVE(verifies[0]) ? null : detail.verification} />
          {verifying && (verifies[0].stages?.length
            ? <Stepper steps={verifies[0].stages} />
            : <div style={muted}><Loader2 size={12} className="spin" /> {STAGE_TEXT[verifies[0].stage]}…</div>)}
          <div style={sectionLabel}>Further checks on your data</div>
          <BlockChecks blockId={m.id} adapter={String(m.trust.adapter ?? '')} results={detail.verification.checks as BlockCheckResults | undefined}
            reportedHint={String(((detail.method_card as { reported_metrics?: { value?: { value?: string }[] | null } } | null)?.reported_metrics?.value ?? [])[0]?.value ?? '')}
            onChanged={checksChanged} />
          <div style={sectionLabel}>Adapter (are_block.py)</div>
          <textarea name="blocks-code" value={code} onChange={e => setCode(e.target.value)} spellCheck={false}
            style={{ width: '100%', boxSizing: 'border-box', minHeight: 260, fontFamily: '"IBM Plex Mono", Consolas, monospace', fontSize: 12, lineHeight: 1.45, color: 'var(--text)', background: 'var(--bg)', border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)', padding: 10 }} />
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 6 }}>
            <button style={btn('primary', !dirty)} disabled={!dirty} onClick={async () => {
              try { await blocksApi.editAdapter(m.id, code); setStatus('Saved. The block is marked "modified" until you verify it again.'); loadDetail(m.id); load(); }
              catch (e) { setError((e as Error).message); }
            }}>Save adapter</button>
            {dirty && <button style={btn()} onClick={() => setCode(detail.adapter)}>Discard</button>}
            {status && <span style={{ fontSize: 12, color: 'var(--warning)' }}>{status}</span>}
          </div>
          {error && <div style={{ ...errorBox, marginTop: 8 }}>{error}</div>}
        </div>
      )}
    </div>
    <div style={{ marginTop: 18 }}><SharedBlocks onInstalled={load} /></div>
    {publishing && m && <PublishDialog blockId={m.id} name={m.name} onClose={() => setPublishing(false)} />}
    </>
  );
}

const card: React.CSSProperties = { background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)', padding: 16 };
const muted: React.CSSProperties = { fontSize: 12, color: 'var(--text-3)', lineHeight: 1.5 };
const sectionLabel: React.CSSProperties = { fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--text-3)', margin: '14px 0 6px' };
const linkBtn: React.CSSProperties = { background: 'none', border: 'none', color: 'var(--text-3)', cursor: 'pointer', fontSize: 12, padding: 0, display: 'inline-flex', alignItems: 'center', gap: 4 };
const pre: React.CSSProperties = { fontSize: 12, whiteSpace: 'pre-wrap', wordBreak: 'break-word', maxHeight: 260, overflow: 'auto', background: 'var(--bg)', padding: 8, borderRadius: 'var(--radius-control)', color: 'var(--text-2)' };
const listItem: React.CSSProperties = { textAlign: 'left', padding: '9px 10px', borderRadius: 'var(--radius-panel)', background: 'var(--surface)', color: 'inherit', cursor: 'pointer' };
