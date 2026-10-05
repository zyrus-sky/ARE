/** Reports (/api/reports, services/reports/): built from a pipeline's run, an Ask answer or a dashboard as shown. */
import type { DashboardSpec, QueryFilter } from '../../../../../packages/types/src/dataset';
import { API_BASE, api } from '../../lib/api';
import type { EngineGraph } from '../flow/flowApi';

export interface ReportTemplate { id: string; label: string; source: string; sections: string[] }
export interface Report {
  id: string; title: string; template: string; template_label: string; source: 'canvas' | 'ask' | 'dashboard'; pipeline_id: string | null;
  run_id: string; ran_now: boolean; charts: number; citations: number; warnings: string[]; unfilled: string[]; created: number;
  markdown?: string;
}
export type ReportFrom =
  | { kind: 'canvas'; graph: EngineGraph; runId?: string; pipelineId?: string; pipelineName: string }
  | { kind: 'ask'; sessionId: string; title: string }
  | { kind: 'dashboard'; dashboard: DashboardSpec; filters: QueryFilter[] };
export type ReportFormat = 'docx' | 'html' | 'md';

export const reportsApi = {
  templates: () => api<ReportTemplate[]>('/api/reports/templates'),
  create: (from: ReportFrom, title: string, template: string) => api<Report>('/api/reports', {
    method: 'POST',
    body: JSON.stringify(from.kind === 'ask'
      ? { ask_session: from.sessionId, title, template }
      : from.kind === 'dashboard'
        ? { dashboard: from.dashboard, filters: from.filters, title }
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
