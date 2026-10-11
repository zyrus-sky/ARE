import { useState, useEffect, useCallback, useRef } from 'react';
import { AlertCircle, CheckCircle, GitBranch, Loader2, Package, RefreshCw, Trash2, Upload } from 'lucide-react';
import { PageHeader } from '../shell/PageHeader';
import { Segmented } from '../ui/Segmented';
import { btn, errorBox, input } from '../data-sources/styles';
import { API_BASE } from '../../lib/api';

interface PluginManifest {
  id: string;
  name: string;
  version: string;
  description: string;
  sector: string;
  icon: string;
  color: string;
  script_count: number;
  template_count: number;
  active: boolean;
  model?: {
    type: string;
    model_id: string;
    fine_tune_adapter?: string;
    pull_if_missing?: boolean;
  };
}

const API = API_BASE;                        // same origin: works through the dev proxy, the built app and a tunnel

export function PluginManager() {
  const [plugins, setPlugins] = useState<PluginManifest[]>([]);
  const [loading, setLoading] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [tab, setTab] = useState<'installed' | 'install'>('installed');
  const [githubUrl, setGithubUrl] = useState('');
  const [folderPath, setFolderPath] = useState('');
  const [feedback, setFeedback] = useState<{ type: 'ok' | 'err'; msg: string } | null>(null);
  const [selected, setSelected] = useState<PluginManifest | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);

  const loadPlugins = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch(`${API}/api/plugins/list`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setPlugins(data.plugins ?? []);
      setBackendOnline(true);
    } catch {
      setBackendOnline(false);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { loadPlugins(); }, [loadPlugins]);

  const showFeedback = (type: 'ok' | 'err', msg: string) => {
    setFeedback({ type, msg });
    setTimeout(() => setFeedback(null), 4000);
  };

  const handleZipUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setInstalling(true);
    try {
      const body = await file.arrayBuffer();
      const res = await fetch(`${API}/api/plugins/install/zip`, { method: 'POST', body });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail ?? 'Install failed');
      showFeedback('ok', `✓ Plugin "${data.plugin_id}" installed`);
      await loadPlugins();
      setTab('installed');
    } catch (err: any) {
      showFeedback('err', err.message);
    } finally {
      setInstalling(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleGitHubInstall = async () => {
    if (!githubUrl.startsWith('https://github.com/')) {
      showFeedback('err', 'Must be a https://github.com/ URL');
      return;
    }
    setInstalling(true);
    try {
      const res = await fetch(`${API}/api/plugins/install/github`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: githubUrl }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail ?? 'Install failed');
      showFeedback('ok', `✓ Plugin "${data.plugin_id}" installed from GitHub`);
      setGithubUrl('');
      await loadPlugins();
      setTab('installed');
    } catch (err: any) {
      showFeedback('err', err.message);
    } finally {
      setInstalling(false);
    }
  };

  const handleFolderInstall = async () => {
    if (!folderPath.trim()) {
      showFeedback('err', 'Enter the absolute path of a folder containing plugin.json');
      return;
    }
    setInstalling(true);
    try {
      const res = await fetch(`${API}/api/plugins/install/folder`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: folderPath.trim() }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail ?? 'Install failed');
      showFeedback('ok', `✓ Plugin "${data.plugin_id}" installed from folder`);
      setFolderPath('');
      await loadPlugins();
      setTab('installed');
    } catch (err: any) {
      showFeedback('err', err.message);
    } finally {
      setInstalling(false);
    }
  };

  const handleUninstall = async (pluginId: string) => {
    if (!confirm(`Uninstall plugin "${pluginId}"?`)) return;
    try {
      const res = await fetch(`${API}/api/plugins/${encodeURIComponent(pluginId)}`, { method: 'DELETE' });
      if (!res.ok) throw new Error('Uninstall failed');
      showFeedback('ok', `Removed "${pluginId}"`);
      setSelected(null);
      await loadPlugins();
    } catch (err: any) {
      showFeedback('err', err.message);
    }
  };

  return (
    <div style={{ width: '100%', height: '100%', display: 'flex', flexDirection: 'column', background: 'var(--bg)', color: 'var(--text)', overflow: 'hidden' }}>
      <PageHeader title="Plugins" context="Script libraries, node templates and model settings from plugin folders (plugin.json)"
        actions={<button onClick={loadPlugins} style={{ ...btn(), width: 28, padding: 0 }} title="Reload the list" aria-label="Reload the list">
          <RefreshCw size={13} className={loading ? 'spin' : ''} />
        </button>} />

      {backendOnline === false && (
        <div style={{ ...errorBox, borderRadius: 0, border: 'none', borderBottom: '1px solid var(--line-strong)', display: 'flex', alignItems: 'center', gap: 8, padding: '8px 20px' }}>
          <AlertCircle size={14} /> The backend is not running: start the ARE orchestrator to manage plugins.
        </div>
      )}

      {feedback && (
        <div role="status" style={{ position: 'fixed', bottom: 40, right: 24, zIndex: 900, padding: '8px 12px', borderRadius: 'var(--radius-control)', fontSize: 12.5,
                                    display: 'flex', alignItems: 'center', gap: 8, color: 'var(--text)', background: 'var(--surface)', boxShadow: 'var(--shadow-float)',
                                    border: `1px solid ${feedback.type === 'ok' ? 'var(--success)' : 'var(--danger)'}` }}>
          {feedback.type === 'ok' ? <CheckCircle size={13} color="var(--success)" /> : <AlertCircle size={13} color="var(--danger)" />}
          <span>{feedback.msg}</span>
        </div>
      )}

      <div style={{ flex: 1, display: 'flex', minHeight: 0 }}>
        <div style={{ width: 320, flexShrink: 0, borderRight: '1px solid var(--line-strong)', background: 'var(--surface)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
          <div style={{ padding: '10px 12px', borderBottom: '1px solid var(--line)' }}>
            <Segmented label="Plugins view" value={tab} onChange={setTab} options={[['installed', `Installed ${plugins.length}`], ['install', 'Install']]} />
          </div>

          {tab === 'installed' && (
            <div style={{ flex: 1, overflowY: 'auto' }}>
              {loading && <div style={muted}>Loading…</div>}
              {!loading && plugins.length === 0 && (
                <div style={{ ...muted, lineHeight: 1.6 }}>
                  No plugins installed. <button onClick={() => setTab('install')} style={linkBtn}>Install one</button> from a ZIP, a GitHub repository or a folder.
                </div>
              )}
              {plugins.map(p => {
                const on = selected?.id === p.id;
                return (
                  <button key={p.id} onClick={() => { setSelected(p); setConfirmRemove(false); }} aria-current={on || undefined}
                    style={{ display: 'block', width: '100%', textAlign: 'left', padding: '9px 12px 9px 10px', border: 'none', borderBottom: '1px solid var(--line)',
                             borderLeft: `2px solid ${on ? 'var(--accent)' : 'transparent'}`, background: on ? 'var(--accent-soft)' : 'transparent', color: 'inherit', cursor: 'pointer', font: 'inherit' }}>
                    <div style={{ fontSize: 13, fontWeight: on ? 600 : 500 }}>{p.name}</div>
                    <div className="num" style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 2 }}>{p.sector} · v{p.version} · {p.script_count} scripts · {p.template_count} templates</div>
                  </button>
                );
              })}
            </div>
          )}

          {tab === 'install' && (
            <div style={{ flex: 1, overflowY: 'auto', padding: 16, display: 'grid', gap: 20, alignContent: 'start' }}>
              <section>
                <h3 className="label-caps" style={{ marginBottom: 6 }}>From a ZIP file</h3>
                <div role="button" tabIndex={0}
                  onClick={() => fileInputRef.current?.click()}
                  onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileInputRef.current?.click(); } }}
                  onDragOver={e => e.preventDefault()}
                  onDrop={e => {
                    e.preventDefault();
                    const file = e.dataTransfer.files[0];
                    if (file) {
                      const dt = new DataTransfer(); dt.items.add(file);
                      if (fileInputRef.current) {
                        fileInputRef.current.files = dt.files;
                        fileInputRef.current.dispatchEvent(new Event('change', { bubbles: true }));
                      }
                    }
                  }}
                  style={{ border: '1px dashed var(--line-control)', borderRadius: 'var(--radius-panel)', padding: '18px 12px', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 6,
                           cursor: 'pointer', color: 'var(--text-2)', fontSize: 12.5, background: 'var(--surface-2)' }}>
                  {installing ? <Loader2 size={18} className="spin" color="var(--text-3)" /> : <Upload size={18} color="var(--text-3)" strokeWidth={1.75} />}
                  <span>{installing ? 'Installing…' : 'Drop a .zip here or click to choose'}</span>
                </div>
                <input name="pluginmanager-file" ref={fileInputRef} type="file" accept=".zip" style={{ display: 'none' }} onChange={handleZipUpload} />
              </section>

              <section>
                <h3 className="label-caps" style={{ marginBottom: 4 }}>From GitHub</h3>
                <p style={hint}>A public repository with <code>plugin.json</code> (default branch, or <code>…/tree/&lt;branch&gt;/&lt;folder&gt;</code>)</p>
                <div style={{ display: 'flex', gap: 6 }}>
                  <input name="pluginmanager-github-repository-url" value={githubUrl} onChange={e => setGithubUrl(e.target.value)} placeholder="https://github.com/user/are-plugin-xyz" aria-label="GitHub repository URL"
                    style={input} onKeyDown={e => e.key === 'Enter' && handleGitHubInstall()} />
                  <button onClick={handleGitHubInstall} style={btn('ghost', installing)} disabled={installing}>
                    {installing ? <Loader2 size={13} className="spin" /> : <GitBranch size={13} />} Install
                  </button>
                </div>
              </section>

              <section>
                <h3 className="label-caps" style={{ marginBottom: 4 }}>From a folder</h3>
                <p style={hint}>Absolute path of a folder on this computer with <code>plugin.json</code> at its top level</p>
                <div style={{ display: 'flex', gap: 6 }}>
                  <input name="pluginmanager-plugin-folder-path" value={folderPath} onChange={e => setFolderPath(e.target.value)} placeholder="D:\research\my-plugin" aria-label="Plugin folder path"
                    style={input} onKeyDown={e => e.key === 'Enter' && handleFolderInstall()} />
                  <button onClick={handleFolderInstall} style={btn('ghost', installing)} disabled={installing}>
                    {installing ? <Loader2 size={13} className="spin" /> : <Package size={13} />} Install
                  </button>
                </div>
              </section>

              <section>
                <h3 className="label-caps" style={{ marginBottom: 6 }}>Plugin layout</h3>
                <pre style={{ margin: 0, padding: 10, fontSize: 12, lineHeight: 1.6, color: 'var(--text-2)', background: 'var(--surface-2)', border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)' }}>{`your-plugin/
  plugin.json        manifest (required)
  script_library/    Python / R scripts
  templates/         *.are-template.json
  models/            model.yaml (optional)`}</pre>
              </section>
            </div>
          )}
        </div>

        {selected ? (
          <div style={{ flex: 1, minWidth: 0, overflowY: 'auto', padding: '20px 28px 32px' }}>
            <div style={{ maxWidth: 760, display: 'grid', gap: 20 }}>
              <div>
                <h2 className="serif" style={{ fontSize: 22, fontWeight: 600, lineHeight: 1.25 }}>{selected.name}</h2>
                <div className="num" style={{ fontSize: 12.5, color: 'var(--text-3)', marginTop: 2 }}>{selected.sector} · version {selected.version} · <code>{selected.id}</code></div>
                <p style={{ fontSize: 13.5, color: 'var(--text-2)', lineHeight: 1.55, margin: '8px 0 0', maxWidth: '76ch' }}>{selected.description}</p>
              </div>

              <dl style={{ display: 'grid', gridTemplateColumns: 'max-content 1fr', gap: '6px 20px', margin: 0, fontSize: 13 }}>
                <dt style={dt}>Scripts</dt><dd className="num" style={dd}>{selected.script_count}</dd>
                <dt style={dt}>Templates</dt><dd className="num" style={dd}>{selected.template_count}</dd>
                {selected.model && <>
                  <dt style={dt}>Model</dt><dd style={dd}><code>{selected.model.model_id}</code> <span style={{ color: 'var(--text-3)' }}>({selected.model.type})</span></dd>
                  {selected.model.fine_tune_adapter && <><dt style={dt}>Adapter</dt><dd style={dd}><code>{selected.model.fine_tune_adapter}</code></dd></>}
                </>}
              </dl>

              <div style={{ display: 'flex', gap: 8, alignItems: 'center', paddingTop: 16, borderTop: '1px solid var(--line)' }}>
                {confirmRemove ? <>
                  <span style={{ fontSize: 12.5, color: 'var(--danger)' }}>Remove {selected.name} and its files?</span>
                  <button style={btn('danger')} onClick={() => handleUninstall(selected.id)}><Trash2 size={13} /> Remove</button>
                  <button style={btn()} onClick={() => setConfirmRemove(false)}>Keep</button>
                </> : <button style={btn()} onClick={() => setConfirmRemove(true)}><Trash2 size={13} /> Uninstall</button>}
              </div>
            </div>
          </div>
        ) : (
          <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-3)', fontSize: 13 }}>
            {plugins.length ? 'Select a plugin to see what it adds' : 'Installed plugins appear here'}
          </div>
        )}
      </div>
    </div>
  );
}

const muted: React.CSSProperties = { padding: 16, color: 'var(--text-3)', fontSize: 12.5 };
const hint: React.CSSProperties = { fontSize: 12, color: 'var(--text-3)', margin: '0 0 8px', lineHeight: 1.45 };
const linkBtn: React.CSSProperties = { background: 'none', border: 'none', padding: 0, color: 'var(--accent)', cursor: 'pointer', font: 'inherit' };
const dt: React.CSSProperties = { color: 'var(--text-3)' };
const dd: React.CSSProperties = { margin: 0, color: 'var(--text)' };
