import { useCallback, useEffect, useRef, useState } from 'react';
import { MethodDialog } from '../packs/MethodDialog';
import { Dialog } from '../ui/Dialog';
import { Stepper } from '../ui/Stepper';
import { FindPanel } from '../find/FindPanel';
import { PageHeader } from '../shell/PageHeader';
import { Segmented } from '../ui/Segmented';
import { btn } from '../data-sources/styles';
import { BlocksPanel, WrapSection } from './BlocksPanel';
import { ReferencesPanel } from './ReferencesPanel';
import type { IncomingPipeline } from '../flow/FlowEditor';
import {
  BookOpen, CheckCircle, AlertCircle, Circle, Loader2, Upload, Search,
  GitBranch, Box, FileText, Scale, Cpu, Database, ChevronDown, ChevronRight, ExternalLink, Globe,
} from 'lucide-react';
import type { AppPage } from '../nav/AppNavRail';
import { API_BASE } from '../../lib/api';
import type {
  IntakeJob, ReadinessReport, MethodCard, Evidenced, Evidence, Availability, StageState, BuildJob, SandboxStatus, WebFinding,
} from '../../../../../packages/types/src/block';

interface LibraryPageProps {
  onNavigate: (page: AppPage) => void;
  initialJobId?: string;     // a paper opened from Home
  initialReference?: string;  // a knowledge-bank reference opened from the Map or the command palette
  onOpenInCanvas?: (p: IncomingPipeline) => void;
}

const API = API_BASE;                        // same origin: works through the dev proxy, the built app and a tunnel
const ACCENT = 'var(--accent)';

/** Stages beyond S3 are shown so users see where a paper is in the whole pipeline (implementation_plan.md §4). */
const FUTURE_STAGES = ['Verifying', 'Ready'];
const STAGE_LABEL: Record<string, string> = { resolving: 'Found', researching: 'Researched', understanding: 'Understood' };

