/**
 * Backend client. Paths go through the Vite proxy (/api → :8000) unless VITE_ARE_API is set.
 * Mutating requests carry X-ARE-Client: a custom header forces a CORS preflight, so other web pages cannot
 * trigger them on the local server.
 */
import type {
  DatasetInfo, ImportResult, QueryResult, QuerySpec, CalculatedField, DashboardSpec, QueryFilter, SheetResult, SheetSpec,
} from '../../../../packages/types/src/dataset';

export const API_BASE: string = (import.meta.env.VITE_ARE_API as string | undefined) ?? '';
const CLIENT_HEADER = { 'X-ARE-Client': 'desktop' };

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}

async function parse<T>(res: Response): Promise<T> {
  const text = await res.text();
  const body = text ? (() => { try { return JSON.parse(text); } catch { return text; } })() : null;
  if (!res.ok) {
    const detail = body && typeof body === 'object' && 'detail' in body ? (body as { detail: unknown }).detail : body;
    throw new ApiError(res.status, typeof detail === 'string' ? detail : `HTTP ${res.status}`);
  }
  return body as T;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? 'GET').toUpperCase();
  const headers: Record<string, string> = { ...(init.headers as Record<string, string> | undefined) };
  if (method !== 'GET') Object.assign(headers, CLIENT_HEADER);
  if (init.body && typeof init.body === 'string' && !headers['Content-Type']) headers['Content-Type'] = 'application/json';
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { ...init, method, headers });
  } catch {
    throw new ApiError(0, 'Backend offline — start the ARE orchestrator');
  }
  return parse<T>(res);
}

const json = (body: unknown) => JSON.stringify(body);

/** Upload with progress (fetch has no upload progress events). */
export function uploadWithProgress<T = ImportResult>(path: string, form: FormData, onProgress?: (fraction: number) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', `${API_BASE}${path}`);
    xhr.setRequestHeader('X-ARE-Client', 'desktop');
    xhr.upload.onprogress = e => { if (e.lengthComputable) onProgress?.(e.loaded / e.total); };
    xhr.onload = () => {
      let body: unknown = null;
      try { body = JSON.parse(xhr.responseText); } catch { body = xhr.responseText; }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as T);
      else reject(new ApiError(xhr.status, (body as { detail?: string })?.detail ?? `HTTP ${xhr.status}`));
    };
    xhr.onerror = () => reject(new ApiError(0, 'Backend offline — start the ARE orchestrator'));
    xhr.send(form);
  });
}

export interface ImportRequest {
  kind: 'file' | 'folder' | 'url' | 'database';
  path?: string; url?: string; database?: string; table?: string; query?: string; sheet?: string;
  name?: string; tags?: string[];
}

export const datasets = {
  list: (params: { q?: string; kind?: string; tag?: string } = {}) => {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][]).toString();
    return api<DatasetInfo[]>(`/api/datasets${qs ? `?${qs}` : ''}`);
  },
  stats: () => api<{ datasets: number; rows: number; bytes: number }>('/api/datasets/stats'),
  get: (id: string) => api<DatasetInfo>(`/api/datasets/${encodeURIComponent(id)}`),
  preview: (id: string, limit = 100, offset = 0) =>
    api<QueryResult>(`/api/datasets/${encodeURIComponent(id)}/preview?limit=${limit}&offset=${offset}`),
  update: (id: string, patch: { name?: string; description?: string; tags?: string[] }) =>
    api<DatasetInfo>(`/api/datasets/${encodeURIComponent(id)}`, { method: 'PATCH', body: json(patch) }),
  remove: (id: string) => api<{ deleted: string }>(`/api/datasets/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  refresh: (id: string, database?: string) =>
    api<DatasetInfo>(`/api/datasets/${encodeURIComponent(id)}/refresh${database ? `?database=${encodeURIComponent(database)}` : ''}`,
      { method: 'POST' }),
  upload: (files: File[], opts: { name?: string; tags?: string[] } = {}, onProgress?: (f: number) => void) => {
    const form = new FormData();
    files.forEach(f => form.append('files', f, f.name));
    if (opts.name) form.append('name', opts.name);
    if (opts.tags?.length) form.append('tags', opts.tags.join(','));
    return uploadWithProgress('/api/datasets/upload', form, onProgress);
  },
  importSource: (req: ImportRequest) => api<ImportResult>('/api/datasets/import', { method: 'POST', body: json(req) }),
  inspect: (req: { path?: string; database?: string }) =>
    api<{ format?: string; sheets?: string[]; tables?: string[] }>('/api/datasets/inspect', { method: 'POST', body: json(req) }),
  loadSamples: () => api<{ datasets: DatasetInfo[] }>('/api/datasets/samples', { method: 'POST' }),
  exportUrl: (id: string, format: 'csv' | 'parquet' | 'xlsx' | 'json') =>
    `${API_BASE}/api/datasets/${encodeURIComponent(id)}/export?format=${format}`,
};

export const queries = {
  run: (spec: QuerySpec) => api<QueryResult>('/api/query', { method: 'POST', body: json(spec) }),
  checkExpr: (dataset_id: string, expr: string, earlier: CalculatedField[] = []) =>
    api<{ ok: boolean; type?: string; role?: 'dimension' | 'measure'; error?: string }>(
      '/api/query/check-expr', { method: 'POST', body: json({ dataset_id, expr, earlier }) }),
};

export const sheets = {
  list: (datasetId?: string) => api<SheetSpec[]>(`/api/sheets${datasetId ? `?dataset_id=${encodeURIComponent(datasetId)}` : ''}`),
  get: (id: string) => api<SheetSpec>(`/api/sheets/${encodeURIComponent(id)}`),
  save: (sheet: SheetSpec) => api<SheetSpec>('/api/sheets', { method: 'POST', body: json(sheet) }),
  remove: (id: string) => api<{ deleted: string }>(`/api/sheets/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  run: (sheet: SheetSpec, filters: QueryFilter[] = []) =>
    api<SheetResult>('/api/sheets/run', { method: 'POST', body: json({ sheet, filters }) }),
  runSaved: (id: string, filters: QueryFilter[] = []) =>
    api<SheetResult>(`/api/sheets/${encodeURIComponent(id)}/run`, { method: 'POST', body: json({ filters }) }),
  suggest: (datasetId: string) => api<SheetSpec>(`/api/sheets/suggest/${encodeURIComponent(datasetId)}`),
  saveAsDataset: (sheet: SheetSpec, name: string, description = '') =>
    api<DatasetInfo>('/api/sheets/save-as-dataset', { method: 'POST', body: json({ sheet, name, description }) }),
};

export const dashboards = {
  list: () => api<DashboardSpec[]>('/api/dashboards'),
  get: (id: string) => api<DashboardSpec>(`/api/dashboards/${encodeURIComponent(id)}`),
  save: (d: DashboardSpec) => api<DashboardSpec>('/api/dashboards', { method: 'POST', body: json(d) }),
  remove: (id: string) => api<{ deleted: string }>(`/api/dashboards/${encodeURIComponent(id)}`, { method: 'DELETE' }),
};

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let v = n / 1024, i = 0;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v < 10 ? 1 : 0)} ${units[i]}`;
}

export function formatCount(n: number): string {
  return n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e4 ? `${(n / 1e3).toFixed(0)}K` : n.toLocaleString();
}
