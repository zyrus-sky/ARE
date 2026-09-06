/** Domain packs: runtimes (built images with their models), tools with golden-test results, templates, playbook. */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, Code2, Cpu, FlaskConical, Hammer, LayoutTemplate, Loader2, Lock, RefreshCw, Sparkles, Trash2 } from 'lucide-react';
import { btn, errorBox } from '../data-sources/styles';
import { packsApi, type Pack, type PackJob, type PackTool, type ToolCode } from './packsApi';
import { AddPackPanel } from './AddPackPanel';
import { TailorDialog } from './TailorDialog';
import { Trust } from './Trust';

interface Props { onUseTemplate: (id: string) => void }

const ACTIVE = (j: PackJob) => j.status === 'queued' || j.status === 'running';

/** Headings, bullets and paragraphs of a markdown playbook (no HTML from the file is rendered). */
function Markdown({ text }: { text: string }) {
  return (
    <div style={{ fontSize: 12.5, lineHeight: 1.6, color: 'rgba(255,255,255,0.8)' }}>
      {text.split('\n').map((line, i) => {
        if (line.startsWith('### ')) return <div key={i} style={{ fontWeight: 700, marginTop: 10 }}>{line.slice(4)}</div>;
        if (line.startsWith('## ')) return <div key={i} style={{ fontWeight: 800, fontSize: 13.5, marginTop: 14 }}>{line.slice(3)}</div>;
        if (line.startsWith('# ')) return <div key={i} style={{ fontWeight: 800, fontSize: 15, marginTop: 6 }}>{line.slice(2)}</div>;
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
      <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap', marginBottom: 6 }}>
        {names.map(n => <button key={n} onClick={() => setFile(n)} style={{ ...btn(), padding: '2px 8px', fontSize: 11, ...(n === file ? { color: '#38bdf8', border: '1px solid #38bdf866' } : {}) }}>{n}</button>)}
      </div>
      <pre style={{ margin: 0, padding: 10, maxHeight: 360, overflow: 'auto', background: '#060912', borderRadius: 8, fontSize: 11.5, lineHeight: 1.5, color: 'rgba(255,255,255,0.8)' }}>{text}</pre>
    </div>
  );
}

interface ToolRowProps { tool: PackTool; onTest: () => void; testing: boolean; onTailor: () => void; onRemoved: () => void }

function ToolRow({ tool, onTest, testing, onTailor, onRemoved }: ToolRowProps) {
  const [open, setOpen] = useState(false);
  const [code, setCode] = useState<ToolCode | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const toggleCode = () => code ? setCode(null) : packsApi.code(tool.key).then(setCode).catch(e => setErr((e as Error).message));
  const remove = () => packsApi.removeTool(tool.key).then(onRemoved).catch(e => setErr((e as Error).message));
  return (
    <div style={{ borderRadius: 9, background: 'rgba(255,255,255,0.025)', border: '1px solid rgba(255,255,255,0.05)' }}>
      <button onClick={() => setOpen(v => !v)} style={rowBtn}>
        {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        <span style={{ fontWeight: 600, flex: 1, textAlign: 'left' }}>{tool.name}
          {tool.origin && <span style={{ marginLeft: 8, fontSize: 10.5, fontWeight: 600, color: '#c4b5fd' }}>tailored from {tool.origin.derived_from.split('.')[1]}</span>}
        </span>
        <span style={{ fontSize: 10.5, color: 'rgba(255,255,255,0.4)' }}>{tool.inputs.map(p => p.type).join(', ') || '—'} → {tool.outputs.map(p => p.type).join(', ')}</span>
        <Trust level={tool.trust} />
      </button>
      {open && (
        <div style={{ padding: '0 12px 12px 30px', fontSize: 12, color: 'rgba(255,255,255,0.7)', display: 'grid', gap: 6 }}>
          <div>{tool.description}</div>
          {tool.origin && <div style={{ color: '#c4b5fd' }}>Your request: “{tool.origin.request}”</div>}
          <div style={{ color: 'rgba(255,255,255,0.45)' }}>Runtime <code>{tool.runtime}</code> · node <code>tool:{tool.key}</code></div>
          {tool.tests.length > 0 && (
            <div>
              <div style={label}>Golden tests</div>
              {tool.tests.map(c => (
                <div key={c.case} style={{ fontSize: 11.5 }}>
                  <span style={{ color: c.status === 'pass' ? '#34d399' : '#f87171' }}>{c.status === 'pass' ? '✓' : '✗'}</span> {c.case}: {c.description}
                  <span style={{ color: 'rgba(255,255,255,0.35)' }}> · {c.seconds} s</span>
                  {c.problems.map(p => <div key={p} style={{ color: '#fca5a5', paddingLeft: 14 }}>{p}</div>)}
                </div>
              ))}
            </div>
          )}
          {tool.references.length > 0 && (
            <div>
              <div style={label}>References</div>
              {tool.references.map(r => <div key={r.text} style={{ fontSize: 11.5 }}>{r.url ? <a href={r.url} target="_blank" rel="noreferrer" style={{ color: '#7dd3fc' }}>{r.text}</a> : r.text}</div>)}
            </div>
          )}
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
            <button style={btn('ghost', testing)} disabled={testing} onClick={onTest}>{testing ? <Loader2 size={12} className="spin" /> : <FlaskConical size={12} />} Run tests</button>
            <button style={btn('ghost')} onClick={toggleCode}><Code2 size={12} /> {code ? 'Hide code' : 'Code'}</button>
            {tool.inputs.length + tool.outputs.length > 0 && <button style={btn('ghost')} onClick={onTailor}><Sparkles size={12} /> Tailor…</button>}
            {tool.origin && (confirmRemove
              ? <button style={btn('danger')} onClick={remove}><Trash2 size={12} /> Remove this tailored tool</button>
              : <button style={btn('ghost')} onClick={() => setConfirmRemove(true)}><Trash2 size={12} /> Remove</button>)}
          </div>
          {err && <div style={errorBox}>{err}</div>}
          {code && <CodeView code={code} />}
        </div>
      )}
    </div>
  );
}

export function PacksPage({ onUseTemplate }: Props) {
  const [packs, setPacks] = useState<Pack[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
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

  if (!packs) return <div style={{ padding: 24, color: 'rgba(255,255,255,0.5)' }}><Loader2 size={13} className="spin" /> Loading packs…</div>;
  const d = detail;
  const tested = d?.tools.filter(t => t.trust === 'tested').length ?? 0;
  return (
    <div style={{ display: 'flex', height: '100%', background: '#07090e', color: '#e2e8f0' }}>
      <aside style={{ width: 260, borderRight: '1px solid rgba(255,255,255,0.06)', padding: 14, display: 'grid', gap: 8, alignContent: 'start', overflowY: 'auto' }}>
        <div style={{ fontSize: 15, fontWeight: 800, marginBottom: 4 }}>Packs</div>
        <div style={{ fontSize: 11.5, color: 'rgba(255,255,255,0.5)', marginBottom: 6 }}>Verified tools, pretrained models and templates per field</div>
        {packs.map(p => (
          <button key={p.id} onClick={() => { setSelected(p.id); setConfirmUninstall(false); }} style={{ ...packBtn, border: `1px solid ${selected === p.id ? `${p.color}88` : 'rgba(255,255,255,0.07)'}` }}>
            <div style={{ fontWeight: 700 }}>{p.icon} {p.name}{p.third_party && <span style={thirdParty}>third-party</span>}</div>
            <div style={{ fontSize: 11, color: 'rgba(255,255,255,0.5)', marginTop: 2 }}>{p.domain}</div>
            <div style={{ fontSize: 10.5, color: 'rgba(255,255,255,0.4)', marginTop: 4 }}>{p.tools.length} tools · {p.runtimes.length} runtimes · {p.templates.length} templates</div>
          </button>
        ))}
        <AddPackPanel onInstalled={p => { setSelected(p.id); load(); }} />
      </aside>
      <main style={{ flex: 1, overflowY: 'auto', padding: 20 }}>
        {error && <div style={{ ...errorBox, marginBottom: 12 }}>{error}</div>}
        {d && (
          <div style={{ maxWidth: 1000, display: 'grid', gap: 18 }}>
            <div>
              <div style={{ fontSize: 20, fontWeight: 800 }}>{d.icon} {d.name} <span style={{ fontSize: 12, color: 'rgba(255,255,255,0.4)', fontWeight: 500 }}>v{d.version}</span></div>
              <p style={{ fontSize: 13, color: 'rgba(255,255,255,0.65)', lineHeight: 1.55, margin: '6px 0 0' }}>{d.description}</p>
              {d.tools.length > 0 && <div style={{ fontSize: 12, color: 'rgba(255,255,255,0.5)', marginTop: 6 }}>{tested} of {d.tools.length} tools pass their golden tests · {d.license}</div>}
              {d.errors.map(e => <div key={e} style={{ ...errorBox, marginTop: 6 }}>{e}</div>)}
              {d.third_party && (
                <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 8, fontSize: 11.5, color: 'rgba(255,255,255,0.5)' }}>
                  <span style={thirdParty}>third-party</span>
                  <span>Installed from {d.source?.url ?? d.source?.name ?? 'a ZIP'}{d.source?.ref ? ` @ ${d.source.ref}` : ''}{d.source?.installed_at ? ` on ${d.source.installed_at.slice(0, 10)}` : ''}</span>
                  {confirmUninstall
                    ? <button style={{ ...btn('danger'), marginLeft: 'auto' }} onClick={() => packsApi.uninstall(d.id).then(() => { setSelected(null); setConfirmUninstall(false); load(); }).catch(e => setError((e as Error).message))}>
                        <Trash2 size={12} /> Uninstall {d.name}</button>
                    : <button style={{ ...btn('ghost'), marginLeft: 'auto' }} onClick={() => setConfirmUninstall(true)}><Trash2 size={12} /> Uninstall</button>}
                </div>
              )}
            </div>

            {d.runtimes.length > 0 && (
              <section>
                <div style={section}><Cpu size={13} /> Runtimes</div>
                <div style={{ display: 'grid', gap: 8 }}>
                  {d.runtimes.map(rt => {
                    const job = jobFor('runtime', rt.id);
                    const built = !!rt.image;
                    return (
                      <div key={rt.id} style={box}>
                        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                          <code style={{ fontWeight: 700 }}>{rt.id}</code>
                          {rt.language === 'r' && <span title={`CRAN packages (Posit Package Manager snapshot ${rt.cran_snapshot}): ${rt.r_packages.join(', ')}`}
                            style={{ fontSize: 10, fontWeight: 700, color: '#93c5fd', border: '1px solid #93c5fd55', borderRadius: 4, padding: '0 5px' }}>R</span>}
                          <span style={{ fontSize: 11, color: built ? '#34d399' : rt.status === 'failed' ? '#f87171' : '#fbbf24' }}>
                            {job ? 'building…' : built ? `built${rt.duration_s ? ` in ${Math.round(rt.duration_s / 60)} min` : ''}` : rt.status ?? 'not built'}
                          </span>
                          {rt.assets > 0 && <span style={{ fontSize: 11, color: 'rgba(255,255,255,0.4)' }}>· model files {(rt.assets / 1e6).toFixed(0)} MB</span>}
                          <button style={{ ...btn(built ? 'ghost' : 'primary', !!job), marginLeft: 'auto' }} disabled={!!job}
                            onClick={() => start(() => packsApi.build(d.id, rt.id))}>
                            {job ? <Loader2 size={12} className="spin" /> : <Hammer size={12} />} {built ? 'Rebuild' : 'Build'}
                          </button>
                        </div>
                        <div style={{ fontSize: 12, color: 'rgba(255,255,255,0.6)', marginTop: 4 }}>{rt.description}</div>
                        {rt.models.map(m => (
                          <div key={m.name} style={{ fontSize: 11.5, color: 'rgba(255,255,255,0.55)', marginTop: 4 }}>
                            <b style={{ color: 'rgba(255,255,255,0.8)' }}>{m.name}</b> · {m.license} · {m.source}{m.notes ? ` — ${m.notes}` : ''}
                          </div>
                        ))}
                        {rt.error && !job && <div style={{ ...errorBox, marginTop: 6 }}>{rt.error}</div>}
                        {job && <div style={{ fontSize: 11, color: 'rgba(255,255,255,0.45)', marginTop: 6 }}>{job.log.slice(-1)[0]?.text}</div>}
                      </div>
                    );
                  })}
                </div>
                {d.gated_models.length > 0 && (
                  <div style={{ marginTop: 8, display: 'grid', gap: 4 }}>
                    {d.gated_models.map(m => (
                      <div key={m.name} style={{ fontSize: 11.5, color: 'rgba(255,255,255,0.5)', display: 'flex', gap: 6 }}>
                        <Lock size={11} style={{ marginTop: 2 }} /> <span><b>{m.name}</b> ({m.license}): {m.notes}</span>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            )}

            {d.tools.length > 0 && (
              <section>
                <div style={{ ...section, justifyContent: 'space-between' }}>
                  <span style={{ display: 'flex', gap: 6, alignItems: 'center' }}><FlaskConical size={13} /> Tools</span>
                  <button style={btn('ghost', !!jobFor('test', '*'))} disabled={!!jobFor('test', '*')} onClick={() => start(() => packsApi.test(d.id))}>
                    {jobFor('test', '*') ? <Loader2 size={12} className="spin" /> : <RefreshCw size={12} />} Test all
                  </button>
                </div>
                <div style={{ display: 'grid', gap: 6 }}>
                  {d.tools.map(t => <ToolRow key={t.id} tool={t} testing={!!jobFor('test', t.id)} onTest={() => start(() => packsApi.test(d.id, t.id))}
                    onTailor={() => setTailoring(t)} onRemoved={load} />)}
                </div>
              </section>
            )}

            {d.templates.length > 0 && (
              <section>
                <div style={section}><LayoutTemplate size={13} /> Templates</div>
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(230px, 1fr))', gap: 8 }}>
                  {d.templates.map(t => (
                    <button key={t.id} onClick={() => onUseTemplate(t.id)} style={{ ...box, textAlign: 'left', cursor: 'pointer', color: 'inherit', font: 'inherit' }}>
                      <div style={{ fontWeight: 700, fontSize: 12.5 }}>{t.name}</div>
                      <div style={{ fontSize: 11.5, color: 'rgba(255,255,255,0.55)', marginTop: 4 }}>{t.description}</div>
                    </button>
                  ))}
                </div>
              </section>
            )}

            {d.playbook && (
              <section>
                <button onClick={() => setShowPlaybook(v => !v)} style={{ ...section, background: 'none', border: 'none', cursor: 'pointer', color: 'inherit', padding: 0 }}>
                  {showPlaybook ? <ChevronDown size={13} /> : <ChevronRight size={13} />} Playbook (what Ask follows in this field)
                </button>
                {d.third_party && (
                  <label style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 11.5, color: 'rgba(255,255,255,0.6)', marginBottom: 6 }}>
                    <input type="checkbox" checked={d.playbook_enabled}
                      onChange={e => packsApi.setPlaybook(d.id, e.target.checked).then(() => load()).catch(err => setError((err as Error).message))} />
                    Let Ask follow this third-party playbook (read it first)
                  </label>
                )}
                {showPlaybook && <div style={box}><Markdown text={d.playbook} /></div>}
              </section>
            )}
          </div>
        )}
      </main>
      {tailoring && <TailorDialog tool={tailoring} onClose={() => setTailoring(null)} onInstalled={load} />}
    </div>
  );
}

const thirdParty: React.CSSProperties = { marginLeft: 6, fontSize: 9.5, fontWeight: 700, color: '#fbbf24', border: '1px solid #fbbf2455', borderRadius: 4, padding: '0 5px', verticalAlign: 'middle' };
const packBtn: React.CSSProperties = { textAlign: 'left', padding: 11, borderRadius: 10, background: 'rgba(255,255,255,0.03)', color: 'inherit', cursor: 'pointer', font: 'inherit', fontSize: 12.5 };
const section: React.CSSProperties = { display: 'flex', gap: 6, alignItems: 'center', fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'rgba(255,255,255,0.5)', marginBottom: 8 };
const box: React.CSSProperties = { padding: 12, borderRadius: 10, background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.06)' };
const rowBtn: React.CSSProperties = { width: '100%', display: 'flex', alignItems: 'center', gap: 8, padding: '9px 12px', background: 'none', border: 'none', color: '#e2e8f0', cursor: 'pointer', fontSize: 12.5 };
const label: React.CSSProperties = { fontSize: 10.5, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'rgba(255,255,255,0.4)', margin: '4px 0 2px' };