export function LibraryPage({ initialJobId, initialReference, onOpenInCanvas }: LibraryPageProps) {
  const [tab, setTab] = useState<'papers' | 'blocks' | 'references'>(initialReference ? 'references' : 'papers');
  // opened on a reference (from the Map or the command palette) while already on this page
  const [seenReference, setSeenReference] = useState(initialReference);
  if (initialReference !== seenReference) {
    setSeenReference(initialReference);
    if (initialReference) setTab('references');
  }
  const [finding, setFinding] = useState(false);
  const [query, setQuery] = useState('');
  const [jobs, setJobs] = useState<IntakeJob[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(initialJobId ?? null);
  const [error, setError] = useState<string | null>(null);
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const loadJobs = useCallback(async () => {
    try {
      const res = await fetch(`${API}/api/intake`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: IntakeJob[] = await res.json();
      setJobs(data);
      setBackendOnline(true);
    } catch {
      setBackendOnline(false);
    }
  }, []);

  useEffect(() => { loadJobs(); }, [loadJobs]);

  // Poll while any job is still running
  const anyRunning = jobs.some(j => j.status === 'queued' || j.status === 'running');
  useEffect(() => {
    if (!anyRunning) return;
    const t = setInterval(loadJobs, 1000);
    return () => clearInterval(t);
  }, [anyRunning, loadJobs]);

  const startJob = async (init: RequestInit, path: string) => {
    setError(null);
    try {
      const res = await fetch(`${API}/api/intake${path}`, { method: 'POST', ...init });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail ?? `HTTP ${res.status}`);
      setJobs(prev => [data as IntakeJob, ...prev]);
      setSelectedId((data as IntakeJob).id);
    } catch (err: any) {
      setError(err.message);
    }
  };

  const startQuery = (q: string) =>
    startJob({ headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ query: q }) }, '');

  const submitQuery = () => {
    if (!query.trim()) return;
    startQuery(query.trim());
    setQuery('');
  };

  const uploadPdf = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    await startJob({ headers: { 'X-Filename': file.name }, body: await file.arrayBuffer() }, '/pdf');
    if (fileRef.current) fileRef.current.value = '';
  };

  const selected = jobs.find(j => j.id === selectedId) ?? jobs[0] ?? null;

  return (
    <div style={s.root}>
      <PageHeader title="Library" context="Turn a paper into a runnable block: find its code, weights and licence, build it, verify it, run it on the Canvas"
        actions={<>
          <button style={btn()} onClick={() => setFinding(true)} title="Have agy find papers on the web"><Globe size={13} /> Find papers</button>
          <Segmented value={tab} options={[['papers', 'Papers'], ['blocks', 'Blocks'], ['references', 'References']]} onChange={setTab} />
        </>} />
      {finding && (
        <Dialog title="Find papers online" context="agy searches arXiv, journals and paper indexes; ARE confirms each one on its page"
          onClose={() => setFinding(false)} width="min(860px, 94vw)" height="min(760px, 90vh)">
          <FindPanel kind="papers" onOpenPaper={url => { setFinding(false); setTab('papers'); startQuery(url); }} />
        </Dialog>
      )}

      {backendOnline === false && (
        <div style={s.banner}><AlertCircle size={14} /> Backend offline — start the ARE orchestrator to use the Library</div>
      )}

      {tab === 'references' ? <div style={{ flex: 1, overflow: 'auto', padding: 20 }}><ReferencesPanel focusId={initialReference} /></div>
        : tab === 'blocks' ? <div style={{ flex: 1, overflow: 'auto', padding: 20 }}><BlocksPanel onOpenInCanvas={onOpenInCanvas} /></div> : (
      <div style={s.body}>
        {/* Left: intake + history */}
        <div style={s.left}>
          <div style={s.intake}>
            <div style={s.inputRow}>
              <Search size={14} color="var(--text-3)" />
              <input name="librarypage-arxiv-link-doi-github"
                value={query}
                onChange={e => setQuery(e.target.value)}
                onKeyDown={e => e.key === 'Enter' && submitQuery()}
                placeholder="arXiv link, DOI, GitHub repo, HF model or paper title"
                style={s.input}
              />
            </div>
            <div style={{ display: 'flex', gap: 8 }}>
              <button onClick={submitQuery} style={s.primaryBtn} disabled={!query.trim()}>Find</button>
              <button onClick={() => fileRef.current?.click()} style={s.ghostBtn}><Upload size={13} /> PDF</button>
              <input name="librarypage-file" ref={fileRef} type="file" accept="application/pdf" style={{ display: 'none' }} onChange={uploadPdf} />
            </div>
            {error && <div style={s.error}>{error}</div>}
          </div>
          <div style={s.jobList}>
            {jobs.length === 0 && backendOnline && <div style={s.muted}>No papers yet. Paste a link above.</div>}
            {jobs.map(j => (
              <button key={j.id} onClick={() => setSelectedId(j.id)} style={s.jobItem(j.id === selected?.id)}>
                <JobStatusIcon job={j} />
                <div style={{ minWidth: 0, flex: 1, textAlign: 'left' }}>
                  <div style={s.jobTitle}>{j.readiness?.paper?.title ?? j.query}</div>
                  <div style={s.jobMeta}>{j.readiness ? verdictLabel(j.readiness.verdict) : j.status}</div>
                </div>
              </button>
            ))}
          </div>
        </div>

        {/* Right: detail */}
        <div style={s.detail}>
          {selected ? <JobDetail job={selected} onUseRepo={startQuery} onOpenInCanvas={onOpenInCanvas} /> : (
            <div style={s.empty}>
              <BookOpen size={40} color={`color-mix(in srgb, ${ACCENT} 27%, transparent)`} />
              <p>Paste a paper link to see whether its method can run on your data.</p>
            </div>
          )}
        </div>
      </div>
      )}
    </div>
  );
}

// ─── Detail ──────────────────────────────────────────────────────────────────

