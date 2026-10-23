/**
 * Shared blocks (/api/registry; implementation_plan.md §22.2, decision D6): publish a block as a signed bundle for
 * your index repository, read an index, and install from it. An install rebuilds the image from the pinned commit and
 * verifies the block here; the publisher's trust level is never copied.
 */
import { useCallback, useEffect, useState } from 'react';
import { Copy, Download, KeyRound, Loader2, Share2, Trash2 } from 'lucide-react';
import { API_BASE, api } from '../../lib/api';
import { btn, errorBox, input } from '../data-sources/styles';
import { Dialog } from '../ui/Dialog';
import { Stepper, type Step } from '../ui/Stepper';

interface Entry {
  block_id: string; name: string; version: string; repo: string | null; commit: string | null; trust_at_publish: string | null;
  inputs: string[]; outputs: string[]; publisher: string; signed_by: string | null; installed_version: string | null;
}
interface InstallJob { id: string; block_id: string; status: 'running' | 'done' | 'failed'; error: string | null; trust: string | null; notes: string[]; stages: Step[] }
interface TrustedKey { key_id: string; name: string; public_key: string }
interface Published { bundle_name: string; entry: Entry & { bundle: string }; public_key: string; index_name: string }

const INDEX_KEY = 'are.registry.index';
const json = (b: unknown) => ({ method: 'POST', body: JSON.stringify(b) });
const registryApi = {
  key: () => api<{ key_id: string; public_key: string }>('/api/registry/key'),
  trusted: () => api<TrustedKey[]>('/api/registry/trusted'),
  trust: (name: string, publicKey: string) => api<TrustedKey>('/api/registry/trusted', json({ name, public_key: publicKey })),
  untrust: (id: string) => api<{ deleted: string }>(`/api/registry/trusted/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  publish: (blockId: string, index?: string) => api<Published>(`/api/registry/publish/${encodeURIComponent(blockId)}`, json({ index: index || null })),
  index: (where: string) => api<{ blocks: Entry[] }>(`/api/registry/index?where=${encodeURIComponent(where)}`),
  install: (where: string, blockId: string) => api<InstallJob>('/api/registry/install', json({ where, block_id: blockId })),
  job: (id: string) => api<InstallJob>(`/api/registry/installs/${encodeURIComponent(id)}`),
  outbox: (name: string) => `${API_BASE}/api/registry/outbox/${encodeURIComponent(name)}`,
};

const savedIndex = () => { try { return localStorage.getItem(INDEX_KEY) ?? ''; } catch { return ''; } };
const muted: React.CSSProperties = { fontSize: 12, color: 'var(--text-3)' };
const section: React.CSSProperties = { fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--text-3)', margin: '14px 0 6px' };

export function PublishDialog({ blockId, name, onClose }: { blockId: string; name: string; onClose: () => void }) {
  const [index, setIndex] = useState(savedIndex);
  const [out, setOut] = useState<Published | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const go = async () => {
    setBusy(true); setError(null);
    try { setOut(await registryApi.publish(blockId, index.trim())); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <Dialog title={`Publish ${name}`} context="A signed bundle and an index entry for your index repository; nothing is uploaded from here." width={600} onClose={onClose} busy={busy}
      footer={<>
        <button style={btn('ghost', busy)} disabled={busy} onClick={onClose}>{out ? 'Close' : 'Cancel'}</button>
        {!out && <button style={btn('primary', busy)} disabled={busy} onClick={go}>{busy ? <Loader2 size={13} className="spin" /> : <Share2 size={13} />} Make the bundle</button>}
      </>}>
      {!out ? (
        <div style={{ display: 'grid', gap: 8 }}>
          <label style={{ display: 'grid', gap: 4, fontSize: 12, fontWeight: 600 }}>
            Your index (optional)
            <input name="publish-index" style={input} value={index} onChange={e => setIndex(e.target.value)} placeholder="https://raw.githubusercontent.com/you/are-blocks/main/index.json" />
          </label>
          <div style={muted}>With your current index, the new index.json keeps its other blocks. Without one, it lists this block only.</div>
          {error && <div style={errorBox}>{error}</div>}
        </div>
      ) : (
        <div style={{ display: 'grid', gap: 10, fontSize: 12.5 }}>
          <div>Signed with your key <code>{out.entry.publisher}</code>. In your index repository (for example github.com/you/are-blocks):</div>
          <ol style={{ margin: 0, paddingLeft: 18, display: 'grid', gap: 6 }}>
            <li>put <a href={registryApi.outbox(out.bundle_name)} download style={{ color: 'var(--accent)' }}><Download size={11} /> {out.bundle_name}</a> in <code>bundles/</code>;</li>
            <li>replace <code>index.json</code> with <a href={registryApi.outbox(out.index_name)} download style={{ color: 'var(--accent)' }}><Download size={11} /> this index.json</a>;</li>
            <li>open a pull request and merge it. Others install from the raw URL of index.json, after trusting your public key.</li>
          </ol>
          <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
            <span style={muted}>Your public key</span>
            <code style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{out.public_key}</code>
            <button style={{ ...btn('ghost'), height: 24 }} onClick={() => navigator.clipboard?.writeText(out.public_key)} title="Copy"><Copy size={12} /></button>
          </div>
        </div>
      )}
    </Dialog>
  );
}

export function SharedBlocks({ onInstalled }: { onInstalled: () => void }) {
  const [where, setWhere] = useState(savedIndex);
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [jobs, setJobs] = useState<Record<string, InstallJob>>({});
  const [keys, setKeys] = useState<TrustedKey[]>([]);
  const [mine, setMine] = useState<{ key_id: string; public_key: string } | null>(null);
  const [newKey, setNewKey] = useState({ name: '', key: '' });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadKeys = useCallback(() => {
    registryApi.trusted().then(setKeys).catch(() => undefined);
    registryApi.key().then(setMine).catch(() => undefined);
  }, []);
  useEffect(() => { loadKeys(); }, [loadKeys]);

  const load = async () => {
    setBusy(true); setError(null);
    try {
      setEntries((await registryApi.index(where.trim())).blocks);
      try { localStorage.setItem(INDEX_KEY, where.trim()); } catch { /* private window: not remembered */ }
    } catch (e) { setError((e as Error).message); setEntries(null); } finally { setBusy(false); }
  };
  const running = Object.values(jobs).some(j => j.status === 'running');
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => {
      Object.values(jobs).filter(j => j.status === 'running').forEach(j => registryApi.job(j.id).then(n => {
        setJobs(m => ({ ...m, [n.block_id]: n }));
        if (n.status !== 'running') onInstalled();
      }).catch(() => undefined));
    }, 2000);
    return () => clearInterval(t);
  }, [running, jobs, onInstalled]);

  return (
    <div style={{ display: 'grid', gap: 6, maxWidth: 900 }}>
      <div style={section}>Shared blocks</div>
      <div style={{ display: 'flex', gap: 6 }}>
        <input name="shared-index" style={input} value={where} onChange={e => setWhere(e.target.value)} placeholder="Index URL (https://raw.githubusercontent.com/…/index.json) or a file path" aria-label="Index" />
        <button style={btn('ghost', busy || !where.trim())} disabled={busy || !where.trim()} onClick={load}>{busy && <Loader2 size={12} className="spin" />} Load</button>
      </div>
      {error && <div style={errorBox}>{error}</div>}
      {entries?.length === 0 && <div style={muted}>The index lists no blocks.</div>}
      {entries?.map(e => {
        const job = jobs[e.block_id];
        return (
          <div key={e.block_id} style={{ border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)', padding: '8px 10px', display: 'grid', gap: 4 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span style={{ fontWeight: 600, fontSize: 12.5, flex: 1 }}>{e.name}</span>
              <span style={{ fontSize: 11.5, color: e.signed_by ? 'var(--success)' : 'var(--warning)' }}>{e.signed_by ? `signed by ${e.signed_by}` : `unknown key ${e.publisher}`}</span>
              <button style={btn('ghost', !e.signed_by || job?.status === 'running')} disabled={!e.signed_by || job?.status === 'running'}
                title={e.signed_by ? 'Rebuild from the pinned commit and verify here' : 'Trust the publisher\'s key first'}
                onClick={() => registryApi.install(where.trim(), e.block_id).then(j => setJobs(m => ({ ...m, [e.block_id]: j }))).catch(err => setError((err as Error).message))}>
                {e.installed_version === e.version ? 'Install again' : e.installed_version ? 'Update' : 'Install'}
              </button>
            </div>
            <div style={muted}>{e.version} · {e.inputs.join(', ')} → {e.outputs.join(', ')} · {e.repo?.replace('https://github.com/', '')} @ {e.commit?.slice(0, 7)}{e.installed_version ? ` · installed: ${e.installed_version}` : ''}</div>
            {job && job.status === 'running' && <Stepper steps={job.stages} />}
            {job && job.status === 'done' && <div style={{ fontSize: 12, color: 'var(--success)' }}>Installed; verified here as {job.trust}.{job.notes.length ? ` ${job.notes.join('; ')}` : ''}</div>}
            {job && job.status === 'failed' && <div style={errorBox}>{job.error}</div>}
          </div>
        );
      })}

      <div style={section}>Keys you trust</div>
      {keys.map(k => (
        <div key={k.key_id} style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 12.5 }}>
          <KeyRound size={12} color="var(--text-3)" /><span style={{ flex: 1 }}>{k.name}</span><code style={muted}>{k.key_id}</code>
          {k.key_id !== mine?.key_id && <button style={{ ...btn('ghost'), height: 22, width: 22, padding: 0 }} aria-label={`Stop trusting ${k.name}`} onClick={() => registryApi.untrust(k.key_id).then(loadKeys)}><Trash2 size={11} /></button>}
        </div>
      ))}
      <div style={{ display: 'grid', gridTemplateColumns: '160px 1fr auto', gap: 6 }}>
        <input name="trust-name" style={input} value={newKey.name} onChange={e => setNewKey(k => ({ ...k, name: e.target.value }))} placeholder="whose key" />
        <input name="trust-key" style={input} value={newKey.key} onChange={e => setNewKey(k => ({ ...k, key: e.target.value }))} placeholder="their public key (base64)" />
        <button style={btn('ghost', !newKey.name.trim() || !newKey.key.trim())} disabled={!newKey.name.trim() || !newKey.key.trim()}
          onClick={() => registryApi.trust(newKey.name, newKey.key).then(() => { setNewKey({ name: '', key: '' }); loadKeys(); }).catch(e => setError((e as Error).message))}>Trust</button>
      </div>
      {mine && (
        <div style={{ ...muted, display: 'flex', gap: 6, alignItems: 'center' }}>
          Your public key <code style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: 380 }}>{mine.public_key}</code>
          <button style={{ ...btn('ghost'), height: 22 }} onClick={() => navigator.clipboard?.writeText(mine.public_key)} title="Copy"><Copy size={11} /></button>
        </div>
      )}
    </div>
  );
}
