import { useRef, useState } from 'react';
import { FileUp, Globe2, Loader2 } from 'lucide-react';
import type { DatasetInfo } from '../../../../../packages/types/src/dataset';
import { datasets as api, type ImportRequest } from '../../lib/api';
import { Dialog } from '../ui/Dialog';
import { Segmented } from '../ui/Segmented';
import { ACCENT, MUTED, btn, errorBox, input, label } from './styles';

type Tab = 'upload' | 'local' | 'url' | 'database';
const ACCEPT = '.csv,.tsv,.tab,.txt,.xlsx,.xlsm,.parquet,.pq,.json,.jsonl,.ndjson,.geojson,.sqlite,.sqlite3,.db,.duckdb';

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

  const TABS: [Tab, string][] = [['upload', 'Upload'], ['local', 'Local file or folder'], ['url', 'URL'], ['database', 'Database']];

  return (
    <Dialog title="Add data" onClose={onClose} busy={busy} width={580}
      footer={<>
        {progress !== null && <span className="num" style={{ fontSize: 12, color: MUTED, marginRight: 'auto' }}>Uploading {Math.round(progress * 100)}%</span>}
        <button onClick={onClose} disabled={busy} style={btn()}>Cancel</button>
        <button onClick={submit} disabled={busy} style={btn('primary', busy)}>
          {busy && <Loader2 size={13} className="spin" />} Import
        </button>
      </>}>
        <div style={{ marginBottom: 16 }}>
          <Segmented label="Source" value={tab} options={TABS} onChange={t => { setTab(t); setError(null); }} />
        </div>

        {tab === 'upload' && (
          <div
            onDragOver={e => { e.preventDefault(); setDragOver(true); }}
            onDragLeave={() => setDragOver(false)}
            onDrop={e => { e.preventDefault(); setDragOver(false); setFiles(Array.from(e.dataTransfer.files)); }}
            onClick={() => fileRef.current?.click()}
            role="button" tabIndex={0} onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileRef.current?.click(); } }}
            style={{ border: `1px dashed ${dragOver ? ACCENT : 'var(--line-control)'}`, borderRadius: 'var(--radius-panel)', padding: 24, textAlign: 'center', cursor: 'pointer', background: dragOver ? 'var(--accent-soft)' : 'var(--surface-2)' }}>
            <FileUp size={22} color="var(--text-3)" strokeWidth={1.75} style={{ margin: "0 auto" }} />
            <div style={{ fontSize: 13, marginTop: 8 }}>{files.length ? files.map(f => f.name).join(', ') : 'Drop files here or click to choose'}</div>
            <div style={{ fontSize: 12, color: MUTED, marginTop: 4 }}>CSV, TSV, Excel, Parquet, JSON, JSONL, GeoJSON, SQLite, DuckDB (each table becomes a dataset) — several at once</div>
            <input name="adddata-file" ref={fileRef} type="file" multiple accept={ACCEPT} style={{ display: 'none' }} onChange={e => setFiles(Array.from(e.target.files ?? []))} />
          </div>
        )}

        {tab === 'local' && (
          <div style={{ display: 'grid', gap: 10 }}>
            <div>
              <span style={label}>{isFolder ? 'Folder path (every supported file becomes a dataset)' : 'File path'}</span>
              <div style={{ display: 'flex', gap: 6 }}>
                <input name="adddata-path" style={input} value={path} onChange={e => { setPath(e.target.value); setSheets([]); }} placeholder={isFolder ? 'D:\\data\\survey' : 'D:\\data\\results.xlsx'} />
                {!isFolder && <button style={btn()} onClick={inspectLocal} disabled={!path.trim()}>Inspect</button>}
              </div>
            </div>
            <label style={{ fontSize: 12, display: 'flex', gap: 6, alignItems: 'center', color: MUTED }}>
              <input name="adddata-isfolder" type="checkbox" checked={isFolder} onChange={e => setIsFolder(e.target.checked)} /> This is a folder
            </label>
            {sheets.length > 0 && (
              <div>
                <span style={label}>Sheet</span>
                <select name="adddata-sheet" style={input} value={sheet} onChange={e => setSheet(e.target.value)}>
                  <option value="">All sheets (one dataset each)</option>
                  {sheets.map(s => <option key={s} value={s}>{s}</option>)}
                </select>
              </div>
            )}
            <div style={{ fontSize: 12, color: MUTED }}>The file is copied into ARE's store; <b>Refresh</b> re-reads it from this path later.</div>
          </div>
        )}

        {tab === 'url' && (
          <div>
            <span style={label}>URL of a CSV, Excel, Parquet, JSON or GeoJSON file</span>
            <input name="adddata-https-example-org-data" style={input} value={url} onChange={e => setUrl(e.target.value)} placeholder="https://example.org/data.csv" />
            <div style={{ fontSize: 12, color: MUTED, marginTop: 6, display: 'flex', gap: 5, alignItems: 'center' }}><Globe2 size={11} /> Downloaded once; Refresh downloads it again.</div>
          </div>
        )}

        {tab === 'database' && (
          <div style={{ display: 'grid', gap: 10 }}>
            <div>
              <span style={label}>SQLite / DuckDB file, or a SQLAlchemy URL (postgresql://user:pass@host/db)</span>
              <div style={{ display: 'flex', gap: 6 }}>
                <input name="adddata-d-data-app-sqlite" style={input} value={database} onChange={e => { setDatabase(e.target.value); setTables([]); }} placeholder="D:\\data\\app.sqlite" />
                <button style={btn()} onClick={listTables} disabled={!database.trim()}>List tables</button>
              </div>
            </div>
            <label style={{ fontSize: 12, display: 'flex', gap: 6, alignItems: 'center', color: MUTED }}>
              <input name="adddata-usequery" type="checkbox" checked={useQuery} onChange={e => setUseQuery(e.target.checked)} /> Import the result of a SELECT query instead
            </label>
            {useQuery ? (
              <textarea name="adddata-select-from-orders-where" style={{ ...input, minHeight: 80, fontFamily: '"IBM Plex Mono", Consolas, monospace', fontSize: 12.5, height: 'auto', padding: '6px 8px', resize: 'vertical' }} value={sql} onChange={e => setSql(e.target.value)} placeholder="SELECT * FROM orders WHERE year = 2024" />
            ) : tables.length > 0 && (
              <div>
                <span style={label}>Table</span>
                <select name="adddata-table" style={input} value={table} onChange={e => setTable(e.target.value)}>
                  {tables.map(t => <option key={t} value={t}>{t}</option>)}
                </select>
              </div>
            )}
            <div style={{ fontSize: 12, color: MUTED }}>Databases are opened read-only. Passwords are not stored: refreshing asks for the connection again.</div>
          </div>
        )}

        {(tab !== 'local' || !isFolder) && (tab !== 'upload' || files.length <= 1) && (
          <div style={{ marginTop: 12 }}>
            <span style={label}>Name (optional)</span>
            <input name="adddata-defaults-to-the-file" style={input} value={name} onChange={e => setName(e.target.value)} placeholder="Defaults to the file or table name" />
          </div>
        )}
        <div style={{ marginTop: 10 }}>
          <span style={label}>Tags (comma-separated, optional)</span>
          <input name="adddata-survey-2024" style={input} value={tags} onChange={e => setTags(e.target.value)} placeholder="survey, 2024" />
        </div>

        {error && <div style={{ ...errorBox, marginTop: 12 }}>{error}</div>}
        {warnings.length > 0 && (
          <div style={{ ...errorBox, marginTop: 12, color: 'var(--warning)', border: '1px solid color-mix(in srgb, var(--warning) 40%, transparent)', background: 'var(--warning-soft)' }}>
            Some items were skipped:<ul style={{ margin: '4px 0 0 16px', padding: 0 }}>{warnings.map(w => <li key={w}>{w}</li>)}</ul>
          </div>
        )}
    </Dialog>
  );
}