function JobDetail({ job, onUseRepo, onOpenInCanvas }: { job: IntakeJob; onUseRepo: (url: string) => void; onOpenInCanvas?: (p: IncomingPipeline) => void }) {
  const [implementing, setImplementing] = useState(false);
  const r = job.readiness;
  const { builds, sandbox, startBuild, error: buildError } = useBuilds(job);
  const latest = builds[0];
  const repo = r?.code.items[0];
  const canBuild = job.status === 'done' && r?.code.status === 'found' && !!repo?.commit;
  const building = latest && (latest.status === 'queued' || latest.status === 'running');
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={s.card}>
        <div style={s.cardTitle}>{r?.paper?.title ?? job.query}</div>
        {r?.paper && (
          <div style={s.muted2}>
            {r.paper.authors.slice(0, 4).join(', ')}{r.paper.authors.length > 4 ? ' et al.' : ''}
            {r.paper.year ? ` · ${r.paper.year}` : ''}{r.paper.venue ? ` · ${r.paper.venue}` : ''}
            {r.paper.url && <a href={r.paper.url} target="_blank" rel="noreferrer" style={s.link}> <ExternalLink size={11} /></a>}
          </div>
        )}
        <div style={s.stages}>
          {job.stages.map(st => (
            <div key={st.name} style={s.stageRow}>
              <StageIcon state={st.state} />
              <span style={s.stageName}>{STAGE_LABEL[st.name] ?? st.name}</span>
              <span style={s.stageDetail}>{st.detail}</span>
              {st.elapsed_s != null && <span style={s.stageTime}>{st.elapsed_s} s</span>}
            </div>
          ))}
          <div style={s.stageRow}>
            <BuildStageIcon build={latest} />
            <span style={s.stageName}>Built</span>
            <span style={s.stageDetail}>{latest ? buildSummary(latest) : 'not built yet'}</span>
            {latest?.result && <span style={s.stageTime}>{latest.result.duration_s} s</span>}
          </div>
          {FUTURE_STAGES.map(name => (
            <div key={name} style={{ ...s.stageRow, opacity: 0.35 }}>
              <Circle size={13} />
              <span style={s.stageName}>{name}</span>
              <span style={s.stageDetail}>{name === 'Verifying' ? 'wrap the built image as a block below' : "reproducing the paper's reported metric (L2): not yet"}</span>
            </div>
          ))}
        </div>
        {job.error && <div style={s.error}>{job.error}</div>}
        {job.status === 'done' && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 4 }}>
            <button onClick={() => setImplementing(true)} style={s.ghostBtn} title="Write the method the paper describes as a node, checked in the sandbox">
              Implement its method as a node
            </button>
            <span style={s.note}>For a formula, algorithm or physical model the paper describes{canBuild ? '' : ' without code'}</span>
          </div>
        )}
        {implementing && (
          <MethodDialog start={{ paperJob: job.id, title: job.readiness?.paper?.title ?? job.query }} onClose={() => setImplementing(false)}
            onAddToCanvas={type => onOpenInCanvas?.({ name: 'Untitled pipeline', graph: { nodes: [{ id: 'method_1', type, position: { x: 0, y: 0 }, data: { params: {} } }], edges: [] } })} />
        )}
        {canBuild && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 4 }}>
            <button onClick={() => startBuild(false)} style={s.primaryBtn} disabled={!!building || !sandbox?.running}>
              {building ? 'Building…' : latest ? 'Rebuild in sandbox' : 'Build in sandbox'}
            </button>
            {sandbox?.gpu && (
              <button onClick={() => startBuild(true)} style={s.ghostBtn} disabled={!!building}>GPU build</button>
            )}
            {sandbox && !sandbox.running && <span style={s.note}>Start the container engine to build (podman machine start)</span>}
          </div>
        )}
        {buildError && <div style={s.error}>{buildError}</div>}
      </div>

      {latest?.status === 'built' && <WrapSection buildId={latest.id} onOpenInCanvas={onOpenInCanvas} />}
      {latest && <BuildView build={latest} />}
      {r && <Readiness report={r} onUseRepo={onUseRepo} />}
      {job.method_card && <MethodCardView card={job.method_card} />}
    </div>
  );
}

// ─── Sandboxed build (P2) ────────────────────────────────────────────────────

function useBuilds(job: IntakeJob) {
  const [builds, setBuilds] = useState<BuildJob[]>([]);
  const [sandbox, setSandbox] = useState<SandboxStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await fetch(`${API}/api/blocks/builds?intake_job_id=${encodeURIComponent(job.id)}`);
      if (res.ok) setBuilds(await res.json());
    } catch { /* backend offline banner covers this */ }
  }, [job.id]);

  useEffect(() => {
    load();
    fetch(`${API}/api/blocks/status`).then(r => r.json()).then(setSandbox).catch(() => setSandbox(null));
  }, [load]);

  const active = builds.some(b => b.status === 'queued' || b.status === 'running');
  useEffect(() => {
    if (!active) return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [active, load]);

  const startBuild = async (gpu: boolean) => {
    setError(null);
    try {
      const res = await fetch(`${API}/api/blocks/build`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ intake_job_id: job.id, gpu }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail ?? `HTTP ${res.status}`);
      setBuilds(prev => [data as BuildJob, ...prev]);
    } catch (err: any) {
      setError(err.message);
    }
  };
  return { builds, sandbox, startBuild, error };
}

function buildSummary(b: BuildJob): string {
  if (b.status === 'queued') return 'queued';
  if (b.status === 'running') return 'building in the sandbox (dependencies, weights, pickle scan)…';
  const res = b.result;
  if (b.status === 'built') return `image ${res?.image}${res?.repairs.length ? ` · ${res.repairs.length} automatic repair(s)` : ''}`;
  if (b.status === 'blocked') return 'blocked: a weight file failed the safety scan';
  if (b.status === 'unavailable') return 'Container engine not running';
  return b.error ?? res?.notes.slice(-1)[0] ?? 'build failed';
}

