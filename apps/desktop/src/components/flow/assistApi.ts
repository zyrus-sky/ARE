/** Canvas assistant API (/api/assist, services/flow/assist.py) and the paper intake it builds on (/api/intake). */
import type { IntakeJob } from '../../../../../packages/types/src/block';
import { api } from '../../lib/api';
import type { NodeState } from './flowApi';

export type StageState = 'pending' | 'running' | 'done' | 'failed' | 'skipped';
export interface AssistStage {
  key: 'paper' | 'plan' | 'check' | 'test' | 'fix'; label: string; state: StageState; detail: string | null;
  started: number | null; finished: number | null; done?: number; total?: number; run_id?: string;
}
export interface PlanNode { id: string; type: string; position?: { x: number; y: number }; data: { label?: string; params: Record<string, unknown> } }
export interface PlanEdge { id?: string; source: string; sourceHandle: string | null; target: string; targetHandle: string | null }
export interface AssistChange {
  title: string; summary: string; graph: { nodes: PlanNode[]; edges: PlanEdge[] }; why: Record<string, string>;
  added: string[]; changed: string[]; removed: string[]; notes: string[]; gaps: string[];
  tailor: { tool: string; name: string; request: string }[]; tested: boolean; run_id: string | null;
}
export interface AssistTurn {
  id: string; message: string; created: number; status: 'working' | 'done' | 'error' | 'cancelled'; stages: AssistStage[];
  reply: string; change: AssistChange | null; paper: { job_id: string; title: string } | null; backend: string;
  error: string | null; finished: number | null;
  gap_jobs: { gap: string; job_id: string | null; error?: string }[];   // missing steps being implemented (§18)
  for_job: string | null;                                              // this turn placed that method job's node
}
export interface Conversation { id: string; created: number; updated: number; dataset_ids: string[]; turns: AssistTurn[] }

export interface SendRequest {
  message: string;
  graph: { nodes: PlanNode[]; edges: PlanEdge[] };
  states?: Record<string, Pick<NodeState, 'status' | 'error' | 'outputs'>> | null;
  conversation_id?: string | null;
  dataset_ids?: string[] | null;
  paper_job?: string | null;
  implement_gaps?: boolean;
  for_job?: string | null;
}

export const assistApi = {
  send: (body: SendRequest) => api<Conversation>('/api/assist', { method: 'POST', body: JSON.stringify(body) }),
  get: (id: string) => api<Conversation>(`/api/assist/${id}`),
  cancel: (id: string) => api<{ cancelled: boolean }>(`/api/assist/${id}/cancel`, { method: 'POST' }),
  remove: (id: string) => api<{ deleted: string }>(`/api/assist/${id}`, { method: 'DELETE' }),
};

/** Library intake: a paper from a link (arXiv, DOI, GitHub, title) or an uploaded PDF. */
export const intakeApi = {
  fromQuery: (query: string) => api<IntakeJob>('/api/intake', { method: 'POST', body: JSON.stringify({ query }) }),
  fromPdf: (file: File) => api<IntakeJob>('/api/intake/pdf', {
    method: 'POST', body: file, headers: { 'Content-Type': 'application/pdf', 'X-Filename': file.name.slice(0, 200) },
  }),
  list: () => api<IntakeJob[]>('/api/intake?limit=40'),
};

/** The paper's title once intake found it, else what the user gave. */
export function paperTitle(job: IntakeJob): string {
  return job.readiness?.paper?.title ?? job.query;
}

/** Whether text looks like a paper reference ARE can resolve (arXiv, DOI, GitHub, Hugging Face, a PDF link). */
export function looksLikePaper(text: string): boolean {
  const t = text.trim();
  return /arxiv\.org\/(abs|pdf)\/|^\d{4}\.\d{4,5}(v\d+)?$|^10\.\d{4,9}\/\S+|doi\.org\/10\.|github\.com\/[\w.-]+\/[\w.-]+|huggingface\.co\/|\.pdf(\?|$)/i.test(t);
}
