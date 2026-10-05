/** Install a third-party pack from a GitHub link or a ZIP (services/packs/install.py). The pack is checked before
 *  anything is copied; its tools only ever run in the sandbox, and start untested until their runtime is built. */
import { useRef, useState } from 'react';
import { GitBranch, Loader2, Upload } from 'lucide-react';
import { btn, errorBox, input as inputStyle } from '../data-sources/styles';
import { packsApi, type Pack } from './packsApi';

export function AddPackPanel({ onInstalled }: { onInstalled: (p: Pack) => void }) {
  const [url, setUrl] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);

  const run = async (fn: () => Promise<Pack>) => {
    setBusy(true); setError(null);
    try { onInstalled(await fn()); setUrl(''); } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <div style={{ display: 'grid', gap: 8 }}>
      <div className="label-caps">Add a pack</div>
      <div style={{ display: 'flex', gap: 6 }}>
        <input name="addpack-https-github-com-owner" style={{ ...inputStyle, fontSize: 12 }} placeholder="https://github.com/owner/repo" value={url} disabled={busy}
          onChange={e => setUrl(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && url.trim()) run(() => packsApi.installGithub(url.trim())); }} />
        <button style={{ ...btn('ghost', busy || !url.trim()), width: 30, padding: 0, flexShrink: 0 }} disabled={busy || !url.trim()} aria-label="Install from GitHub" title="Install from GitHub"
          onClick={() => run(() => packsApi.installGithub(url.trim()))}>{busy ? <Loader2 size={12} className="spin" /> : <GitBranch size={12} />}</button>
      </div>
      <button style={btn('ghost', busy)} disabled={busy} onClick={() => file.current?.click()}><Upload size={12} /> Upload a ZIP</button>
      <input name="addpack-file" ref={file} type="file" accept=".zip,application/zip" hidden
        onChange={e => { const f = e.target.files?.[0]; e.target.value = ''; if (f) run(() => packsApi.installZip(f)); }} />
      <div style={{ fontSize: 12, color: 'var(--text-3)', lineHeight: 1.45 }}>
        The pack is checked before it is installed. Its tools run only in the sandbox and start untested until you build their runtime.
      </div>
      {error && <div style={{ ...errorBox, whiteSpace: 'pre-wrap', fontSize: 12 }}>{error}</div>}
    </div>
  );
}
