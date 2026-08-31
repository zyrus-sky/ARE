import { useState, useEffect, useCallback, useRef } from 'react';
import {
  Puzzle, Upload, GitBranch, Trash2, RefreshCw, CheckCircle,
  AlertCircle, Package, Code, Layers, Brain, ChevronRight,
  ArrowLeft, Plus, X, FileCode,
} from 'lucide-react';
import type { AppPage } from '../nav/AppNavRail';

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

interface PluginManagerProps {
  onNavigate: (page: AppPage) => void;
}

const API = 'http://localhost:8000';

export function PluginManager({ onNavigate }: PluginManagerProps) {
  const [plugins, setPlugins] = useState<PluginManifest[]>([]);
  const [loading, setLoading] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [tab, setTab] = useState<'installed' | 'install'>('installed');
  const [githubUrl, setGithubUrl] = useState('');
  const [folderPath, setFolderPath] = useState('');
  const [feedback, setFeedback] = useState<{ type: 'ok' | 'err'; msg: string } | null>(null);
  const [selected, setSelected] = useState<PluginManifest | null>(null);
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
    <div style={styles.root}>
      {/* Header */}
      <div style={styles.header}>
        <button onClick={() => onNavigate('bi_home')} style={styles.backBtn}>
          <ArrowLeft size={16} />
        </button>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div style={styles.iconBox}>
            <Puzzle size={18} color="#22d3ee" />
          </div>
          <div>
            <div style={styles.title}>Plugin Manager</div>
            <div style={styles.subtitle}>Extend ARE with domain-specific script packs, templates & models</div>
          </div>
        </div>
        <div style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
          <button onClick={loadPlugins} style={styles.ghostBtn} title="Refresh">
            <RefreshCw size={14} className={loading ? 'spin' : ''} />
          </button>
        </div>
      </div>

      {/* Backend offline banner */}
      {backendOnline === false && (
        <div style={styles.offlineBanner}>
          <AlertCircle size={14} /> Backend offline — start the ARE orchestrator to manage plugins
        </div>
      )}

      {/* Feedback toast */}
      {feedback && (
        <div style={{ ...styles.toast, background: feedback.type === 'ok' ? '#064e3b' : '#7f1d1d', border: `1px solid ${feedback.type === 'ok' ? '#059669' : '#dc2626'}` }}>
          {feedback.type === 'ok' ? <CheckCircle size={13} color="#34d399" /> : <AlertCircle size={13} color="#f87171" />}
          <span>{feedback.msg}</span>
        </div>
      )}

      <div style={styles.body}>
        {/* LEFT: list */}
        <div style={styles.list}>
          {/* Tabs */}
          <div style={styles.tabs}>
            <button style={styles.tab(tab === 'installed')} onClick={() => setTab('installed')}>
              <Package size={13} /> Installed ({plugins.length})
            </button>
            <button style={styles.tab(tab === 'install')} onClick={() => setTab('install')}>
              <Plus size={13} /> Install
            </button>
          </div>

          {tab === 'installed' && (
            <>
              {loading && <div style={styles.muted}>Loading…</div>}
              {!loading && plugins.length === 0 && (
                <div style={styles.emptyState}>
                  <Puzzle size={36} color="#22d3ee44" />
                  <p>No plugins installed yet</p>
                  <button onClick={() => setTab('install')} style={styles.cta}>
                    Install your first plugin
                  </button>
                </div>
              )}
              {plugins.map(p => (
                <button
                  key={p.id}
                  onClick={() => setSelected(p)}
                  style={styles.pluginCard(selected?.id === p.id, p.color ?? '#22d3ee')}
                >
                  <span style={{ fontSize: 22 }}>{p.icon ?? '🧩'}</span>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={styles.pluginName}>{p.name}</div>
                    <div style={styles.pluginMeta}>
                      {p.sector} · v{p.version}
                      <span style={{ ...styles.badge, background: `${p.color ?? '#22d3ee'}22`, color: p.color ?? '#22d3ee' }}>
                        {p.script_count} scripts
                      </span>
                    </div>
                  </div>
                  <ChevronRight size={14} color="rgba(255,255,255,0.3)" />
                </button>
              ))}
            </>
          )}

          {tab === 'install' && (
            <div style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 20 }}>
              {/* ZIP Upload */}
              <div style={styles.installSection}>
                <div style={styles.installLabel}><Upload size={14} /> Install from ZIP</div>
                <p style={styles.installHint}>Drag & drop or click to upload a plugin <code>.zip</code> file</p>
                <div
                  style={styles.dropZone}
                  onClick={() => fileInputRef.current?.click()}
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
                >
                  {installing ? <RefreshCw size={20} color="#22d3ee" /> : <Upload size={20} color="#22d3ee" />}
                  <span>{installing ? 'Installing…' : 'Click or drop .zip here'}</span>
                </div>
                <input ref={fileInputRef} type="file" accept=".zip" style={{ display: 'none' }} onChange={handleZipUpload} />
              </div>

              {/* GitHub URL */}
              <div style={styles.installSection}>
                <div style={styles.installLabel}><GitBranch size={14} /> Install from GitHub</div>
                <p style={styles.installHint}>Paste a public GitHub repo URL containing a <code>plugin.json</code> (default branch, or <code>…/tree/&lt;branch&gt;/&lt;folder&gt;</code>)</p>
                <div style={{ display: 'flex', gap: 8 }}>
                  <input
                    value={githubUrl}
                    onChange={e => setGithubUrl(e.target.value)}
                    placeholder="https://github.com/user/are-plugin-xyz"
                    style={styles.input}
                    onKeyDown={e => e.key === 'Enter' && handleGitHubInstall()}
                  />
                  <button onClick={handleGitHubInstall} style={styles.installBtn} disabled={installing}>
                    {installing ? <RefreshCw size={14} /> : 'Install'}
                  </button>
                </div>
              </div>

              {/* Local folder */}
              <div style={styles.installSection}>
                <div style={styles.installLabel}><Package size={14} /> Install from folder</div>
                <p style={styles.installHint}>Absolute path of a folder on this machine with <code>plugin.json</code> at its top level</p>
                <div style={{ display: 'flex', gap: 8 }}>
                  <input
                    value={folderPath}
                    onChange={e => setFolderPath(e.target.value)}
                    placeholder="D:\research\my-plugin"
                    style={styles.input}
                    onKeyDown={e => e.key === 'Enter' && handleFolderInstall()}
                  />
                  <button onClick={handleFolderInstall} style={styles.installBtn} disabled={installing}>
                    {installing ? <RefreshCw size={14} /> : 'Install'}
                  </button>
                </div>
              </div>

              {/* Plugin spec */}
              <div style={styles.specBox}>
                <div style={styles.specTitle}>Plugin Structure</div>
                <pre style={styles.specCode}>{`your-plugin/
  plugin.json        ← manifest (required)
  script_library/    ← Python / R scripts
    *.py, *.R
  templates/         ← node graph templates
    *.are-template.json
  models/            ← model config (optional)
    model.yaml`}</pre>
              </div>
            </div>
          )}
        </div>

        {/* RIGHT: detail panel */}
        {selected ? (
          <div style={styles.detail}>
            <div style={styles.detailHeader}>
              <span style={{ fontSize: 36 }}>{selected.icon ?? '🧩'}</span>
              <div>
                <div style={{ fontSize: 18, fontWeight: 700, color: '#f1f5f9' }}>{selected.name}</div>
                <div style={{ fontSize: 12, color: 'rgba(255,255,255,0.4)' }}>v{selected.version} · {selected.sector}</div>
              </div>
              <button onClick={() => setSelected(null)} style={{ ...styles.ghostBtn, marginLeft: 'auto' }}>
                <X size={14} />
              </button>
            </div>

            <p style={styles.detailDesc}>{selected.description}</p>

            <div style={styles.statRow}>
              <div style={styles.stat}>
                <Code size={16} color="#22d3ee" />
                <div>
                  <div style={styles.statVal}>{selected.script_count}</div>
                  <div style={styles.statLbl}>Scripts</div>
                </div>
              </div>
              <div style={styles.stat}>
                <Layers size={16} color="#a78bfa" />
                <div>
                  <div style={styles.statVal}>{selected.template_count}</div>
                  <div style={styles.statLbl}>Templates</div>
                </div>
              </div>
              {selected.model && (
                <div style={styles.stat}>
                  <Brain size={16} color="#34d399" />
                  <div>
                    <div style={styles.statVal}>{selected.model.model_id}</div>
                    <div style={styles.statLbl}>Model</div>
                  </div>
                </div>
              )}
            </div>

            {selected.model && (
              <div style={styles.modelCard}>
                <div style={styles.modelTitle}><Brain size={13} color="#34d399" /> Fine-Tuned Model</div>
                <div style={styles.modelRow}><span style={styles.modelKey}>Engine</span> <span style={styles.modelVal}>{selected.model.type}</span></div>
                <div style={styles.modelRow}><span style={styles.modelKey}>Model</span> <span style={styles.modelVal}>{selected.model.model_id}</span></div>
                {selected.model.fine_tune_adapter && (
                  <div style={styles.modelRow}><span style={styles.modelKey}>Adapter</span> <span style={styles.modelVal}>{selected.model.fine_tune_adapter}</span></div>
                )}
                <button style={styles.pullBtn}>
                  <FileCode size={12} /> Pull Model
                </button>
              </div>
            )}

            <div style={styles.detailActions}>
              <button
                style={{ ...styles.dangerBtn }}
                onClick={() => handleUninstall(selected.id)}
              >
                <Trash2 size={13} /> Uninstall
              </button>
            </div>
          </div>
        ) : (
          <div style={styles.emptyDetail}>
            <Puzzle size={48} color="#22d3ee22" />
            <p style={{ color: 'rgba(255,255,255,0.25)', fontSize: 13 }}>Select a plugin to see details</p>
          </div>
        )}
      </div>
    </div>
  );
}

