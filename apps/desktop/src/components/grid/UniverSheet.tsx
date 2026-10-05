import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react';
import '@univerjs/design/lib/index.css';
import '@univerjs/ui/lib/index.css';
import '@univerjs/docs-ui/lib/index.css';
import '@univerjs/sheets-ui/lib/index.css';
import { api } from '../../lib/api';

export interface SheetColumn { name: string; type: string }
export interface LoadedInfo { rowCount: number; truncated: boolean; name: string }

interface UniverSheetProps {
  datasetRef?: string;
  pendingFormula: string | null;
  onPendingFormulaConsumed: () => void;
  onSelectionChange: (range: string) => void;
  onSchemaDetected: (schema: SheetColumn[]) => void;
  onLoaded?: (info: LoadedInfo | null, error?: string) => void;
}

export interface UniverSheetHandle {
  /** Current sheet contents: first row as the header, following rows as data (trailing empty rows dropped). */
  getData: () => { columns: string[]; rows: unknown[][] } | null;
}

interface LegacyRows { ref: string; name: string; columns: SheetColumn[]; rows: Record<string, unknown>[]; rowCount: number; truncated: boolean }

/**
 * Univer spreadsheet (Excel-compatible formulas, client-side) showing a dataset from GET /api/data/<id>.
 * Formulas from the AI sidebar go through Univer's command service so they recalculate and can be undone.
 */
