/** Domain packs: runtimes (built images with their models), tools with golden-test results, templates, playbook. */
import { PackIcon } from '../flow/categoryIcons';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, Code2, FlaskConical, GitFork, Hammer, Loader2, Lock, RefreshCw, SquareFunction, Trash2 } from 'lucide-react';
import { btn, errorBox } from '../data-sources/styles';
import { packsApi, type Pack, type PackJob, type PackTool, type ToolCode } from './packsApi';
import { AddPackPanel } from './AddPackPanel';
import { PassMark, TailorDialog } from './TailorDialog';
import { PageHeader } from '../shell/PageHeader';
import { Segmented } from '../ui/Segmented';
import { Trust } from './Trust';
import { MethodDialog } from './MethodDialog';
import type { MethodJob } from './packsApi';

interface Props { onUseTemplate: (id: string) => void; focusTool?: { pack: string; tool: string } }

const ACTIVE = (j: PackJob) => j.status === 'queued' || j.status === 'running';

/** Headings, bullets and paragraphs of a markdown playbook (no HTML from the file is rendered). */
function Markdown({ text }: { text: string }) {
  return (
    <div style={{ fontSize: 13, lineHeight: 1.6, color: 'var(--text-2)', maxWidth: '76ch' }}>
      {text.split('\n').map((line, i) => {
        if (line.startsWith('### ')) return <div key={i} style={{ fontWeight: 600, color: 'var(--text)', marginTop: 10 }}>{line.slice(4)}</div>;
        if (line.startsWith('## ')) return <div key={i} className="serif" style={{ fontWeight: 600, fontSize: 15, color: 'var(--text)', marginTop: 16 }}>{line.slice(3)}</div>;
        if (line.startsWith('# ')) return <div key={i} className="serif" style={{ fontWeight: 600, fontSize: 18, color: 'var(--text)', marginTop: 4 }}>{line.slice(2)}</div>;
        if (/^\s*[-*] /.test(line)) return <div key={i} style={{ paddingLeft: 14 + (line.match(/^\s*/)?.[0].length ?? 0) * 6, textIndent: -10 }}>• {line.replace(/^\s*[-*] /, '')}</div>;
        return line.trim() ? <div key={i}>{line}</div> : <div key={i} style={{ height: 6 }} />;
      })}
    </div>
  );
}

