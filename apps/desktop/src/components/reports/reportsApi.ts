/** Reports (/api/reports, services/reports/pipeline_report.py): built from a pipeline's run or an Ask answer. */
import { API_BASE, api } from '../../lib/api';
import type { EngineGraph } from '../flow/flowApi';

export interface ReportTemplate { id: string; label: string; source: string; sections: string[] }
export interface Report {
  id: string; title: string; template: string; template_label: string; source: 'canvas' | 'ask'; pipeline_id: string | null;
  run_id: string; ran_now: boolean; charts: number; citations: number; warnings: string[]; unfilled: string[]; created: number;
  markdown?: string;
}
export type ReportFrom =
  | { kind: 'canvas'; graph: EngineGraph; runId?: string; pipelineId?: string; pipelineName: string }
  | { kind: 'ask'; sessionId: string; title: string };
export type ReportFormat = 'docx' | 'html' | 'md';

export const reportsApi = {
  templates: () => api<ReportTemplate[]>('/api/reports/templates'),
  create: (from: ReportFrom, title: string, template: string) => api<Report>('/api/reports', {
    method: 'POST',
    body: JSON.stringify(from.kind === 'ask'
      ? { ask_session: from.sessionId, title, template }
      : { graph: from.graph, run_id: from.runId, pipeline_id: from.pipelineId, pipeline_name: from.pipelineName, title, template }),
  }),
  viewUrl: (id: string) => `${API_BASE}/api/reports/${id}/view`,
  /** The report as a standalone HTML page (charts embedded, its own content policy), for showing in the app. */
  page: async (id: string) => {
    const res = await fetch(`${API_BASE}/api/reports/${id}/view`);
    if (!res.ok) throw new Error(`The report page could not be loaded (HTTP ${res.status})`);
    return res.text();
  },
  downloadUrl: (id: string, format: ReportFormat) => `${API_BASE}/api/reports/${id}/download?format=${format}`,
};