function BuildStageIcon({ build }: { build?: BuildJob }) {
  if (!build) return <Circle size={13} color="var(--text-3)" />;
  if (build.status === 'built') return <CheckCircle size={13} color="var(--success)" />;
  if (build.status === 'queued' || build.status === 'running') return <Loader2 size={13} color={ACCENT} className="spin" />;
  return <AlertCircle size={13} color="var(--danger)" />;
}

function BuildView({ build }: { build: BuildJob }) {
  const res = build.result;
  const [showLock, setShowLock] = useState(false);
  const denied = res?.hosts.filter(h => !h.allowed) ?? [];
  const packages = res?.lockfile.split('\n').filter(Boolean) ?? [];
  return (
    <div style={s.card}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <Box size={15} color={ACCENT} />
        <div style={s.sectionTitle}>Sandbox build</div>
        <span style={s.verdict(build.status === 'built' ? 'ready' : build.status === 'running' || build.status === 'queued' ? 'partial' : 'blocked')}>
          {build.status}
        </span>
        <span style={{ ...s.muted2, marginLeft: 'auto' }}>{build.gpu ? 'GPU' : 'CPU'} · commit {build.commit.slice(0, 7)}</span>
      </div>
      {build.stages?.length ? <div style={{ margin: '8px 0 4px' }}><Stepper steps={build.stages} /></div> : null}
      {!res && <p style={s.muted2}>Building in an isolated container. Its only network access is an allowlist proxy for package and model hosts; nothing from the repository runs on this machine.</p>}
      {res && (
        <>
          {res.image && <div style={s.itemLine}>Image <code>{res.image}</code> · dependencies from {res.env_spec}</div>}
          {res.attempts.map(a => (
            <div key={a.n} style={s.itemLine}>
              {a.ok ? <CheckCircle size={11} color="var(--success)" /> : <AlertCircle size={11} color="var(--danger)" />} attempt {a.n} on <code>{a.base_image}</code>
              {a.repair && <span style={s.note}> → {a.repair}</span>}
            </div>
          ))}
          <div style={s.row}>
            <span style={s.rowLabel}>Network</span>
            <div style={s.rowBody}>
              {res.hosts.filter(h => h.allowed).map(h => <span key={h.host} style={s.chip}>{h.host} ×{h.count}</span>)}
              {denied.map(h => <span key={h.host} style={{ ...s.chip, background: 'var(--danger-soft)', color: 'var(--danger)' }}>✗ {h.host} ×{h.count}</span>)}
              {denied.length > 0 && <div style={s.note}>Refused by the allowlist proxy (the build could not reach these hosts)</div>}
            </div>
          </div>
          <div style={s.row}>
            <span style={s.rowLabel}>Weights</span>
            <div style={s.rowBody}>
              {(res.weights.files ?? []).map(f => (
                <div key={f.path} style={s.itemLine}>{f.path.split('/').slice(-1)[0]} <span style={s.muted2}>· {(f.size / 1e6).toFixed(1)} MB · sha256 {f.sha256.slice(0, 12)}</span></div>
              ))}
              {(res.weights.skipped ?? []).map(sk => <div key={sk.uri} style={s.note}>skipped {sk.uri}: {sk.reason}</div>)}
              {!res.weights.files?.length && !res.weights.skipped?.length && <span style={s.muted2}>none requested</span>}
            </div>
          </div>
          <div style={s.row}>
            <span style={s.rowLabel}>Pickle scan</span>
            <div style={s.rowBody}>
              <span style={s.availability(res.scan.verdict === 'safe' ? 'found' : res.scan.verdict === 'unsafe' ? 'missing' : 'gated')}>{res.scan.verdict ?? 'n/a'}</span>
              {(res.scan.files ?? []).filter(f => f.verdict !== 'safe' && f.verdict !== 'skipped').map(f => (
                <div key={f.path} style={s.note}>{f.path}: {[...f.dangerous, ...f.unknown].slice(0, 5).join(', ')}</div>
              ))}
            </div>
          </div>
          {packages.length > 0 && (
            <div style={s.row}>
              <span style={s.rowLabel}>Lockfile</span>
              <div style={s.rowBody}>
                <button onClick={() => setShowLock(v => !v)} style={s.evidenceBtn}>{showLock ? <ChevronDown size={12} /> : <ChevronRight size={12} />} {packages.length} packages</button>
                {showLock && <pre style={s.pre}>{packages.join('\n')}</pre>}
              </div>
            </div>
          )}
          {res.notes.map(n => <div key={n} style={s.note}>{n}</div>)}
        </>
      )}
      {build.error && <div style={s.error}>{build.error}</div>}
    </div>
  );
}

