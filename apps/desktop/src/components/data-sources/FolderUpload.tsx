import { useState } from 'react';
import { FolderUp } from 'lucide-react';
import { flowApi } from '../flow/flowApi';
import { btn, errorBox } from './styles';

/** Upload a folder (or files) to ARE (/api/flow/uploads); the server path it returns is what a check or an object uses. */
export function FolderUpload({ label, value, onChange }: { label: string; value: { folder: string; files: number } | null; onChange: (v: { folder: string; files: number } | null) => void }) {
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pick = (folder: boolean) => {
    const el = document.createElement('input');
    el.type = 'file';
    el.multiple = true;
    if (folder) el.setAttribute('webkitdirectory', '');
    el.onchange = async () => {
      const files = Array.from(el.files ?? []);
      if (!files.length) return;
      setBusy(0); setError(null);
      try { const r = await flowApi.uploadFiles(files, setBusy); onChange({ folder: r.folder, files: r.files }); }
      catch (e) { setError((e as Error).message); }
      finally { setBusy(null); }
    };
    el.click();
  };
  return (
    <div style={{ display: 'grid', gap: 4 }}>
      <div style={{ fontSize: 12, fontWeight: 600 }}>{label}</div>
      <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
        <button style={btn()} onClick={() => pick(true)} disabled={busy !== null}><FolderUp size={12} /> Upload a folder…</button>
        <button style={btn('ghost')} onClick={() => pick(false)} disabled={busy !== null}>Upload files…</button>
        {busy !== null && <span className="num" style={{ fontSize: 12, color: 'var(--text-3)' }}>uploading {Math.round(busy * 100)}%</span>}
        {value && <span style={{ fontSize: 12, color: 'var(--success)' }}>{value.files} file{value.files === 1 ? '' : 's'} uploaded</span>}
        {value && <button style={{ ...btn('ghost'), height: 24 }} onClick={() => onChange(null)}>Clear</button>}
      </div>
      {error && <div style={errorBox}>{error}</div>}
    </div>
  );
}
