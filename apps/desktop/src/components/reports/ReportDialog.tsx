/**
 * Make a report (implementation_plan.md §20) from the Canvas pipeline and its last run, or from an Ask answer. The user
 * picks a title and a template (built in, or from an installed plugin); the report is read here and downloaded as Word,
 * HTML or Markdown. Everything in it comes from the run; only an Ask summary is written by the agent, and it says so.
 */
import { useEffect, useState } from 'react';
import { ArrowLeft, Download, ExternalLink, FileText, Loader2, TriangleAlert } from 'lucide-react';
import { btn, errorBox, input, label } from '../data-sources/styles';
import { Dialog } from '../ui/Dialog';
import { reportsApi, type Report, type ReportFrom, type ReportTemplate } from './reportsApi';

export function ReportDialog({ from, onClose }: { from: ReportFrom; onClose: () => void }) {
  const [title, setTitle] = useState(from.kind === 'ask' ? from.title : from.kind === 'dashboard' ? from.dashboard.name
    : from.pipelineName === 'Untitled pipeline' ? '' : from.pipelineName);
  const [templates, setTemplates] = useState<ReportTemplate[] | null>(null);
  const [template, setTemplate] = useState('builtin:full');
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState<string | null>(null);

  // a dashboard report has its own layout; pipelines and Ask answers pick a template
  useEffect(() => {
    if (from.kind === 'dashboard') return;
    reportsApi.templates().then(setTemplates).catch(e => { setTemplates([]); setError((e as Error).message); });
  }, [from.kind]);
  const ready = from.kind === 'dashboard' || templates != null;

  const make = async () => {
    setBusy(true); setError(null);
    try {
      const r = await reportsApi.create(from, title.trim(), template);
      setPage(await reportsApi.page(r.id));
      setReport(r);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };

  const runNote = from.kind === 'ask'
    ? 'From the question’s pipeline and its run: the answer and caveats become the summary, labelled as written by the agent.'
    : from.kind === 'dashboard'
      ? `Each widget's chart and its first rows, run now with ${from.filters.length ? `the ${from.filters.length} filter${from.filters.length === 1 ? '' : 's'} in force` : 'no filters'}.`
    : from.runId
      ? 'From the pipeline and its last run on the canvas.'
      : 'The pipeline has not been run yet, so it will be run first (cached results are reused).';

  if (report) {
    const dl = (format: 'docx' | 'html' | 'md', text: string) => (
      <a href={reportsApi.downloadUrl(report.id, format)} style={{ ...btn(format === 'docx' ? 'primary' : 'ghost'), textDecoration: 'none' }}><Download size={13} /> {text}</a>
    );
    return (
      <Dialog title={report.title} width="min(1040px, 96vw)" height="88vh" flush onClose={onClose}
        context={`${report.template_label} · ${report.citations} ${report.source === 'dashboard' ? 'dataset' : 'source'}${report.citations === 1 ? '' : 's'} · ${report.charts} chart${report.charts === 1 ? '' : 's'}${report.ran_now ? ' · pipeline run for this report' : ''}`}
        footer={<>
          <button style={{ ...btn('ghost'), marginRight: 'auto' }} onClick={() => setReport(null)}><ArrowLeft size={13} /> Another report</button>
          <a href={reportsApi.viewUrl(report.id)} target="_blank" rel="noreferrer" style={{ ...btn('ghost'), textDecoration: 'none' }}
            title="Open in the browser, where you can print it or save it as a PDF"><ExternalLink size={13} /> Open to print</a>
          {dl('md', report.charts ? 'Markdown (.zip)' : 'Markdown')}
          {dl('html', 'HTML')}
          {dl('docx', 'Word')}
        </>}>
        <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minWidth: 0 }}>
          {(report.warnings.length > 0 || report.unfilled.length > 0) && (
            <div style={{ padding: '8px 20px', borderBottom: '1px solid var(--line)', fontSize: 12.5, color: 'var(--text-2)', display: 'grid', gap: 3 }}>
              {report.warnings.map(w => (
                <div key={w} style={{ display: 'flex', gap: 6, alignItems: 'baseline' }}>
                  <TriangleAlert size={12} color="var(--warning)" style={{ flexShrink: 0, transform: 'translateY(1px)' }} />{w}
                </div>
              ))}
              {report.unfilled.length > 0 && <div>The template asks for sections ARE cannot fill: {report.unfilled.join(', ')}. They are left empty.</div>}
            </div>
          )}
          {/* the report's own page, given as srcDoc: no scripts (sandbox), and its own strict content policy */}
          <iframe title="Report" srcDoc={page ?? ''} sandbox="" style={{ flex: 1, width: '100%', border: 'none', background: '#fff' }} />
        </div>
      </Dialog>
    );
  }

  return (
    <Dialog title="Make a report" context={runNote} width={520} onClose={onClose} busy={busy}
      footer={<>
        <button style={btn('ghost', busy)} disabled={busy} onClick={onClose}>Cancel</button>
        <button style={btn('primary', busy || !ready)} disabled={busy || !ready} onClick={make}>
          {busy ? <Loader2 size={13} className="spin" /> : <FileText size={13} />} {busy ? 'Making…' : 'Make report'}
        </button>
      </>}>
      <div style={{ display: 'grid', gap: 14 }}>
        <div>
          <label style={label} htmlFor="report-title">Title</label>
          <input id="report-title" style={input} value={title} onChange={e => setTitle(e.target.value)} maxLength={200}
            placeholder={from.kind === 'ask' ? from.title : 'Report'} autoFocus />
        </div>
        {from.kind !== 'dashboard' && <div>
          <div style={label}>Template</div>
          {!templates && <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}><Loader2 size={12} className="spin" /> Loading templates…</div>}
          {templates && (
            <div className="list-rows" role="radiogroup" aria-label="Template">
              {templates.map(t => (
                <label key={t.id} className="row-hover" style={{ display: 'flex', gap: 10, alignItems: 'flex-start', padding: '8px 10px', cursor: 'pointer' }}>
                  <input type="radio" name="report-template" checked={template === t.id} onChange={() => setTemplate(t.id)} style={{ marginTop: 3, accentColor: 'var(--accent)' }} />
                  <span style={{ display: 'grid', gap: 2, minWidth: 0 }}>
                    <span style={{ fontSize: 13, fontWeight: 600 }}>{t.label}</span>
                    <span style={{ fontSize: 12, color: 'var(--text-3)' }}>
                      {DESCRIPTIONS[t.id] ?? `${t.source}${t.sections.length ? ` · sections: ${t.sections.join(', ')}` : ''}`}
                    </span>
                  </span>
                </label>
              ))}
            </div>
          )}
        </div>}
        {error && <div style={errorBox}>{error}</div>}
      </div>
    </Dialog>
  );
}

const DESCRIPTIONS: Record<string, string> = {
  'builtin:full': 'Built in · data, every step and its settings, results, sources and the code',
  'builtin:brief': 'Built in · the results and their sources, with the steps in one line',
};
