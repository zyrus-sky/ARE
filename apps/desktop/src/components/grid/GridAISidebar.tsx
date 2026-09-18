import { useState, useRef } from 'react';
import { CornerDownLeft, Loader2, X } from 'lucide-react';
import type { FormulaGenResponse } from '../../types/pipeline';
import './GridAISidebar.css';

interface GridAISidebarProps {
  schema: Array<{ name: string; type: string }>;
  selectedRange: string;
  onApplyFormula: (formula: string) => void;
}

/**
 * GridAISidebar — AI assistant panel for the Smart Data Grid.
 *
 * Flow:
 *   1. User types a plain-English instruction (e.g. "sum Revenue where Region = North")
 *   2. POST /api/agent/formula_gen → {formula, transform_code, explanation, requires_sandbox}
 *   3. Preview card shows formula or code + explanation
 *   4a. "Apply to cell" — injects formula into active Univer cell (client-side, no sandbox)
 *   4b. requires_sandbox=true: the change needs code, not a formula; the panel shows the code and points to the Canvas
 *
 * Pillar C — Smart Data Grid
 */
export function GridAISidebar({ schema, selectedRange, onApplyFormula }: GridAISidebarProps) {
  const [instruction, setInstruction] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [result, setResult] = useState<FormulaGenResponse | null>(null);
  const [history, setHistory] = useState<Array<{ instruction: string; result: FormulaGenResponse }>>([]);
  const inputRef = useRef<HTMLInputElement>(null);

  async function handleSubmit() {
    if (!instruction.trim()) return;
    setIsLoading(true);
    setResult(null);

    try {
      const resp = await fetch('/api/agent/formula_gen', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ instruction, schema, selected_range: selectedRange }),
      });
      if (!resp.ok) throw new Error(`Server error (${resp.status})`);
      const data: FormulaGenResponse = await resp.json();
      setResult(data);
      setHistory(h => [{ instruction, result: data }, ...h].slice(0, 10));
    } catch (err: any) {
      setResult({ formula: null, transform_code: null, explanation: err.message ?? 'Error', requires_sandbox: false, error: err.message });
    } finally {
      setIsLoading(false);
    }
  }

  function handleApply() {
    if (result?.formula) {
      onApplyFormula(result.formula);
      setInstruction('');
      setResult(null);
      inputRef.current?.focus();
    }
  }

  return (
    <aside className="grid-ai-sidebar">
      {/* Header */}
      <div>
        <div className="gas-title">Formula help</div>
        <div className="gas-subtitle">Describe a calculation; the model writes the spreadsheet formula for the selected cell{selectedRange ? ` (${selectedRange})` : ''}.</div>
      </div>

      {/* Schema quick view */}
      {schema.length > 0 && (
        <div>
          <div className="gas-section-label">Columns</div>
          <div className="gas-schema-list">
            {schema.map(c => (
              <span key={c.name} className="gas-schema-tag">
                {c.name}
                <span className="gas-schema-type">{c.type}</span>
              </span>
            ))}
          </div>
        </div>
      )}

      {/* Instruction input */}
      <div>
        <label className="gas-section-label" htmlFor="grid-ai-instruction" style={{ display: 'block' }}>Instruction</label>
        <input
          ref={inputRef}
          id="grid-ai-instruction"
          className="gas-input"
          placeholder='e.g. "sum Revenue where Region = North"'
          value={instruction}
          onChange={e => setInstruction(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && handleSubmit()}
        />
        <button
          id="grid-ai-submit"
          className="gas-submit"
          onClick={handleSubmit}
          disabled={isLoading || !instruction.trim()}
        >
          {isLoading && <Loader2 size={13} className="spin" />} {isLoading ? 'Writing…' : 'Write formula'}
        </button>
      </div>

      {/* Result preview */}
      {result && (
        <div className={`gas-result ${result.error ? 'gas-result--error' : ''}`}>
          <div className="gas-section-label">
            {result.formula ? 'Formula' : result.transform_code ? 'Code' : 'Result'}
          </div>

          {result.formula && (
            <code className="gas-code gas-code--formula">{result.formula}</code>
          )}
          {result.transform_code && (
            <pre className="gas-code gas-code--python">{result.transform_code}</pre>
          )}
          {result.error && (
            <div className="gas-error-msg">{result.error}</div>
          )}

          <div className="gas-explanation">{result.explanation}</div>
          {result.requires_sandbox && result.transform_code && (
            <div className="gas-note">A cell formula cannot do this. Run the code as a Python step on the Canvas, where it runs in the sandbox.</div>
          )}

          <div className="gas-actions">
            {result.formula && (
              <button id="grid-ai-apply" className="gas-btn gas-btn--apply" onClick={handleApply}>
                <CornerDownLeft size={13} /> Apply to cell
              </button>
            )}
            <button className="gas-btn" onClick={() => setResult(null)}>
              <X size={13} /> Dismiss
            </button>
          </div>
        </div>
      )}

      {/* History */}
      {history.length > 0 && (
        <div className="gas-history">
          <div className="gas-section-label">Earlier</div>
          {history.map((h, i) => (
            <button
              key={i}
              className="gas-history-item"
              onClick={() => {
                setInstruction(h.instruction);
                setResult(h.result);
              }}
            >
              <span className="gas-history-instr">{h.instruction}</span>
              <span className="gas-history-output">
                {h.result.formula ?? h.result.transform_code?.slice(0, 30) ?? '—'}
              </span>
            </button>
          ))}
        </div>
      )}
    </aside>
  );
}
