/** Find data and papers online (/api/find, services/intake/finder.py): agy searches, the host checks each result. */
import type { DatasetInfo } from '../../../../../packages/types/src/dataset';
import { api } from '../../lib/api';

export type FindKind = 'datasets' | 'papers';
export interface FindResult {
  kind: 'dataset' | 'paper'; title: string; description: string; site: string; page_url: string; file_url: string | null;
  format: string | null; license: string | null; coverage: string | null; needs_login: boolean; authors: string[]; year: number | null;
  quote: string; verified: boolean; note: string; size: number | null; content_type: string | null; importable: boolean; imported: string[];
}
export interface FindStage { key: string; label: string; state: 'pending' | 'running' | 'done' | 'failed' | 'skipped'; detail: string | null; started: number | null; finished: number | null; done?: number; total?: number }
export interface FindJob {
  id: string; query: string; kind: FindKind; status: 'running' | 'done' | 'failed'; stages: FindStage[]; results: FindResult[];
  backend: string; error: string | null; created_at: string; updated_at: string;
}

/** What a dataset result carries when it is dragged onto the Canvas. */
export const FIND_MIME = 'application/x-are-find-dataset';
export interface DraggedDataset { job: string; index: number; title: string }

export const findApi = {
  start: (query: string, kind: FindKind) => api<FindJob>('/api/find', { method: 'POST', body: JSON.stringify({ query, kind }) }),
  get: (id: string) => api<FindJob>(`/api/find/${id}`),
  recent: () => api<FindJob[]>('/api/find?limit=30'),
  importResult: (job: string, index: number) => api<DatasetInfo[]>(`/api/find/${job}/results/${index}/import`, { method: 'POST' }),
};

export function formatBytes(n: number | null): string {
  if (n == null) return 'size not stated';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(n < 10 * 1024 ? 1 : 0)} KB`;
  return `${(n / 1024 / 1024).toFixed(n < 10 * 1024 * 1024 ? 1 : 0)} MB`;
}
