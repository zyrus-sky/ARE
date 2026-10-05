import { useCallback, useEffect, useRef, useState } from 'react';
import { Loader2, Save, SquareFunction, Workflow } from 'lucide-react';
import { PageHeader } from '../shell/PageHeader';
import { btn } from '../data-sources/styles';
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

/**
 * Smart Grid: a dataset from the catalog in an Excel-compatible spreadsheet (Univer), with an AI formula assistant.
 * "Save" writes the sheet back as the dataset's new version (the previous version is kept as a backup).
 */
export function DataGridPanel({ open, datasetRef, filePath, datasetLabel = 'Dataset', onOpenInPipeline }: DataGridPanelProps) {
  const { datasets, loaded, refresh } = useDatasetStore();
  const [picked, setPicked] = useState<{ ref: string; forProp: string | undefined } | null>(null);
  // the user's choice, until the page is opened on another dataset; else that dataset; else the first one
  const currentRef = (picked && picked.forProp === datasetRef ? picked.ref : '') || datasetRef || datasets[0]?.id || '';
  const setCurrentRef = (ref: string) => setPicked({ ref, forProp: datasetRef });
  const [aiSidebarOpen, setAiSidebarOpen] = useState(true);
  const [selectedRange, setSelectedRange] = useState('');
  const [schema, setSchema] = useState<SheetColumn[]>([]);
  const [info, setInfo] = useState<LoadedInfo | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [pendingFormula, setPendingFormula] = useState<string | null>(null);
  const sheetRef = useRef<UniverSheetHandle>(null);

  useEffect(() => { if (!loaded) refresh(); }, [loaded, refresh]);

  const handleLoaded = useCallback((i: LoadedInfo | null, error?: string) => { setInfo(i); setLoadError(error ?? null); }, []);
  const consumeFormula = useCallback(() => setPendingFormula(null), []);

  const handleSave = useCallback(async () => {
    const data = sheetRef.current?.getData();
    if (!currentRef || !data) return;
    if (!data.columns.length) { setSaveMsg({ ok: false, text: 'The first row must hold column names' }); return; }
    setIsSaving(true); setSaveMsg(null);
    try {
      const r = await api<{ rowCount: number }>(`/api/data/${encodeURIComponent(currentRef)}/save`, {
        method: 'POST', body: JSON.stringify(data),
      });
      setSaveMsg({ ok: true, text: `Saved ${r.rowCount.toLocaleString()} rows` });
      refresh();
    } catch (e) {
      setSaveMsg({ ok: false, text: (e as Error).message });
    } finally {
      setIsSaving(false);
    }
  }, [currentRef, refresh]);

  if (!open) return null;
  const saveBlocked = !!info?.truncated;

  return (
    <div style={{ position: 'relative', width: '100%', height: '100%', display: 'flex', flexDirection: 'column', background: 'var(--bg)', overflow: 'hidden' }}>
      <PageHeader title="Grid"
        context={loadError ? <span style={{ color: 'var(--danger)' }}>{loadError}</span>
          : saveMsg ? <span style={{ color: saveMsg.ok ? 'var(--success)' : 'var(--danger)' }}>{saveMsg.text}</span>
          : info ? (saveBlocked ? <span style={{ color: 'var(--warning)' }}>Showing the first 50,000 of {info.rowCount.toLocaleString()} rows (read-only)</span>
            : `${info.rowCount.toLocaleString()} rows · edits are saved as the dataset's new version; the previous one is kept`)
          : 'A dataset as an Excel-compatible spreadsheet'}
        actions={<>
          <select name="datagrid-dataset" value={currentRef} onChange={e => { setCurrentRef(e.target.value); setSaveMsg(null); }} aria-label="Dataset"
            style={{ height: 28, background: 'var(--surface)', border: '1px solid var(--line-control)', color: 'var(--text)', borderRadius: 'var(--radius-control)', padding: '0 6px', fontSize: 12.5, maxWidth: 300 }}>
            {datasets.length === 0 && <option value="">No datasets: add one on the Data page</option>}
            {datasets.map(d => <option key={d.id} value={d.id}>{d.name} ({d.row_count.toLocaleString()} rows)</option>)}
          </select>
          {onOpenInPipeline && filePath && (
            <button id="grid-open-pipeline" onClick={() => onOpenInPipeline(filePath, datasetLabel)} style={btn()}><Workflow size={13} /> Open in Pipeline</button>
          )}
          <button id="grid-toggle-ai" onClick={() => setAiSidebarOpen(v => !v)} aria-pressed={aiSidebarOpen}
            style={{ ...btn(), ...(aiSidebarOpen ? { background: 'var(--surface-3)' } : {}) }}><SquareFunction size={13} /> Formula help</button>
          <button id="grid-save-back" onClick={handleSave} disabled={isSaving || saveBlocked || !currentRef}
            title={saveBlocked ? 'Only part of this dataset is loaded; saving would drop the remaining rows' : 'Write the sheet back as the dataset\'s new version'}
            style={btn('primary', isSaving || saveBlocked || !currentRef)}>
            {isSaving ? <Loader2 size={13} className="spin" /> : <Save size={13} />} {isSaving ? 'Saving…' : 'Save'}
          </button>
        </>} />
      <div style={{ flex: 1, display: 'flex', overflow: 'hidden' }}>
        <div style={{ flex: 1, overflow: 'hidden', position: 'relative' }}>
          {currentRef ? (
            <UniverSheet ref={sheetRef} key={currentRef} datasetRef={currentRef} pendingFormula={pendingFormula}
              onPendingFormulaConsumed={consumeFormula} onSelectionChange={setSelectedRange} onSchemaDetected={setSchema} onLoaded={handleLoaded} />
          ) : (
            <div style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-3)', fontSize: 13 }}>
              {loaded ? 'Add a dataset on the Data page to open it here.' : 'Loading…'}
            </div>
          )}
        </div>
        {aiSidebarOpen && <GridAISidebar schema={schema} selectedRange={selectedRange} onApplyFormula={setPendingFormula} />}
      </div>
    </div>
  );
}