function Readiness({ report: r, onUseRepo }: { report: ReadinessReport; onUseRepo: (url: string) => void }) {
  const repo = r.code.items[0];
  const findings = r.web_findings ?? [];  // jobs saved before S1b have no field
  return (
    <div style={s.card}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <div style={s.sectionTitle}>Readiness</div>
        <span style={s.verdict(r.verdict)}>{verdictLabel(r.verdict)}</span>
        <span style={{ ...s.muted2, marginLeft: 'auto' }}>{r.elapsed_s} s</span>
      </div>
      {r.blockers.length > 0 && (
        <ul style={s.blockers}>{r.blockers.map(b => <li key={b}>{b}</li>)}</ul>
      )}
      <Row icon={GitBranch} label="Code" avail={r.code}>
        {repo && (
          <>
            <a href={repo.commit ? `${repo.url}/tree/${repo.commit}` : repo.url} target="_blank" rel="noreferrer" style={s.link}>
              {repo.owner}/{repo.repo}{repo.commit ? `@${repo.commit.slice(0, 7)}` : ''}
            </a>
            <span style={s.muted2}> · found via {repo.found_via}{repo.stars != null ? ` · ★ ${repo.stars}` : ''}</span>
          </>
        )}
      </Row>
      <Row icon={Box} label="Weights" avail={r.weights}>
        {r.weights.items.slice(0, 4).map(w => (
          <div key={w.uri} style={s.itemLine}>
            {w.uri.startsWith('http') ? <a href={w.uri} target="_blank" rel="noreferrer" style={s.link}>{shortUri(w.uri)}</a> : shortUri(w.uri)}
            <span style={s.muted2}> · {w.found_via}{w.license ? ` · ${w.license}` : ''}{w.gated ? ' · gated' : ''}</span>
          </div>
        ))}
      </Row>
      <Row icon={Database} label="Example data" avail={r.example_data}>
        {r.example_data.items.slice(0, 3).map(p => <div key={p} style={s.itemLine}>{p}</div>)}
      </Row>
      <div style={s.row}>
        <Scale size={14} color="var(--text-3)" />
        <span style={s.rowLabel}>Licences</span>
        <div style={s.rowBody}>
          code: {r.licenses.code ?? 'unknown'} · weights: {r.licenses.weights ?? 'unknown'}
          {r.licenses.notes.map(n => <div key={n} style={s.note}>{n}</div>)}
        </div>
      </div>
      <div style={s.row}>
        <Cpu size={14} color="var(--text-3)" />
        <span style={s.rowLabel}>Compute</span>
        <div style={s.rowBody}>
          {r.compute.framework ?? 'framework unknown'}
          {r.compute.gpu_likely != null && ` · GPU ${r.compute.gpu_likely ? 'likely needed' : 'not needed'}`}
          {r.compute.est_vram_gb != null && ` · ~${r.compute.est_vram_gb} GB VRAM`}
        </div>
      </div>
      {findings.length > 0 && <WebFindings findings={findings} onUseRepo={onUseRepo} />}
      {r.notes.length > 0 && <div style={{ marginTop: 8 }}>{r.notes.map(n => <div key={n} style={s.note}>{n}</div>)}</div>}
    </div>
  );
}

const FINDING_KIND: Record<WebFinding['kind'], string> = { code: 'Code', weights: 'Weights', example_data: 'Example data' };
const GITHUB_REPO = /^https:\/\/(?:www\.)?github\.com\/[A-Za-z0-9-]+\/[A-Za-z0-9._-]+/;

/** S1b suggestions. Never used automatically: a code repo is only adopted by starting a new intake from it. */
function WebFindings({ findings, onUseRepo }: { findings: WebFinding[]; onUseRepo: (url: string) => void }) {
  return (
    <div style={{ marginTop: 12 }}>
      <div style={{ ...s.rowLabel, width: 'auto', marginBottom: 6 }}>Web research suggestions</div>
      {findings.map(f => (
        <div key={`${f.kind}:${f.url}`} style={{ ...s.itemLine, marginBottom: 8 }}>
          <span style={{ ...s.muted2, marginRight: 6 }}>{FINDING_KIND[f.kind]}</span>
          <a href={f.url} target="_blank" rel="noreferrer" style={s.link}>{shortUri(f.url)}</a>
          <span style={{ ...s.muted2, color: f.verified ? 'var(--success)' : 'var(--warning)' }}>
            {' '}· {f.verified ? 'checked on its source page' : 'not verified'}
          </span>
          {f.kind === 'code' && f.verified && GITHUB_REPO.test(f.url) && (
            <button onClick={() => onUseRepo(f.url)} style={{ ...s.ghostBtn, marginLeft: 8, padding: '2px 8px' }}>
              Use this repository
            </button>
          )}
          <div style={s.note}>
            “{f.quote}” · <a href={f.source_url} target="_blank" rel="noreferrer" style={s.link}>{shortUri(f.source_url)}</a>
            {f.note ? ` · ${f.note}` : ''}
          </div>
        </div>
      ))}
    </div>
  );
}

