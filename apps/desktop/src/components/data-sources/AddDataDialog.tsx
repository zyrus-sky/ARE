import { useRef, useState } from 'react';
import { Database, FileUp, FolderOpen, Globe2, Link2, Loader2, Upload, X } from 'lucide-react';
import type { DatasetInfo } from '../../../../../packages/types/src/dataset';
import { datasets as api, type ImportRequest } from '../../lib/api';
import { ACCENT, BORDER, MUTED, btn, errorBox, input, label } from './styles';

type Tab = 'upload' | 'local' | 'url' | 'database';
const ACCEPT = '.csv,.tsv,.tab,.txt,.xlsx,.xlsm,.parquet,.pq,.json,.jsonl,.ndjson,.geojson';

interface Props {
  onClose: () => void;
  onImported: (added: DatasetInfo[]) => void;
}

/** Add data: upload files, import a local file or folder, a URL, or a database table/query. */
export function AddDataDialog({ onClose, onImported }: Props) {
  const [tab, setTab] = useState<Tab>('upload');
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [name, setName] = useState('');
  const [tags, setTags] = useState('');
  // upload
  const [files, setFiles] = useState<File[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  // local
  const [path, setPath] = useState('');
  const [isFolder, setIsFolder] = useState(false);
  const [sheets, setSheets] = useState<string[]>([]);
  const [sheet, setSheet] = useState('');
  // url
  const [url, setUrl] = useState('');
  // database
  const [database, setDatabase] = useState('');
  const [tables, setTables] = useState<string[]>([]);
  const [table, setTable] = useState('');
  const [useQuery, setUseQuery] = useState(false);
  const [sql, setSql] = useState('');

  const tagList = tags.split(',').map(t => t.trim()).filter(Boolean);

  const run = async (fn: () => Promise<{ datasets: DatasetInfo[]; errors: string[] }>) => {
    setBusy(true); setError(null); setWarnings([]);
    try {
      const res = await fn();
      if (res.errors.length) setWarnings(res.errors);
      if (res.datasets.length) {
        onImported(res.datasets);
        if (!res.errors.length) onClose();
      } else if (!res.errors.length) {
        setError('Nothing was imported.');
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false); setProgress(null);
    }
  };

  const inspectLocal = async () => {
    setError(null); setSheets([]); setTables([]);
    try {
      const r = await api.inspect({ path: path.trim() });
      if (r.tables) { setTab('database'); setDatabase(path.trim()); setTables(r.tables); setTable(r.tables[0] ?? ''); }
      setSheets(r.sheets ?? []);
      setSheet('');
    } catch (e) { setError((e as Error).message); }
  };

  const listTables = async () => {
    setError(null); setTables([]);
    try {
      const r = await api.inspect({ database: database.trim() });
      setTables(r.tables ?? []);
      setTable(r.tables?.[0] ?? '');
      if (!r.tables?.length) setError('No tables found.');
    } catch (e) { setError((e as Error).message); }
  };

  const submit = () => {
    if (tab === 'upload') {
      if (!files.length) return setError('Choose at least one file.');
      return run(() => api.upload(files, { name: files.length === 1 ? name || undefined : undefined, tags: tagList }, setProgress));
    }
    let req: ImportRequest;
    if (tab === 'local') {
      if (!path.trim()) return setError('Enter a file or folder path.');
      req = { kind: isFolder ? 'folder' : 'file', path: path.trim(), sheet: sheet || undefined, name: name || undefined, tags: tagList };
    } else if (tab === 'url') {
      if (!/^https?:\/\//i.test(url.trim())) return setError('Enter an http(s) URL.');
      req = { kind: 'url', url: url.trim(), name: name || undefined, tags: tagList };
    } else {
      if (!database.trim()) return setError('Enter a database file path or connection URL.');
      if (useQuery ? !sql.trim() : !table) return setError(useQuery ? 'Write a SELECT query.' : 'Choose a table.');
      req = { kind: 'database', database: database.trim(), table: useQuery ? undefined : table,
        query: useQuery ? sql.trim() : undefined, name: name || undefined, tags: tagList };
    }
    return run(() => api.importSource(req));
  };

  const TABS: { id: Tab; label: string; icon: typeof Upload }[] = [
    { id: 'upload', label: 'Upload', icon: Upload }, { id: 'local', label: 'Local file / folder', icon: FolderOpen },
    { id: 'url', label: 'URL', icon: Link2 }, { id: 'database', label: 'Database', icon: Database },
  ];

  return (
    <div style={{ position: 'fixed', inset: 0, zIndex: 1000, background: 'rgba(0,0,0,0.6)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
      onMouseDown={e => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div style={{ width: 560, maxWidth: '92vw', maxHeight: '88vh', overflow: 'auto', background: '#0b0f19', border: `1px solid ${BORDER}`, borderRadius: 12, padding: 20, color: '#fff' }}>
        <div style={{ display: 'flex', alignItems: 'center', marginBottom: 14 }}>
          <div style={{ fontSize: 15, fontWeight: 800 }}>Add data</div>
          <button onClick={onClose} disabled={busy} style={{ ...btn(), marginLeft: 'auto', padding: 5 }} aria-label="Close"><X size={14} /></button>
        </div>
        <div style={{ display: 'flex', gap: 6, marginBottom: 16, flexWrap: 'wrap' }}>
          {TABS.map(t => (
            <button key={t.id} onClick={() => { setTab(t.id); setError(null); }}
              style={{ ...btn(), ...(tab === t.id ? { background: `${ACCENT}22`, color: ACCENT, border: `1px solid ${ACCENT}66` } : {}) }}>
              <t.icon size={13} /> {t.label}
            </button>
          ))}
        </div>

        {tab === 'upload' && (
          <div
            onDragOver={e => { e.preventDefault(); setDragOver(true); }}
            onDragLeave={() => setDragOver(false)}
            onDrop={e => { e.preventDefault(); setDragOver(false); setFiles(Array.from(e.dataTransfer.files)); }}
            onClick={() => fileRef.current?.click()}
            style={{ border: `1.5px dashed ${dragOver ? ACCENT : 'rgba(255,255,255,0.15)'}`, borderRadius: 10, padding: 24, textAlign: 'center', cursor: 'pointer', background: dragOver ? `${ACCENT}0f` : 'transparent' }}>
            <FileUp size={26} color={ACCENT} />
            <div style={{ fontSize: 13, marginTop: 8 }}>{files.length ? files.map(f => f.name).join(', ') : 'Drop files here or click to choose'}</div>
            <div style={{ fontSize: 11, color: MUTED, marginTop: 4 }}>CSV, TSV, Excel, Parquet, JSON, JSONL, GeoJSON — several at once</div>
            <input ref={fileRef} type="file" multiple accept={ACCEPT} style={{ display: 'none' }} onChange={e => setFiles(Array.from(e.target.files ?? []))} />
          </div>
        )}

        {tab === 'local' && (
          <div style={{ display: 'grid', gap: 10 }}>
            <div>
              <span style={label}>{isFolder ? 'Folder path (every supported file becomes a dataset)' : 'File path'}</span>
              <div style={{ display: 'flex', gap: 6 }}>
                <input style={input} value={path} onChange={e => { setPath(e.target.value); setSheets([]); }} placeholder={isFolder ? 'D:\\data\\survey' : 'D:\\data\\results.xlsx'} />
                {!isFolder && <button style={btn()} onClick={inspectLocal} disabled={!path.trim()}>Inspect</button>}
              </div>
            </div>
            <label style={{ fontSize: 12, display: 'flex', gap: 6, alignItems: 'center', color: MUTED }}>
              <input type="checkbox" checked={isFolder} onChange={e => setIsFolder(e.target.checked)} /> This is a folder
            </label>
            {sheets.length > 0 && (
              <div>
                <span style={label}>Sheet</span>
                <select style={input} value={sheet} onChange={e => setSheet(e.target.value)}>
                  <option value="">All sheets (one dataset each)</option>
                  {sheets.map(s => <option key={s} value={s}>{s}</option>)}
                </select>
              </div>
            )}
            <div style={{ fontSize: 11, color: MUTED }}>The file is copied into ARE's store; <b>Refresh</b> re-reads it from this path later.</div>
          </div>
        )}

        {tab === 'url' && (
          <div>
            <span style={label}>URL of a CSV, Excel, Parquet, JSON or GeoJSON file</span>
            <input style={input} value={url} onChange={e => setUrl(e.target.value)} placeholder="https://example.org/data.csv" />
            <div style={{ fontSize: 11, color: MUTED, marginTop: 6, display: 'flex', gap: 5, alignItems: 'center' }}><Globe2 size={11} /> Downloaded once; Refresh downloads it again.</div>
          </div>
        )}

        {tab === 'database' && (
          <div style={{ display: 'grid', gap: 10 }}>
            <div>
              <span style={label}>SQLite / DuckDB file, or a SQLAlchemy URL (postgresql://user:pass@host/db)</span>
              <div style={{ display: 'flex', gap: 6 }}>
                <input style={input} value={database} onChange={e => { setDatabase(e.target.value); setTables([]); }} placeholder="D:\\data\\app.sqlite" />
                <button style={btn()} onClick={listTables} disabled={!database.trim()}>List tables</button>
              </div>
            </div>
            <label style={{ fontSize: 12, display: 'flex', gap: 6, alignItems: 'center', color: MUTED }}>
              <input type="checkbox" checked={useQuery} onChange={e => setUseQuery(e.target.checked)} /> Import the result of a SELECT query instead
            </label>
            {useQuery ? (
              <textarea style={{ ...input, minHeight: 80, fontFamily: 'monospace' }} value={sql} onChange={e => setSql(e.target.value)} placeholder="SELECT * FROM orders WHERE year = 2024" />
            ) : tables.length > 0 && (
              <div>
                <span style={label}>Table</span>
                <select style={input} value={table} onChange={e => setTable(e.target.value)}>
                  {tables.map(t => <option key={t} value={t}>{t}</option>)}
                </select>
              </div>
            )}
            <div style={{ fontSize: 11, color: MUTED }}>Databases are opened read-only. Passwords are not stored: refreshing asks for the connection again.</div>
          </div>
        )}

        {(tab !== 'local' || !isFolder) && (tab !== 'upload' || files.length <= 1) && (
          <div style={{ marginTop: 12 }}>
            <span style={label}>Name (optional)</span>
            <input style={input} value={name} onChange={e => setName(e.target.value)} placeholder="Defaults to the file or table name" />
          </div>
        )}
        <div style={{ marginTop: 10 }}>
          <span style={label}>Tags (comma-separated, optional)</span>
          <input style={input} value={tags} onChange={e => setTags(e.target.value)} placeholder="survey, 2024" />
        </div>

        {error && <div style={{ ...errorBox, marginTop: 12 }}>{error}</div>}
        {warnings.length > 0 && (
          <div style={{ ...errorBox, marginTop: 12, color: '#fcd34d', border: '1px solid rgba(252,211,77,0.3)', background: 'rgba(252,211,77,0.06)' }}>
            Some items were skipped:<ul style={{ margin: '4px 0 0 16px', padding: 0 }}>{warnings.map(w => <li key={w}>{w}</li>)}</ul>
          </div>
        )}
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 16 }}>
          {progress !== null && <span style={{ fontSize: 11, color: MUTED }}>Uploading {Math.round(progress * 100)}%</span>}
          <button onClick={onClose} disabled={busy} style={{ ...btn(), marginLeft: 'auto' }}>Cancel</button>
          <button onClick={submit} disabled={busy} style={btn('primary', busy)}>
            {busy && <Loader2 size={13} className="spin" />} Import
          </button>
        </div>
      </div>
    </div>
  );
}
