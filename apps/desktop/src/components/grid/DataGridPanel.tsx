import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft } from 'lucide-react';
import { UniverSheet, type LoadedInfo, type SheetColumn, type UniverSheetHandle } from './UniverSheet';
import { GridAISidebar } from './GridAISidebar';
import { api } from '../../lib/api';
import { useDatasetStore } from '../../stores/DatasetStore';

interface DataGridPanelProps {
  open: boolean;
  datasetRef?: string;
  filePath?: string;
  datasetLabel?: string;
  onClose: () => void;
  onOpenInPipeline?: (filePath: string, label: string) => void;
}

const headerBtn = (color: string, active = true, disabled = false): React.CSSProperties => ({
  padding: '5px 12px', borderRadius: 6, fontSize: 11, fontWeight: 600, cursor: disabled ? 'not-allowed' : 'pointer',
  background: active ? `${color}26` : 'rgba(255,255,255,0.06)', border: `1px solid ${active ? `${color}66` : 'rgba(255,255,255,0.1)'}`,
  color: active ? color : 'rgba(255,255,255,0.5)', opacity: disabled ? 0.5 : 1,
});

/**
 * Smart Grid: a dataset from the catalog in an Excel-compatible spreadsheet (Univer), with an AI formula assistant.
 * "Save" writes the sheet back as the dataset's new version (the previous version is kept as a backup).
 */
export function DataGridPanel({ open, datasetRef, filePath, datasetLabel = 'Dataset', onClose, onOpenInPipeline }: DataGridPanelProps) {
  const { datasets, loaded, refresh } = useDatasetStore();
  const [currentRef, setCurrentRef] = useState(datasetRef ?? '');
  const [aiSidebarOpen, setAiSidebarOpen] = useState(true);
  const [selectedRange, setSelectedRange] = useState('');
  const [schema, setSchema] = useState<SheetColumn[]>([]);
  const [info, setInfo] = useState<LoadedInfo | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState('');
  const [pendingFormula, setPendingFormula] = useState<string | null>(null);
  const sheetRef = useRef<UniverSheetHandle>(null);

  useEffect(() => { if (!loaded) refresh(); }, [loaded, refresh]);
  useEffect(() => { if (datasetRef) setCurrentRef(datasetRef); }, [datasetRef]);
  useEffect(() => { if (!currentRef && datasets[0]) setCurrentRef(datasets[0].id); }, [currentRef, datasets]);

  const handleLoaded = useCallback((i: LoadedInfo | null, error?: string) => { setInfo(i); setLoadError(error ?? null); }, []);
  const consumeFormula = useCallback(() => setPendingFormula(null), []);

  const handleSave = useCallback(async () => {
    const data = sheetRef.current?.getData();
    if (!currentRef || !data) return;
    if (!data.columns.length) { setSaveMsg('⚠ The first row must hold column names'); return; }
    setIsSaving(true); setSaveMsg('');
    try {
      const r = await api<{ rowCount: number }>(`/api/data/${encodeURIComponent(currentRef)}/save`, {
        method: 'POST', body: JSON.stringify(data),
      });
      setSaveMsg(`✓ Saved ${r.rowCount.toLocaleString()} rows`);
      refresh();
    } catch (e) {
      setSaveMsg(`⚠ ${(e as Error).message}`);
    } finally {
      setIsSaving(false);
    }
  }, [currentRef, refresh]);

  if (!open) return null;
  const saveBlocked = !!info?.truncated;

  return (
    <div style={{ position: 'relative', width: '100%', height: '100%', display: 'flex', flexDirection: 'column', background: '#0a0a0f', overflow: 'hidden' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '8px 16px', background: 'rgba(18,18,26,0.96)', borderBottom: '1px solid rgba(255,255,255,0.08)', flexShrink: 0 }}>
        <button id="grid-back" onClick={onClose} title="Back to Canvas"
          style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '6px 10px', borderRadius: 6, fontSize: 11, fontWeight: 600, background: 'rgba(255,255,255,0.06)', border: '1px solid rgba(255,255,255,0.1)', color: 'rgba(255,255,255,0.7)', cursor: 'pointer', marginRight: 4 }}>
          <ArrowLeft size={14} /><span>Canvas</span>
        </button>
        <div style={{ width: 28, height: 28, borderRadius: 6, background: 'linear-gradient(135deg,#34d399,#3b93f7)', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 15 }}>⊞</div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flex: 1, minWidth: 0 }}>
          <div style={{ fontSize: 13, fontWeight: 700, color: 'white' }}>Smart Grid</div>
          <select value={currentRef} onChange={e => { setCurrentRef(e.target.value); setSaveMsg(''); }}
            style={{ background: 'rgba(255,255,255,0.06)', border: '1px solid rgba(56,189,248,0.3)', color: '#38bdf8', borderRadius: 6, padding: '4px 8px', fontSize: 11, fontWeight: 600, outline: 'none', cursor: 'pointer', maxWidth: 320 }}>
            {datasets.length === 0 && <option value="">No datasets — add one on the Data page</option>}
            {datasets.map(d => <option key={d.id} value={d.id} style={{ background: '#0f172a', color: '#fff' }}>{d.name} ({d.row_count.toLocaleString()} rows)</option>)}
          </select>
          <div style={{ fontSize: 10, color: saveBlocked ? '#fbbf24' : 'rgba(255,255,255,0.4)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
            {loadError ? `⚠ ${loadError}` : info ? (saveBlocked ? `Showing the first 50,000 of ${info.rowCount.toLocaleString()} rows (read-only)` : `${info.rowCount.toLocaleString()} rows`) : ''}
          </div>
        </div>
        {onOpenInPipeline && filePath && (
          <button id="grid-open-pipeline" onClick={() => onOpenInPipeline(filePath, datasetLabel)} style={headerBtn('#a78bfa')}>⬡ Open in Pipeline</button>
        )}
        <button id="grid-save-back" onClick={handleSave} disabled={isSaving || saveBlocked || !currentRef}
          title={saveBlocked ? 'Only part of this dataset is loaded; saving would drop the remaining rows' : 'Write the sheet back as the dataset\'s new version'}
          style={headerBtn('#34d399', true, isSaving || saveBlocked || !currentRef)}>
          {isSaving ? '⏳ Saving…' : saveMsg || '💾 Save'}
        </button>
        <button id="grid-toggle-ai" onClick={() => setAiSidebarOpen(v => !v)} style={headerBtn('#60a5fa', aiSidebarOpen)}>🤖 AI Assist</button>
      </div>
      <div style={{ flex: 1, display: 'flex', overflow: 'hidden' }}>
        <div style={{ flex: 1, overflow: 'hidden', position: 'relative' }}>
          {currentRef ? (
            <UniverSheet ref={sheetRef} key={currentRef} datasetRef={currentRef} pendingFormula={pendingFormula}
              onPendingFormulaConsumed={consumeFormula} onSelectionChange={setSelectedRange} onSchemaDetected={setSchema} onLoaded={handleLoaded} />
          ) : (
            <div style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'rgba(255,255,255,0.4)', fontSize: 13 }}>
              {loaded ? 'Add a dataset on the Data page to open it here.' : 'Loading…'}
            </div>
          )}
        </div>
        {aiSidebarOpen && <GridAISidebar schema={schema} selectedRange={selectedRange} onApplyFormula={setPendingFormula} />}
      </div>
    </div>
  );
}