/** The tool's own files and the pack's helper modules, read-only (copy them, or tailor the tool). */
function CodeView({ code }: { code: ToolCode }) {
  const names = [...Object.keys(code.files).filter(f => !f.startsWith('tests/')), ...Object.keys(code.lib), ...Object.keys(code.files).filter(f => f.startsWith('tests/'))];
  const [file, setFile] = useState(names.find(n => n.endsWith('.py')) ?? names[0]);
  const text = code.files[file] ?? code.lib[file] ?? '';
  return (
    <div>
      <div style={{ marginBottom: 6 }}><Segmented label="File" value={file} onChange={setFile} options={names.map(n => [n, n] as [string, string])} /></div>
      <pre style={{ margin: 0, padding: 10, maxHeight: 360, overflow: 'auto', background: 'var(--surface-2)', border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)', fontSize: 12, lineHeight: 1.5, color: 'var(--text)' }}>{text}</pre>
    </div>
  );
}

interface ToolRowProps { tool: PackTool; onTest: () => void; testing: boolean; onTailor: () => void; onRemoved: () => void; focused?: boolean }

function ToolRow({ tool, onTest, testing, onTailor, onRemoved, focused = false }: ToolRowProps) {
  const [open, setOpen] = useState(focused);
  const [code, setCode] = useState<ToolCode | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const toggleCode = () => code ? setCode(null) : packsApi.code(tool.key).then(setCode).catch(e => setErr((e as Error).message));
  const remove = () => packsApi.removeTool(tool.key).then(onRemoved).catch(e => setErr((e as Error).message));
  return (
    <div>
      <button onClick={() => setOpen(v => !v)} style={rowBtn} aria-expanded={open}>
        {open ? <ChevronDown size={13} color="var(--text-3)" /> : <ChevronRight size={13} color="var(--text-3)" />}
        <span style={{ fontWeight: 500, flex: 1, textAlign: 'left', minWidth: 0 }}>{tool.name}
          {tool.origin?.derived_from && <span style={{ marginLeft: 8, fontSize: 12, fontWeight: 400, color: 'var(--text-3)' }}>tailored from {tool.origin.derived_from.split('.')[1]}</span>}
          {tool.origin?.paper_job && <span style={{ marginLeft: 8, fontSize: 12, fontWeight: 400, color: 'var(--text-3)' }}>{(tool.origin.kind ?? 'method').replace('_', ' ')} from a paper</span>}
        </span>
        <span className="mono" style={{ fontSize: 11.5, color: 'var(--text-3)' }}>{tool.inputs.map(p => p.type).join(', ') || '—'} → {tool.outputs.map(p => p.type).join(', ')}</span>
        <Trust level={tool.trust} />
      </button>
      {open && (
        <div style={{ padding: '2px 14px 14px 35px', fontSize: 12.5, color: 'var(--text-2)', display: 'grid', gap: 8 }}>
          <div style={{ maxWidth: '76ch', lineHeight: 1.5 }}>{tool.description}</div>
          {tool.origin?.request && <div style={{ color: 'var(--text-2)' }}>Your request: “{tool.origin.request}”</div>}
          {tool.origin?.paper && <div style={{ color: 'var(--text-2)' }}>Implemented from “{tool.origin.paper}”</div>}
          {tool.origin?.warning && <div style={{ ...errorBox, color: 'var(--warning)', background: 'var(--warning-soft)', border: '1px solid color-mix(in srgb, var(--warning) 40%, transparent)' }}>{tool.origin.warning}</div>}
          <div style={{ color: 'var(--text-3)' }}>Runtime <code>{tool.runtime}</code> · node <code>tool:{tool.key}</code></div>
          {tool.tests.length > 0 && (
            <div>
              <div style={label}>Golden tests</div>
              {tool.tests.map(c => (
                <div key={c.case} style={{ fontSize: 12 }}>
                  <PassMark pass={c.status === 'pass'} /> {c.case}: {c.description}
                  <span className="num" style={{ color: 'var(--text-3)' }}> · {c.seconds} s</span>
                  {c.problems.map(p => <div key={p} style={{ color: 'var(--danger)', paddingLeft: 14 }}>{p}</div>)}
                </div>
              ))}
            </div>
          )}
          {tool.references.length > 0 && (
            <div>
              <div style={label}>References</div>
              {tool.references.map(r => <div key={r.text} style={{ fontSize: 12 }}>{r.url ? <a href={r.url} target="_blank" rel="noreferrer" style={{ color: 'var(--accent)' }}>{r.text}</a> : r.text}</div>)}
            </div>
          )}
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            <button style={btn('ghost', testing)} disabled={testing} onClick={onTest}>{testing ? <Loader2 size={12} className="spin" /> : <FlaskConical size={12} />} Run tests</button>
            <button style={btn('ghost')} onClick={toggleCode}><Code2 size={12} /> {code ? 'Hide code' : 'Code'}</button>
            {tool.inputs.length + tool.outputs.length > 0 && <button style={btn('ghost')} onClick={onTailor} title="Have the agent write a changed copy of this tool for you to review"><GitFork size={12} /> Tailor…</button>}
            {tool.origin && (confirmRemove
              ? <button style={btn('danger')} onClick={remove}><Trash2 size={12} /> Remove this {tool.origin.paper_job ? 'method' : 'tailored tool'}</button>
              : <button style={btn('ghost')} onClick={() => setConfirmRemove(true)}><Trash2 size={12} /> Remove</button>)}
          </div>
          {err && <div style={errorBox}>{err}</div>}
          {code && <CodeView code={code} />}
        </div>
      )}
    </div>
  );
}

export function PacksPage({ onUseTemplate, focusTool }: Props) {
  const [packs, setPacks] = useState<Pack[] | null>(null);
  const [selected, setSelected] = useState<string | null>(focusTool?.pack ?? null);
  // opened on a tool (from the command palette) while already on this page
  const [seenFocus, setSeenFocus] = useState(focusTool);
  if (focusTool !== seenFocus) {
    setSeenFocus(focusTool);
    if (focusTool) setSelected(focusTool.pack);
  }
  const [detail, setDetail] = useState<Pack | null>(null);
  const [jobs, setJobs] = useState<PackJob[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [showPlaybook, setShowPlaybook] = useState(false);
  const [tailoring, setTailoring] = useState<PackTool | null>(null);
  const [confirmUninstall, setConfirmUninstall] = useState(false);

  const load = useCallback(() => packsApi.list().then(p => { setPacks(p); setSelected(s => s ?? p.find(x => x.id !== 'core')?.id ?? p[0]?.id ?? null); })
    .catch(e => { setPacks([]); setError((e as Error).message); }), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (selected) packsApi.get(selected).then(setDetail).catch(e => setError((e as Error).message)); }, [selected, packs]);
  const loadJobs = useCallback(() => packsApi.jobs().then(setJobs).catch(() => undefined), []);
  useEffect(() => { loadJobs(); }, [loadJobs]);
  const active = jobs.some(ACTIVE);
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => { loadJobs(); load(); }, 3000);
    return () => clearInterval(t);
  }, [active, loadJobs, load]);

  const jobFor = useMemo(() => (kind: string, target: string) => jobs.find(j => j.pack === selected && j.kind === kind && (j.target === target || j.target === '*') && ACTIVE(j)), [jobs, selected]);
  const start = async (fn: () => Promise<PackJob>) => {
    try { const j = await fn(); setJobs(prev => [j, ...prev]); } catch (e) { setError((e as Error).message); }
  };

  if (!packs) return <div style={{ padding: 24, color: 'var(--text-3)' }}><Loader2 size={13} className="spin" /> Loading packs…</div>;
  const d = detail;
  const tested = d?.tools.filter(t => t.trust === 'tested').length ?? 0;
  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', background: 'var(--bg)', color: 'var(--text)' }}>
      <PageHeader title="Packs" context="Verified tools, pretrained models and templates for each field" />
      <div style={{ flex: 1, minHeight: 0, display: 'flex' }}>
        <aside style={{ width: 270, flexShrink: 0, borderRight: '1px solid var(--line-strong)', background: 'var(--surface)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
          <div role="list" style={{ flex: 1, overflowY: 'auto' }}>
            {packs.map(p => {
              const on = selected === p.id;
              return (
                <button key={p.id} role="listitem" aria-current={on || undefined} onClick={() => { setSelected(p.id); setConfirmUninstall(false); }}
                  style={{ display: 'block', width: '100%', textAlign: 'left', padding: '9px 12px 9px 10px', border: 'none', borderBottom: '1px solid var(--line)',
                           borderLeft: `2px solid ${on ? 'var(--accent)' : 'transparent'}`, background: on ? 'var(--accent-soft)' : 'transparent', color: 'inherit', cursor: 'pointer', font: 'inherit' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 7, fontSize: 13, fontWeight: on ? 600 : 500 }}>
                    <PackIcon pack={p.id} color={on ? 'var(--accent)' : 'var(--text-3)'} />{p.name}{p.third_party && <span style={thirdParty}>third-party</span>}
                  </div>
                  <div className="num" style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 2, paddingLeft: 21 }}>{p.tools.length} tools · {p.runtimes.length} runtimes · {p.templates.length} templates</div>
                </button>
              );
            })}
          </div>
          <div style={{ padding: 12, borderTop: '1px solid var(--line-strong)' }}>
            <AddPackPanel onInstalled={p => { setSelected(p.id); load(); }} />
          </div>
        </aside>
        <main style={{ flex: 1, minWidth: 0, overflowY: 'auto', padding: '20px 28px 32px' }}>
          {error && <div style={{ ...errorBox, marginBottom: 12 }}>{error}</div>}
          {d && (
            <div style={{ maxWidth: 980, display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 28 }}>
              <div>
                <h2 className="serif" style={{ fontSize: 22, fontWeight: 600, lineHeight: 1.25 }}>{d.name}</h2>
                <div className="num" style={{ fontSize: 12.5, color: 'var(--text-3)', marginTop: 2 }}>
                  version {d.version} · {d.license}
                  {d.tools.length > 0 && <> · <span style={{ color: tested === d.tools.length ? 'var(--success)' : 'var(--text-2)' }}>{tested} of {d.tools.length} tools pass their golden tests</span></>}
                </div>
                <p style={{ fontSize: 13.5, color: 'var(--text-2)', lineHeight: 1.55, margin: '8px 0 0', maxWidth: '76ch' }}>{d.description}</p>
                {d.errors.map(e => <div key={e} style={{ ...errorBox, marginTop: 6 }}>{e}</div>)}
                {d.id === 'methods' && <MethodsPanel onInstalled={load} />}
                {d.third_party && (
                  <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 10, fontSize: 12, color: 'var(--text-3)' }}>
                    <span style={{ ...thirdParty, marginLeft: 0 }}>third-party</span>
                    <span>Installed from {d.source?.url ?? d.source?.name ?? 'a ZIP'}{d.source?.ref ? ` @ ${d.source.ref}` : ''}{d.source?.installed_at ? ` on ${d.source.installed_at.slice(0, 10)}` : ''}</span>
                    {confirmUninstall
                      ? <button style={{ ...btn('danger'), marginLeft: 'auto' }} onClick={() => packsApi.uninstall(d.id).then(() => { setSelected(null); setConfirmUninstall(false); load(); }).catch(e => setError((e as Error).message))}>
                          <Trash2 size={12} /> Uninstall {d.name}</button>
                      : <button style={{ ...btn('ghost'), marginLeft: 'auto' }} onClick={() => setConfirmUninstall(true)}><Trash2 size={12} /> Uninstall</button>}
                  </div>
                )}
              </div>

              {d.runtimes.length > 0 && (
                <Section title="Runtimes" count={d.runtimes.length}>
                  <div className="list-rows">
                    {d.runtimes.map(rt => {
                      const job = jobFor('runtime', rt.id);
                      const built = !!rt.image;
                      return (
                        <div key={rt.id} style={{ padding: '10px 14px' }}>
                          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                            <code style={{ fontWeight: 600, color: 'var(--text)' }}>{rt.id}</code>
                            {rt.language === 'r' && <span title={`CRAN packages (Posit Package Manager snapshot ${rt.cran_snapshot}): ${rt.r_packages.join(', ')}`} style={tag}>R</span>}
                            <span style={{ fontSize: 12, color: built ? 'var(--success)' : rt.status === 'failed' ? 'var(--danger)' : 'var(--warning)' }}>
                              {job ? 'building…' : built ? `built${rt.duration_s ? ` in ${Math.round(rt.duration_s / 60)} min` : ''}` : rt.status ?? 'not built'}
                            </span>
                            {rt.assets > 0 && <span className="num" style={{ fontSize: 12, color: 'var(--text-3)' }}>· model files {(rt.assets / 1e6).toFixed(0)} MB</span>}
                            <button style={{ ...btn(built ? 'ghost' : 'primary', !!job), marginLeft: 'auto' }} disabled={!!job}
                              onClick={() => start(() => packsApi.build(d.id, rt.id))}>
                              {job ? <Loader2 size={12} className="spin" /> : <Hammer size={12} />} {built ? 'Rebuild' : 'Build'}
                            </button>
                          </div>
                          <div style={{ fontSize: 12.5, color: 'var(--text-2)', marginTop: 4, maxWidth: '76ch' }}>{rt.description}</div>
                          {rt.models.map(m => (
                            <div key={m.name} style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 4 }}>
                              <b style={{ color: 'var(--text-2)', fontWeight: 600 }}>{m.name}</b> · {m.license} · {m.source}{m.notes ? ` — ${m.notes}` : ''}
                            </div>
                          ))}
                          {rt.error && rt.status === 'failed' && !job && <BuildError text={rt.error} previous={built} />}
                          {job && <div className="mono" style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 6 }}>{job.log.slice(-1)[0]?.text}</div>}
                        </div>
                      );
                    })}
                  </div>
                  {d.gated_models.length > 0 && (
                    <div style={{ marginTop: 8, display: 'grid', gap: 4 }}>
                      {d.gated_models.map(m => (
                        <div key={m.name} style={{ fontSize: 12, color: 'var(--text-3)', display: 'flex', gap: 6 }}>
                          <Lock size={11} style={{ marginTop: 3, flexShrink: 0 }} /> <span><b style={{ fontWeight: 600 }}>{m.name}</b> ({m.license}): {m.notes}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </Section>
              )}

              {d.tools.length > 0 && (
                <Section title="Tools" count={d.tools.length}
                  action={<button style={btn('ghost', !!jobFor('test', '*'))} disabled={!!jobFor('test', '*')} onClick={() => start(() => packsApi.test(d.id))}>
                    {jobFor('test', '*') ? <Loader2 size={12} className="spin" /> : <RefreshCw size={12} />} Test all
                  </button>}>
                  <div className="list-rows">
                    {d.tools.map(t => <ToolRow key={`${t.id}:${focusTool?.tool === t.key}`} tool={t} testing={!!jobFor('test', t.id)} onTest={() => start(() => packsApi.test(d.id, t.id))}
                      onTailor={() => setTailoring(t)} onRemoved={load} focused={focusTool?.tool === t.key} />)}
                  </div>
                </Section>
              )}

              {d.templates.length > 0 && (
                <Section title="Templates" count={d.templates.length}>
                  <div className="list-rows">
                    {d.templates.map(t => (
                      <button key={t.id} onClick={() => onUseTemplate(t.id)} className="row-hover"
                        style={{ display: 'flex', alignItems: 'center', gap: 12, width: '100%', textAlign: 'left', padding: '9px 14px', border: 'none', background: 'transparent', color: 'inherit', cursor: 'pointer', font: 'inherit' }}>
                        <span style={{ flex: 1, minWidth: 0 }}>
                          <span style={{ display: 'block', fontSize: 13, fontWeight: 500 }}>{t.name}</span>
                          <span style={{ display: 'block', fontSize: 12.5, color: 'var(--text-3)', marginTop: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{t.description}</span>
                        </span>
                        <span style={{ fontSize: 12, color: 'var(--accent)', whiteSpace: 'nowrap' }}>Use template</span>
                      </button>
                    ))}
                  </div>
                </Section>
              )}

              {d.playbook && (
                <Section title="Playbook" action={
                  <button onClick={() => setShowPlaybook(v => !v)} style={btn('ghost')} aria-expanded={showPlaybook}>
                    {showPlaybook ? <ChevronDown size={13} /> : <ChevronRight size={13} />} {showPlaybook ? 'Hide' : 'Read'}
                  </button>}>
                  <div style={{ fontSize: 12.5, color: 'var(--text-3)', marginBottom: 8 }}>What Ask follows when it plans an analysis in this field.</div>
                  {d.third_party && (
                    <label style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 12.5, color: 'var(--text-2)', marginBottom: 8 }}>
                      <input name="packspage-playbook-enabled" type="checkbox" checked={d.playbook_enabled}
                        onChange={e => packsApi.setPlaybook(d.id, e.target.checked).then(() => load()).catch(err => setError((err as Error).message))} />
                      Let Ask follow this third-party playbook (read it first)
                    </label>
                  )}
                  {showPlaybook && <div style={{ ...box, padding: '14px 18px' }}><Markdown text={d.playbook} /></div>}
                </Section>
              )}
            </div>
          )}
        </main>
      </div>
      {tailoring && <TailorDialog tool={tailoring} onClose={() => setTailoring(null)} onInstalled={load} />}
    </div>
  );
}

