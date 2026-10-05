import { useEffect, useMemo, useState } from 'react';
import { FlaskConical, Globe, Loader2, Plus, RefreshCw, Search } from 'lucide-react';
import type { DatasetInfo } from '../../../../../packages/types/src/dataset';
import { datasets as api, formatBytes, formatCount } from '../../lib/api';
import { useDatasetStore } from '../../stores/DatasetStore';
import { AddDataDialog } from './AddDataDialog';
import { DatasetDetail } from './DatasetDetail';
import { PageHeader } from '../shell/PageHeader';
import { Dialog } from '../ui/Dialog';
import { FindPanel } from '../find/FindPanel';
import { ACCENT, KIND_COLORS, MUTED, btn, errorBox } from './styles';

interface Props {
  onOpenInGrid?: (ref: string, label: string) => void;
  onOpenOnGlobe?: (ref: string, label: string) => void;
  initialDatasetId?: string;   // a dataset opened from Home
}

const KINDS = [
  { id: '', label: 'All' }, { id: 'upload', label: 'Uploads' }, { id: 'file', label: 'Files' }, { id: 'url', label: 'URLs' },
  { id: 'database', label: 'Databases' }, { id: 'derived', label: 'Derived' }, { id: 'sample', label: 'Samples' },
];

/** Data page: every dataset in the backend catalog, how to add more, and what each one contains. */
export default function DataSourceManager({ onOpenInGrid, onOpenOnGlobe, initialDatasetId }: Props) {
  const { datasets, loaded, loading, error, refresh, upsert, drop } = useDatasetStore();
  const [q, setQ] = useState('');
  const [kind, setKind] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(initialDatasetId ?? null);
  const [adding, setAdding] = useState(false);
  const [finding, setFinding] = useState(false);
  const [sampleBusy, setSampleBusy] = useState(false);
  const [sampleError, setSampleError] = useState<string | null>(null);

  useEffect(() => { refresh(); }, [refresh]);

  const filtered = useMemo(() => {
    const ql = q.trim().toLowerCase();
    return datasets.filter(d => (!kind || d.kind === kind) && (!ql || d.name.toLowerCase().includes(ql)
      || d.description.toLowerCase().includes(ql) || d.tags.some(t => t.toLowerCase().includes(ql))
      || d.columns.some(c => c.name.toLowerCase().includes(ql))));
  }, [datasets, q, kind]);

  const counts = useMemo(() => datasets.reduce<Record<string, number>>((acc, d) => ({ ...acc, [d.kind]: (acc[d.kind] ?? 0) + 1 }), {}), [datasets]);
  const selected = datasets.find(d => d.id === selectedId) ?? filtered[0] ?? null;
  const totalRows = datasets.reduce((n, d) => n + d.row_count, 0);
  const totalBytes = datasets.reduce((n, d) => n + d.size_bytes, 0);
  const hasSamples = datasets.some(d => d.kind === 'sample');

  const loadSamples = async () => {
    setSampleBusy(true); setSampleError(null);
    try {
      const r = await api.loadSamples();
      r.datasets.forEach(upsert);
      if (r.datasets[0]) setSelectedId(r.datasets[0].id);
    } catch (e) { setSampleError((e as Error).message); } finally { setSampleBusy(false); }
  };

  const onImported = (added: DatasetInfo[]) => {
    added.forEach(upsert);
    if (added[0]) setSelectedId(added[0].id);
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', color: 'var(--text)', background: 'var(--bg)' }}>
      <PageHeader title="Data"
        context={loaded ? `${datasets.length} dataset${datasets.length === 1 ? '' : 's'} · ${formatCount(totalRows)} rows · ${formatBytes(totalBytes)}` : 'Loading…'}
        actions={<>
          <button style={btn()} onClick={() => refresh()} disabled={loading} title="Reload the list" aria-label="Reload the list">
            {loading ? <Loader2 size={13} className="spin" /> : <RefreshCw size={13} />}
          </button>
          {!hasSamples && (
            <button style={btn('ghost', sampleBusy)} disabled={sampleBusy} onClick={loadSamples} title="Small illustrative tables shipped with ARE, tagged 'sample'">
              {sampleBusy ? <Loader2 size={13} className="spin" /> : <FlaskConical size={13} />} Load sample data
            </button>
          )}
          <button style={btn()} onClick={() => setFinding(true)} title="Have agy find datasets on the web"><Globe size={13} /> Find online</button>
          <button style={btn('primary')} onClick={() => setAdding(true)}><Plus size={14} /> Add data</button>
        </>} />

      {(error || sampleError) && <div style={{ ...errorBox, margin: '12px 20px 0' }}>{error ?? sampleError}</div>}

      <div style={{ flex: 1, minHeight: 0, display: 'grid', gridTemplateColumns: 'minmax(280px, 340px) 1fr' }}>
        <div style={{ borderRight: '1px solid var(--line-strong)', background: 'var(--surface)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
          <div style={{ padding: 12, borderBottom: '1px solid var(--line)' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, height: 30, background: 'var(--surface)', border: '1px solid var(--line-control)', borderRadius: 'var(--radius-control)', padding: '0 8px' }}>
              <Search size={13} color={MUTED} />
              <input name="datasourcemanager-filter-datasets" value={q} onChange={e => setQ(e.target.value)} placeholder="Filter by name, column or tag" aria-label="Filter datasets"
                style={{ flex: 1, minWidth: 0, background: 'transparent', border: 'none', color: 'var(--text)', fontSize: 12.5, outline: 'none' }} />
            </div>
            <div role="radiogroup" aria-label="Kind" style={{ display: 'flex', gap: 2, marginTop: 8, flexWrap: 'wrap' }}>
              {KINDS.filter(k => !k.id || counts[k.id]).map(k => {
                const on = kind === k.id;
                return (
                  <button key={k.id} role="radio" aria-checked={on} onClick={() => setKind(k.id)}
                    style={{ height: 24, padding: '0 8px', border: 'none', borderRadius: 'var(--radius-control)', cursor: 'pointer', fontSize: 12,
                             fontWeight: on ? 600 : 400, color: on ? 'var(--text)' : 'var(--text-2)', background: on ? 'var(--surface-3)' : 'transparent' }}>
                    {k.label} <span className="num" style={{ color: 'var(--text-3)' }}>{k.id ? counts[k.id] : datasets.length}</span>
                  </button>
                );
              })}
            </div>
          </div>
          <div style={{ flex: 1, overflowY: 'auto' }}>
            {loaded && datasets.length === 0 && (
              <div style={{ padding: 24, fontSize: 12, color: MUTED, lineHeight: 1.6 }}>
                No datasets yet. <b style={{ color: 'var(--text)' }}>Add data</b> to upload files or connect a folder, URL or database
                {!hasSamples && <> — or <b style={{ color: 'var(--text)' }}>Load sample data</b> to try things out</>}.
              </div>
            )}
            {loaded && datasets.length > 0 && filtered.length === 0 && <div style={{ padding: 24, fontSize: 12, color: MUTED }}>No dataset matches.</div>}
            {filtered.map(d => {
              const on = selected?.id === d.id;
              return (
                <button key={d.id} onClick={() => setSelectedId(d.id)} aria-current={on || undefined}
                  style={{ display: 'block', width: '100%', textAlign: 'left', padding: '8px 12px 8px 10px', border: 'none', borderBottom: '1px solid var(--line)', cursor: 'pointer',
                    background: on ? 'var(--accent-soft)' : 'transparent', borderLeft: `2px solid ${on ? ACCENT : 'transparent'}` }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                    <span title={d.kind} style={{ width: 8, height: 8, borderRadius: 2, background: KIND_COLORS[d.kind] ?? 'var(--text-3)', flexShrink: 0 }} />
                    <span style={{ fontSize: 13, fontWeight: on ? 600 : 500, color: 'var(--text)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{d.name}</span>
                    {d.geo && <span style={{ marginLeft: 'auto', fontSize: 11, color: 'var(--text-3)' }}>geo</span>}
                  </div>
                  <div className="num" style={{ fontSize: 12, color: MUTED, marginTop: 2, paddingLeft: 15 }}>
                    {d.format} · {formatCount(d.row_count)} rows · {d.columns.length} cols · {formatBytes(d.size_bytes)}
                  </div>
                </button>
              );
            })}
          </div>
        </div>
        <div style={{ minWidth: 0, minHeight: 0 }}>
          {selected ? (
            <DatasetDetail key={selected.id} dataset={selected} onOpenInGrid={onOpenInGrid} onOpenOnGlobe={onOpenOnGlobe}
              onChanged={upsert} onDeleted={id => { drop(id); setSelectedId(null); }} />
          ) : (
            <div style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: MUTED, fontSize: 13 }}>
              {loaded ? 'Select or add a dataset' : <Loader2 size={16} className="spin" />}
            </div>
          )}
        </div>
      </div>
      {adding && <AddDataDialog onClose={() => setAdding(false)} onImported={onImported} />}
      {finding && (
        <Dialog title="Find datasets online" context="agy searches the web; ARE confirms each result on its page before listing it"
          onClose={() => setFinding(false)} width="min(860px, 94vw)" height="min(760px, 90vh)">
          <FindPanel kind="datasets" onImported={onImported} />
        </Dialog>
      )}
    </div>
  );
}

export { DataSourceManager };