// ─── Styles ──────────────────────────────────────────────────────────────────

const styles = {
  root: {
    width: '100%', height: '100%', display: 'flex', flexDirection: 'column' as const,
    background: '#080810', color: '#f1f5f9', fontFamily: "'Inter', sans-serif", overflow: 'hidden',
  },
  header: {
    padding: '16px 20px', borderBottom: '1px solid rgba(255,255,255,0.07)',
    display: 'flex', alignItems: 'center', gap: 12, background: 'rgba(8,8,24,0.8)',
    backdropFilter: 'blur(20px)',
  },
  backBtn: {
    background: 'rgba(255,255,255,0.06)', border: '1px solid rgba(255,255,255,0.1)',
    color: 'rgba(255,255,255,0.6)', borderRadius: 8, padding: '6px 8px',
    cursor: 'pointer', display: 'flex', alignItems: 'center',
  },
  iconBox: {
    width: 36, height: 36, borderRadius: 10, background: 'rgba(34,211,238,0.12)',
    border: '1px solid rgba(34,211,238,0.25)', display: 'flex', alignItems: 'center', justifyContent: 'center',
  },
  title: { fontSize: 16, fontWeight: 700, color: '#f1f5f9' },
  subtitle: { fontSize: 11, color: 'rgba(255,255,255,0.35)', marginTop: 2 },
  ghostBtn: {
    background: 'rgba(255,255,255,0.06)', border: '1px solid rgba(255,255,255,0.1)',
    color: 'rgba(255,255,255,0.5)', borderRadius: 8, padding: '6px 8px',
    cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 4,
  },
  offlineBanner: {
    padding: '10px 20px', background: 'rgba(127,29,29,0.5)', borderBottom: '1px solid #dc2626',
    fontSize: 12, color: '#fca5a5', display: 'flex', alignItems: 'center', gap: 8,
  },
  toast: {
    position: 'fixed' as const, bottom: 24, right: 24, zIndex: 9999,
    padding: '10px 16px', borderRadius: 10, border: '1px solid',
    fontSize: 13, display: 'flex', alignItems: 'center', gap: 8, color: '#f1f5f9',
    backdropFilter: 'blur(10px)',
  },
  body: { flex: 1, display: 'flex', overflow: 'hidden' },
  list: {
    width: 320, flexShrink: 0, borderRight: '1px solid rgba(255,255,255,0.06)',
    display: 'flex', flexDirection: 'column' as const, overflow: 'hidden',
  },
  tabs: {
    display: 'flex', padding: '8px 12px', gap: 6, borderBottom: '1px solid rgba(255,255,255,0.06)',
  },
  tab: (active: boolean): React.CSSProperties => ({
    flex: 1, padding: '7px 0', fontSize: 11, fontWeight: 600, cursor: 'pointer',
    border: active ? '1px solid rgba(34,211,238,0.35)' : '1px solid rgba(255,255,255,0.08)',
    borderRadius: 8, background: active ? 'rgba(34,211,238,0.1)' : 'transparent',
    color: active ? '#22d3ee' : 'rgba(255,255,255,0.4)',
    display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 5,
    transition: 'all 150ms',
  }),
  muted: { padding: 16, color: 'rgba(255,255,255,0.3)', fontSize: 12 },
  emptyState: {
    display: 'flex', flexDirection: 'column' as const, alignItems: 'center',
    justifyContent: 'center', gap: 12, padding: 40, color: 'rgba(255,255,255,0.4)', fontSize: 13,
  },
  cta: {
    padding: '8px 16px', background: 'rgba(34,211,238,0.15)', border: '1px solid rgba(34,211,238,0.35)',
    color: '#22d3ee', borderRadius: 8, cursor: 'pointer', fontSize: 12, fontWeight: 600,
  },
  pluginCard: (active: boolean, color: string): React.CSSProperties => ({
    display: 'flex', alignItems: 'center', gap: 10, padding: '10px 12px', margin: '4px 8px',
    background: active ? `${color}15` : 'transparent', borderRadius: 10,
    border: `1px solid ${active ? `${color}40` : 'transparent'}`,
    cursor: 'pointer', textAlign: 'left' as const, transition: 'all 150ms',
    width: 'calc(100% - 16px)',
  }),
  pluginName: { fontSize: 13, fontWeight: 600, color: '#f1f5f9', marginBottom: 3 },
  pluginMeta: { fontSize: 11, color: 'rgba(255,255,255,0.4)', display: 'flex', alignItems: 'center', gap: 6 },
  badge: { padding: '1px 6px', borderRadius: 4, fontSize: 10, fontWeight: 600 },
  installSection: {
    background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)',
    borderRadius: 10, padding: 14,
  },
  installLabel: {
    fontSize: 12, fontWeight: 700, color: '#f1f5f9', marginBottom: 4,
    display: 'flex', alignItems: 'center', gap: 6,
  },
  installHint: { fontSize: 11, color: 'rgba(255,255,255,0.35)', margin: '0 0 10px 0' },
  dropZone: {
    border: '2px dashed rgba(34,211,238,0.3)', borderRadius: 10, padding: '24px 16px',
    display: 'flex', flexDirection: 'column' as const, alignItems: 'center', gap: 8,
    cursor: 'pointer', color: 'rgba(255,255,255,0.4)', fontSize: 12,
    transition: 'all 150ms',
    background: 'rgba(34,211,238,0.03)',
  },
  input: {
    flex: 1, padding: '8px 10px', background: 'rgba(255,255,255,0.05)',
    border: '1px solid rgba(255,255,255,0.12)', borderRadius: 8, color: '#f1f5f9',
    fontSize: 12, outline: 'none',
  },
  installBtn: {
    padding: '8px 14px', background: 'rgba(34,211,238,0.15)', border: '1px solid rgba(34,211,238,0.35)',
    color: '#22d3ee', borderRadius: 8, cursor: 'pointer', fontSize: 12, fontWeight: 600,
    display: 'flex', alignItems: 'center', gap: 4,
  },
  specBox: {
    background: 'rgba(255,255,255,0.02)', border: '1px solid rgba(255,255,255,0.06)',
    borderRadius: 10, padding: 12,
  },
  specTitle: { fontSize: 11, fontWeight: 700, color: 'rgba(255,255,255,0.4)', marginBottom: 8 },
  specCode: {
    margin: 0, fontFamily: "'JetBrains Mono', 'Fira Code', monospace",
    fontSize: 11, color: '#94a3b8', lineHeight: 1.7,
  },
  detail: {
    flex: 1, padding: 24, overflowY: 'auto' as const, display: 'flex',
    flexDirection: 'column' as const, gap: 20,
  },
  detailHeader: { display: 'flex', alignItems: 'flex-start', gap: 16 },
  detailDesc: { fontSize: 13, color: 'rgba(255,255,255,0.5)', lineHeight: 1.6, margin: 0 },
  statRow: {
    display: 'flex', gap: 12,
  },
  stat: {
    flex: 1, background: 'rgba(255,255,255,0.04)', border: '1px solid rgba(255,255,255,0.08)',
    borderRadius: 10, padding: '12px 14px', display: 'flex', alignItems: 'center', gap: 10,
  },
  statVal: { fontSize: 20, fontWeight: 800, color: '#f1f5f9' },
  statLbl: { fontSize: 10, color: 'rgba(255,255,255,0.35)', marginTop: 2 },
  modelCard: {
    background: 'rgba(52,211,153,0.05)', border: '1px solid rgba(52,211,153,0.2)',
    borderRadius: 10, padding: 14, display: 'flex', flexDirection: 'column' as const, gap: 8,
  },
  modelTitle: { fontSize: 12, fontWeight: 700, color: '#34d399', display: 'flex', alignItems: 'center', gap: 6 },
  modelRow: { display: 'flex', justifyContent: 'space-between', fontSize: 12 },
  modelKey: { color: 'rgba(255,255,255,0.4)' },
  modelVal: { color: '#f1f5f9', fontFamily: 'monospace' },
  pullBtn: {
    alignSelf: 'flex-start' as const, padding: '6px 12px',
    background: 'rgba(52,211,153,0.15)', border: '1px solid rgba(52,211,153,0.35)',
    color: '#34d399', borderRadius: 8, cursor: 'pointer', fontSize: 11, fontWeight: 600,
    display: 'flex', alignItems: 'center', gap: 4, marginTop: 4,
  },
  detailActions: { display: 'flex', gap: 10, marginTop: 'auto' as const, paddingTop: 20, borderTop: '1px solid rgba(255,255,255,0.06)' },
  dangerBtn: {
    padding: '8px 14px', background: 'rgba(239,68,68,0.1)', border: '1px solid rgba(239,68,68,0.3)',
    color: '#f87171', borderRadius: 8, cursor: 'pointer', fontSize: 12, fontWeight: 600,
    display: 'flex', alignItems: 'center', gap: 6,
  },
  emptyDetail: {
    flex: 1, display: 'flex', flexDirection: 'column' as const,
    alignItems: 'center', justifyContent: 'center', gap: 12,
  },
};