function Row({ icon: Icon, label, avail, children }: {
  icon: typeof GitBranch; label: string; avail: Availability<unknown>; children?: React.ReactNode;
}) {
  return (
    <div style={s.row}>
      <Icon size={14} color="var(--text-3)" />
      <span style={s.rowLabel}>{label}</span>
      <div style={s.rowBody}>
        <span style={s.availability(avail.status)}>{avail.status}</span> {children}
        {avail.notes.map(n => <div key={n} style={s.note}>{n}</div>)}
      </div>
    </div>
  );
}

function MethodCardView({ card }: { card: MethodCard }) {
  return (
    <div style={s.card}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <FileText size={15} color={ACCENT} />
        <div style={s.sectionTitle}>Method Card</div>
        <span style={{ ...s.muted2, marginLeft: 'auto' }}>{card.extractor}</span>
      </div>
      <p style={s.muted2}>Every value below is backed by a quote that was checked against the paper, README or code. Values without a verified quote are shown as unverified guesses.</p>
      <Field label="Task" field={card.task} render={v => v} />
      <Field label="Modality" field={card.modality} render={v => v} />
      <Field label="Inputs" field={card.inputs} render={v => v.map(p => (
        <div key={p.name} style={s.itemLine}>
          <b>{p.name}</b>{p.type ? ` · ${p.type}` : ''}{p.format ? ` · ${p.format}` : ''}
          {Object.entries(p.constraints).map(([k, val]) => <span key={k} style={s.chip}>{k}: {val}</span>)}
          {p.preprocessing.map(step => <div key={step} style={s.note}>→ {step}</div>)}
        </div>
      ))} />
      <Field label="Outputs" field={card.outputs} render={v => v.map(p => (
        <div key={p.name} style={s.itemLine}><b>{p.name}</b>{p.type ? ` · ${p.type}` : ''}{p.format ? ` · ${p.format}` : ''}</div>
      ))} />
      <Field label="Parameters" field={card.params} render={v => v.map(p => (
        <div key={p.name} style={s.itemLine}>
          <code>--{p.name}</code> <span style={s.muted2}>{p.type}{p.default != null ? ` = ${JSON.stringify(p.default)}` : ''}</span>
          {p.choices && <span style={s.muted2}> ({p.choices.join(' | ')})</span>}
          {p.doc && <div style={s.note}>{p.doc}</div>}
        </div>
      ))} />
      <Field label="Reported results" field={card.reported_metrics} render={v => v.map(m => (
        <div key={`${m.name}${m.value}`} style={s.itemLine}>{m.name}: <b>{m.value}</b>{m.dataset ? ` on ${m.dataset}` : ''}{m.reference ? ` (${m.reference})` : ''}</div>
      ))} />
      <Field label="Hardware" field={card.hardware} render={v => (
        <span>{v.gpu_required == null ? '' : v.gpu_required ? 'GPU' : 'CPU is fine'}{v.min_vram_gb != null ? ` · ≥${v.min_vram_gb} GB VRAM` : ''}{v.notes ? ` · ${v.notes}` : ''}</span>
      )} />
      <Field label="Entry points" field={card.entry_points} render={v => v.map(e => (
        <div key={`${e.path}${e.line}${e.symbol}`} style={s.itemLine}><code>{e.path}{e.line ? `:${e.line}` : ''}</code> <span style={s.muted2}>{e.kind}{e.symbol ? ` · ${e.symbol}` : ''}</span></div>
      ))} />
      <Field label="Training data" field={card.training_data} render={v => v} />
      <Field label="Limitations" field={card.limitations} render={v => v.map(l => <div key={l} style={s.itemLine}>{l}</div>)} />
    </div>
  );
}