/** A failed build: its first line, with the full log (often pages of image-layer output) behind a toggle. */
function BuildError({ text, previous }: { text: string; previous: boolean }) {
  const [open, setOpen] = useState(false);
  const first = text.split('\n')[0].slice(0, 240);
  const lead = previous ? 'The last rebuild failed; the previous build is still used.' : 'The build failed:';
  const more = text.length > first.length;
  return (
    <div style={{ ...errorBox, marginTop: 6 }}>
      <div style={{ display: 'flex', gap: 8, alignItems: 'baseline' }}>
        <span style={{ flex: 1, minWidth: 0, overflowWrap: 'anywhere' }}>{lead} {first}{more && !open ? '…' : ''}</span>
        {more && <button onClick={() => setOpen(o => !o)} style={{ background: 'none', border: 'none', padding: 0, color: 'var(--danger)', textDecoration: 'underline', cursor: 'pointer', font: 'inherit', whiteSpace: 'nowrap' }}>{open ? 'Hide log' : 'Show log'}</button>}
      </div>
      {open && <pre style={{ margin: '6px 0 0', maxHeight: 240, overflow: 'auto', fontSize: 11.5, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', color: 'var(--text-2)' }}>{text}</pre>}
    </div>
  );
}

/** The My methods pack: implement a method from a paper, and the requests so far (§17). */
function MethodsPanel({ onInstalled }: { onInstalled: () => void }) {
  const [jobs, setJobs] = useState<MethodJob[] | null>(null);
  const [open, setOpen] = useState<{ id?: string } | null>(null);
  const load = useCallback(() => packsApi.methods().then(setJobs).catch(() => setJobs([])), []);
  useEffect(() => { load(); }, [load]);
  const STATUS: Record<MethodJob['status'], string> = { queued: 'waiting', running: 'working', review: 'waiting for your review', approved: 'installed', rejected: 'rejected', failed: 'failed', covered: 'already a node' };
  return (
    <div style={{ marginTop: 14, display: 'grid', gap: 10 }}>
      <div><button style={btn('primary')} onClick={() => setOpen({})}><SquareFunction size={13} /> Implement a method from a paper</button></div>
      {!!jobs?.length && (
        <div className="list-rows">
          {jobs.slice(0, 8).map(j => (
            <button key={j.id} className="row-hover" onClick={() => setOpen({ id: j.id })}
              style={{ display: 'flex', gap: 10, alignItems: 'baseline', width: '100%', textAlign: 'left', padding: '8px 14px', border: 'none', background: 'transparent', color: 'inherit', cursor: 'pointer', font: 'inherit', fontSize: 12.5 }}>
              <span style={{ fontWeight: 500, flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{j.name ?? j.method?.name ?? j.paper_title}</span>
              <span style={{ color: 'var(--text-3)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: '40%' }}>{j.paper_title}</span>
              <span style={{ color: j.status === 'review' ? 'var(--accent)' : j.status === 'failed' ? 'var(--danger)' : 'var(--text-3)', whiteSpace: 'nowrap' }}>{STATUS[j.status]}</span>
            </button>
          ))}
        </div>
      )}
      {open && <MethodDialog jobId={open.id ?? null} onClose={() => { setOpen(null); load(); onInstalled(); }} />}
    </div>
  );
}

/** A titled part of a pack: small caps label, an optional count and an action on the right. */
function Section({ title, count, action, children }: { title: string; count?: number; action?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8, minHeight: 28 }}>
        <h3 className="label-caps">{title}</h3>
        {count != null && <span className="num" style={{ fontSize: 12, color: 'var(--text-3)' }}>{count}</span>}
        {action && <div style={{ marginLeft: 'auto' }}>{action}</div>}
      </div>
      {children}
    </section>
  );
}

const tag: React.CSSProperties = { fontSize: 11, fontWeight: 600, color: 'var(--text-2)', border: '1px solid var(--line-strong)', borderRadius: 'var(--radius-tag)', padding: '0 5px' };
const thirdParty: React.CSSProperties = { ...tag, marginLeft: 6, color: 'var(--warning)', borderColor: 'color-mix(in srgb, var(--warning) 40%, transparent)', verticalAlign: 'middle' };
const box: React.CSSProperties = { padding: 12, borderRadius: 'var(--radius-panel)', background: 'var(--surface)', border: '1px solid var(--line)' };
const rowBtn: React.CSSProperties = { width: '100%', display: 'flex', alignItems: 'center', gap: 8, padding: '9px 14px', background: 'none', border: 'none', color: 'var(--text)', cursor: 'pointer', fontSize: 13 };
const label: React.CSSProperties = { fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--text-3)', margin: '4px 0 2px' };
