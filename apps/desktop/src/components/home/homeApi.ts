/** Home page API: Ask sessions (/api/ask), recent items (/api/home/recent) and activity (/api/activity). */
import { api } from '../../lib/api';
import type { EngineGraph, RunState } from '../flow/flowApi';

export type AskStatus = 'planning' | 'running' | 'repairing' | 'explaining' | 'done' | 'error' | 'cancelled';
export const ACTIVE: AskStatus[] = ['planning', 'running', 'repairing', 'explaining'];

export interface AskNode {
  id: string; type: string; position?: { x: number; y: number };
  data: { label?: string; params: Record<string, unknown> };
}
export interface AskSession {
  id: string; question: string; dataset_ids: string[]; created: number; updated: number;
  origin: 'question' | 'suggestion'; status: AskStatus; title: string; summary: string;
  graph: { nodes: AskNode[]; edges: EngineGraph['edges'] } | null;
  why: Record<string, string>; answer_nodes: string[];
  run_id: string | null; run: RunState | null; attempts: number;
  answer: string; caveats: string[]; backend: string; error: string | null;
  log: { t: number; text: string }[];
  tailor?: { tool: string; name: string; request: string }[];
}
export type AskBrief = Pick<AskSession, 'id' | 'question' | 'title' | 'status' | 'created' | 'updated' | 'origin' | 'dataset_ids' | 'error'>;

export interface Suggestion {
  id: string; kind: 'by_category' | 'trend' | 'correlation' | 'outliers' | 'segments' | 'distribution';
  title: string; dataset_id: string; dataset_name: string;
  plan: { summary: string; nodes: { id: string; type: string }[] };
}

export type RecentKind = 'dataset' | 'sheet' | 'dashboard' | 'pipeline' | 'ask' | 'paper' | 'build'
  | 'reference' | 'tool';      // a plugin knowledge-bank reference; a pack tool (ref.pack names its pack)
export interface RecentItem {
  kind: RecentKind; id: string; title: string; subtitle: string; updated_at: string;
  status: string | null; ref: Record<string, string>;
}

export interface Span { name: string; status: string; start: number | null; end: number | null; duration_ms: number | null; detail: string }
export interface Activity {
  kind: 'run' | 'ask' | 'paper' | 'build'; id: string; title: string; status: string;
  start: number | null; end: number | null; spans: Span[];
}

export const askApi = {
  status: () => api<{ llm: string[]; can_plan: boolean; asr_model: string }>('/api/ask/status'),
  suggestions: (datasetId?: string) =>
    api<Suggestion[]>(`/api/ask/suggestions${datasetId ? `?dataset_id=${encodeURIComponent(datasetId)}` : ''}`),
  ask: (body: { question?: string; dataset_ids?: string[]; suggestion_id?: string }) =>
    api<AskSession>('/api/ask', { method: 'POST', body: JSON.stringify(body) }),
  list: () => api<AskBrief[]>('/api/ask'),
  get: (id: string) => api<AskSession>(`/api/ask/${id}`),
  cancel: (id: string) => api<{ cancelled: boolean }>(`/api/ask/${id}/cancel`, { method: 'POST' }),
  remove: (id: string) => api<{ deleted: string }>(`/api/ask/${id}`, { method: 'DELETE' }),
  transcribe: (audio: Blob) =>
    api<{ text: string; language: string; model: string }>('/api/ask/transcribe',
      { method: 'POST', body: audio, headers: { 'Content-Type': audio.type || 'audio/webm' } }),
};

export const homeApi = {
  recent: (limit = 16) => api<RecentItem[]>(`/api/home/recent?limit=${limit}`),
  activity: (limit = 40) => api<Activity[]>(`/api/activity?limit=${limit}`),
};

/** "3 min ago" style time for ISO strings or epoch seconds. */
export function ago(t: string | number | null | undefined): string {
  if (t === null || t === undefined || t === '') return '';
  const ms = typeof t === 'number' ? t * 1000 : Date.parse(t);
  if (Number.isNaN(ms)) return '';
  const s = Math.max(0, (Date.now() - ms) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 86400 * 30) return `${Math.floor(s / 86400)} d ago`;
  return new Date(ms).toLocaleDateString();
}