function Field<T>({ label, field, render }: { label: string; field: Evidenced<T>; render: (v: T) => React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const hasValue = field.value != null;
  const guess = !hasValue && field.unverified_value != null;
  if (!hasValue && !guess && field.evidence.length === 0) {
    return (
      <div style={s.field}>
        <span style={s.fieldLabel}>{label}</span>
        <span style={s.unknown}>not stated in the sources</span>
      </div>
    );
  }
  return (
    <div style={s.field}>
      <span style={s.fieldLabel}>{label}</span>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
          <div style={{ flex: 1, minWidth: 0, opacity: guess ? 0.55 : 1 }}>
            {hasValue ? render(field.value as T) : render(field.unverified_value as T)}
            {guess && <div style={s.guess}>unverified guess: the supporting quote was not found in the sources</div>}
          </div>
          <span style={s.confidence(field.confidence)}>{field.confidence}</span>
          {field.evidence.length > 0 && (
            <button onClick={() => setOpen(o => !o)} style={s.evidenceBtn}>
              {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />} {field.evidence.length}
            </button>
          )}
        </div>
        {open && field.evidence.map((e, i) => <EvidenceLine key={i} e={e} />)}
      </div>
    </div>
  );
}

function EvidenceLine({ e }: { e: Evidence }) {
  return (
    <div style={s.evidence(e.verified)}>
      {e.verified ? <CheckCircle size={11} color="var(--success)" /> : <AlertCircle size={11} color="var(--danger)" />}
      <span style={s.evidenceLoc}>{e.source} · {e.loc}</span>
      <span style={s.quote}>“{e.quote}”</span>
    </div>
  );
}

// ─── Small helpers ───────────────────────────────────────────────────────────

function JobStatusIcon({ job }: { job: IntakeJob }) {
  if (job.status === 'failed') return <AlertCircle size={14} color="var(--danger)" />;
  if (job.status !== 'done') return <Loader2 size={14} color={ACCENT} className="spin" />;
  const v = job.readiness?.verdict;
  return <CheckCircle size={14} color={v === 'ready' ? 'var(--success)' : v === 'partial' ? 'var(--warning)' : 'var(--danger)'} />;
}

function StageIcon({ state }: { state: StageState }) {
  if (state === 'done') return <CheckCircle size={13} color="var(--success)" />;
  if (state === 'running') return <Loader2 size={13} color={ACCENT} className="spin" />;
  if (state === 'failed') return <AlertCircle size={13} color="var(--danger)" />;
  return <Circle size={13} color="var(--text-3)" />;
}

function verdictLabel(v: ReadinessReport['verdict']): string {
  return v === 'ready' ? 'Ready to build' : v === 'partial' ? 'Partly ready' : 'Blocked';
}

function shortUri(uri: string): string {
  return uri.replace(/^https?:\/\//, '').replace(/^hf:\/\//, 'huggingface: ').slice(0, 80);
}

const STATUS_COLOR: Record<string, string> = {
  found: 'var(--success)', missing: 'var(--danger)', gated: 'var(--warning)', manual: 'var(--warning)', unknown: 'var(--text-3)',
};
const CONFIDENCE_COLOR: Record<string, string> = {
  high: 'var(--success)', medium: 'var(--accent)', low: 'var(--warning)', unknown: 'var(--text-3)',
};

const s = {
  root: {
    width: '100%', height: '100%', display: 'flex', flexDirection: 'column' as const,
    background: 'var(--bg)', color: 'var(--text)', overflow: 'hidden',
  },
  banner: {
    padding: '10px 20px', background: 'var(--danger-soft)', borderBottom: '1px solid var(--danger)',
    fontSize: 12, color: 'var(--danger)', display: 'flex', alignItems: 'center', gap: 8,
  },
  body: { flex: 1, display: 'flex', overflow: 'hidden' },
  left: {
    width: 340, flexShrink: 0, borderRight: '1px solid var(--line)',
    display: 'flex', flexDirection: 'column' as const, overflow: 'hidden',
  },
  intake: { padding: 12, display: 'flex', flexDirection: 'column' as const, gap: 8, borderBottom: '1px solid var(--line)' },
  inputRow: {
    display: 'flex', alignItems: 'center', gap: 8, height: 30, padding: '0 8px', borderRadius: 'var(--radius-control)',
    background: 'var(--surface)', border: '1px solid var(--line-control)',
  },
  input: { flex: 1, background: 'transparent', border: 'none', outline: 'none', color: 'var(--text)', fontSize: 13 },
  primaryBtn: { ...btn('primary'), flex: 1 },
  ghostBtn: btn(),
  error: { fontSize: 12, color: 'var(--danger)', background: 'var(--danger-soft)', padding: '6px 8px', borderRadius: 'var(--radius-control)' },
  jobList: { flex: 1, overflowY: 'auto' as const, padding: 8, display: 'flex', flexDirection: 'column' as const, gap: 4 },
  jobItem: (active: boolean): React.CSSProperties => ({
    display: 'flex', alignItems: 'center', gap: 10, padding: '9px 10px', borderRadius: 'var(--radius-panel)', cursor: 'pointer',
    background: active ? 'var(--accent-soft)' : 'transparent',
    border: active ? '1px solid color-mix(in srgb, var(--accent) 40%, transparent)' : '1px solid transparent', color: 'var(--text)',
  }),
  jobTitle: { fontSize: 12, fontWeight: 600, whiteSpace: 'nowrap' as const, overflow: 'hidden', textOverflow: 'ellipsis' },
  jobMeta: { fontSize: 11, color: 'var(--text-3)', marginTop: 2 },
  muted: { padding: 16, color: 'var(--text-3)', fontSize: 12 },
  muted2: { fontSize: 12, color: 'var(--text-3)' },
  detail: { flex: 1, overflowY: 'auto' as const, padding: 20 },
  empty: {
    height: '100%', display: 'flex', flexDirection: 'column' as const, alignItems: 'center', justifyContent: 'center',
    gap: 12, color: 'var(--text-3)', fontSize: 13,
  },
  card: {
    background: 'var(--surface)', border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)',
    padding: 16, display: 'flex', flexDirection: 'column' as const, gap: 8,
  },
  cardTitle: { fontSize: 15, fontWeight: 600 },
  sectionTitle: { fontSize: 13, fontWeight: 600 },
  link: { color: 'var(--accent)', textDecoration: 'none' },
  stages: { display: 'flex', flexDirection: 'column' as const, gap: 6, marginTop: 6, fontFamily: '"IBM Plex Mono", Consolas, monospace' },
  stageRow: { display: 'flex', alignItems: 'center', gap: 8, fontSize: 12 },
  stageName: { width: 80, fontWeight: 600 },
  stageDetail: { flex: 1, color: 'var(--text-3)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' as const },
  stageTime: { color: 'var(--text-3)' },
  verdict: (v: string): React.CSSProperties => ({
    fontSize: 12, fontWeight: 600, padding: '2px 8px', borderRadius: 'var(--radius-panel)',
    color: v === 'ready' ? 'var(--success)' : v === 'partial' ? 'var(--warning)' : 'var(--danger)',
    background: v === 'ready' ? 'var(--success-soft)' : v === 'partial' ? 'var(--warning-soft)' : 'var(--danger-soft)',
  }),
  blockers: { margin: 0, paddingLeft: 18, fontSize: 12, color: 'var(--warning)' },
  row: { display: 'flex', alignItems: 'flex-start', gap: 8, fontSize: 12, padding: '6px 0', borderTop: '1px solid var(--line)' },
  rowLabel: { width: 100, flexShrink: 0, color: 'var(--text-3)', fontWeight: 600 },
  rowBody: { flex: 1, minWidth: 0 },
  itemLine: { fontSize: 12, marginTop: 2, overflowWrap: 'anywhere' as const },
  note: { fontSize: 12, color: 'var(--text-3)', marginTop: 2 },
  availability: (status: string): React.CSSProperties => ({
    fontSize: 11, fontWeight: 600, textTransform: 'uppercase', color: STATUS_COLOR[status] ?? 'var(--text)', marginRight: 6,
  }),
  field: { display: 'flex', gap: 10, padding: '8px 0', borderTop: '1px solid var(--line)', fontSize: 12 },
  fieldLabel: { width: 110, flexShrink: 0, color: 'var(--text-3)', fontWeight: 600 },
  unknown: { color: 'var(--text-3)', fontStyle: 'italic' as const },
  guess: { fontSize: 11, color: 'var(--warning)', marginTop: 2 },
  confidence: (c: string): React.CSSProperties => ({ fontSize: 11, fontWeight: 600, color: CONFIDENCE_COLOR[c], textTransform: 'uppercase' }),
  evidenceBtn: {
    background: 'transparent', border: '1px solid var(--line-strong)', borderRadius: 'var(--radius-control)', color: 'var(--text-3)',
    fontSize: 11, cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 2, padding: '1px 5px',
  },
  evidence: (ok: boolean): React.CSSProperties => ({
    display: 'flex', alignItems: 'baseline', gap: 6, fontSize: 12, marginTop: 4, padding: '4px 6px', borderRadius: 'var(--radius-control)',
    background: ok ? 'var(--success-soft)' : 'var(--danger-soft)',
  }),
  evidenceLoc: { color: 'var(--text-3)', whiteSpace: 'nowrap' as const, fontFamily: '"IBM Plex Mono", Consolas, monospace' },
  quote: { color: 'var(--text-2)', fontStyle: 'italic' as const, overflowWrap: 'anywhere' as const },
  chip: {
    display: 'inline-block', fontSize: 11, marginLeft: 6, padding: '1px 6px', borderRadius: 'var(--radius-panel)',
    background: 'var(--accent-soft)', color: 'var(--accent)',
  },
  pre: {
    fontSize: 11, maxHeight: 220, overflow: 'auto', background: 'var(--scrim)', padding: 8, borderRadius: 'var(--radius-control)',
    color: 'var(--text-2)', fontFamily: '"IBM Plex Mono", Consolas, monospace',
  },
};