export const UniverSheet = forwardRef<UniverSheetHandle, UniverSheetProps>(function UniverSheet(
  { datasetRef, pendingFormula, onPendingFormulaConsumed, onSelectionChange, onSchemaDetected, onLoaded }, ref,
) {
  const containerRef = useRef<HTMLDivElement>(null);
  const univerRef = useRef<any>(null);
  const workbookRef = useRef<any>(null);
  const modulesRef = useRef<{ core: any; sheets: any } | null>(null);
  const [failed, setFailed] = useState<string | null>(null);

  useImperativeHandle(ref, () => ({
    getData: () => {
      const wb = workbookRef.current;
      if (!wb) return null;
      const snap = wb.save();
      const sheet = snap.sheets[snap.sheetOrder[0]];
      const cells: Record<string, Record<string, { v?: unknown }>> = sheet.cellData ?? {};
      const header = cells[0] ?? {};
      const columns: string[] = [];
      for (let c = 0; header[c] && header[c].v !== undefined && header[c].v !== ''; c++) columns.push(String(header[c].v));
      const rowIdx = Object.keys(cells).map(Number).filter(r => r > 0).sort((a, b) => a - b);
      const last = rowIdx.reduce((m, r) => (columns.some((_, c) => cells[r]?.[c]?.v !== undefined && cells[r]?.[c]?.v !== '') ? r : m), 0);
      const rows: unknown[][] = [];
      for (let r = 1; r <= last; r++) rows.push(columns.map((_, c) => { const v = cells[r]?.[c]?.v; return v === '' || v === undefined ? null : v; }));
      return { columns, rows };
    },
  }), []);

  useEffect(() => {
    if (!containerRef.current) return;
    let destroyed = false;
    const subscriptions: { unsubscribe: () => void }[] = [];
    setFailed(null);

    (async () => {
      try {
        const [core, design, render, formulaEngine, ui, docs, docsUi, sheets, sheetsUi, sheetsFormula, ...locales] = await Promise.all([
          import('@univerjs/core'), import('@univerjs/design'), import('@univerjs/engine-render'), import('@univerjs/engine-formula'),
          import('@univerjs/ui'), import('@univerjs/docs'), import('@univerjs/docs-ui'), import('@univerjs/sheets'),
          import('@univerjs/sheets-ui'), import('@univerjs/sheets-formula'),
          import('@univerjs/design/locale/en-US'), import('@univerjs/ui/locale/en-US'), import('@univerjs/docs-ui/locale/en-US'),
          import('@univerjs/sheets/locale/en-US'), import('@univerjs/sheets-ui/locale/en-US'), import('@univerjs/sheets-formula/locale/en-US'),
        ]);
        if (destroyed) return;
        modulesRef.current = { core, sheets };
        const locale = core.LocaleType.EN_US;
        const messages = core.merge({}, ...locales.map((m: any) => m.default ?? m));
        const univer = new core.Univer({ theme: (design as any).defaultTheme, locale, locales: { [locale]: messages } });
        univer.registerPlugin(render.UniverRenderEnginePlugin);
        univer.registerPlugin(formulaEngine.UniverFormulaEnginePlugin);
        univer.registerPlugin(ui.UniverUIPlugin, { container: containerRef.current!, footer: false });
        univer.registerPlugin(docs.UniverDocsPlugin, { hasScroll: false });
        univer.registerPlugin(docsUi.UniverDocsUIPlugin);
        univer.registerPlugin(sheets.UniverSheetsPlugin);
        univer.registerPlugin(sheetsUi.UniverSheetsUIPlugin);
        univer.registerPlugin(sheetsFormula.UniverSheetsFormulaPlugin);
        univerRef.current = univer;

        let data: LegacyRows | null = null;
        if (datasetRef) {
          try {
            data = await api<LegacyRows>(`/api/data/${encodeURIComponent(datasetRef)}?format=json`);
          } catch (e) {
            onLoaded?.(null, (e as Error).message);
          }
        }
        if (destroyed) return;
        const cellData: Record<number, Record<number, { v: unknown; s?: unknown }>> = {};
        const columns = data?.columns ?? [];
        if (data) {
          onSchemaDetected(columns.map(c => ({ name: c.name, type: c.type ?? 'string' })));
          cellData[0] = Object.fromEntries(columns.map((c, ci) => [ci, { v: c.name, s: { bl: 1 } }]));
          data.rows.forEach((row, ri) => {
            cellData[ri + 1] = Object.fromEntries(columns.map((c, ci) => [ci, { v: row[c.name] ?? '' }]));
          });
          onLoaded?.({ rowCount: data.rowCount, truncated: data.truncated, name: data.name });
        }
        workbookRef.current = univer.createUnit(core.UniverInstanceType.UNIVER_SHEET, {
          id: data?.ref ?? `sheet-${crypto.randomUUID()}`,
          sheetOrder: ['sheet1'],
          sheets: {
            sheet1: {
              id: 'sheet1', name: data?.name?.slice(0, 31) ?? 'Sheet1',
              rowCount: Math.max(100, (data?.rows.length ?? 0) + 50), columnCount: Math.max(26, columns.length + 5), cellData,
            },
          },
        } as any);

        const selections = univer.__getInjector().get(sheets.SheetsSelectionsService as any) as any;
        const sub = selections.selectionMoveEnd$?.subscribe?.((sels: any[]) => {
          const r = sels?.[sels.length - 1]?.range;
          if (r) onSelectionChange(toA1(r.startRow, r.startColumn) + (r.endRow !== r.startRow || r.endColumn !== r.startColumn ? `:${toA1(r.endRow, r.endColumn)}` : ''));
        });
        if (sub) subscriptions.push(sub);
      } catch (err) {
        if (!destroyed) setFailed((err as Error).message || 'The spreadsheet engine failed to start');
      }
    })();

    return () => {
      destroyed = true;
      subscriptions.forEach(s => s.unsubscribe());
      // Univer unmounts its own React root when disposed; doing that inside our unmount makes React warn of a race
      const univer = univerRef.current;
      setTimeout(() => { try { univer?.dispose?.(); } catch { /* already disposed */ } }, 0);
      univerRef.current = null;
      workbookRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasetRef]);

  // Formula from the AI sidebar → the active cell, through the command service (recalculates, undoable)
  useEffect(() => {
    if (!pendingFormula) return;
    const univer = univerRef.current, mods = modulesRef.current;
    if (univer && mods) {
      const injector = univer.__getInjector();
      const sel = (injector.get(mods.sheets.SheetsSelectionsService) as any).getCurrentLastSelection?.();
      const r = sel?.range;
      if (r) {
        const formula = pendingFormula.startsWith('=') ? pendingFormula : `=${pendingFormula}`;
        (injector.get(mods.core.ICommandService) as any).executeCommand(mods.sheets.SetRangeValuesCommand.id, {
          range: { startRow: r.startRow, startColumn: r.startColumn, endRow: r.startRow, endColumn: r.startColumn },
          value: { f: formula },
        });
      }
    }
    onPendingFormulaConsumed();
  }, [pendingFormula, onPendingFormulaConsumed]);

  return (
    <div style={{ width: '100%', height: '100%', position: 'relative' }}>
      <div ref={containerRef} id="univer-sheet-mount" style={{ width: '100%', height: '100%', background: 'var(--surface)' }} />
      {failed && (
        <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'var(--bg)', color: 'var(--danger)', fontSize: 13 }}>
          Spreadsheet engine error: {failed}
        </div>
      )}
    </div>
  );
});

function toA1(row: number, col: number): string {
  let s = '';
  for (let c = col + 1; c > 0; c = Math.floor((c - 1) / 26)) s = String.fromCharCode(65 + ((c - 1) % 26)) + s;
  return `${s}${row + 1}`;
}
