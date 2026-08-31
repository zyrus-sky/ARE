/** Canvas engine API (/api/flow): node catalog, runs, outputs, saved pipelines, export. */
import type { ColumnInfo, DatasetInfo, QueryResult } from '../../../../../packages/types/src/dataset';
import { api } from '../../lib/api';

export type PortType = 'table' | 'model' | 'text' | 'json' | 'chart' | 'report' | 'any';
export type ParamType = 'string' | 'text' | 'number' | 'integer' | 'boolean' | 'select' | 'column' | 'columns' | 'dataset'
  | 'expression' | 'code' | 'json' | 'conditions' | 'aggregations' | 'mapping';

export interface PortSpec { id: string; label: string; type: PortType; optional: boolean }
export interface ParamSpec {
  key: string; label: string; type: ParamType; default: unknown; options: unknown[] | null;
  required: boolean; help: string; port: string;
}
export interface NodeSpec {
  id: string; label: string; category: string; description: string; icon: string;
  inputs: PortSpec[]; outputs: PortSpec[]; params: ParamSpec[];
}

export type NodeStatus = 'pending' | 'running' | 'done' | 'cached' | 'error' | 'skipped' | 'cancelled';
export interface OutputSummary { kind: PortType; columns: ColumnInfo[]; rows: number | null; value: unknown }
export interface NodeState {
  status: NodeStatus; key: string | null; duration_ms: number | null; error: string | null;
  logs: string[]; queries: string[]; outputs: Record<string, OutputSummary>;
}
export interface RunState {
  id: string; status: 'running' | 'done' | 'error' | 'cancelled'; target: string | null;
  started: number; finished: number | null; states: Record<string, NodeState>;
}

/** What the backend executes: catalog node ids and parameters only. */
export interface EngineGraph {
  nodes: { id: string; type: string; data: { params: Record<string, unknown>; label?: string } }[];
  edges: { source: string; sourceHandle: string | null; target: string; targetHandle: string | null }[];
}

export interface SavedPipeline { id?: string; name: string; description?: string; graph: unknown; updated_at?: string }

export const flowApi = {
  catalog: () => api<NodeSpec[]>('/api/flow/nodes'),
  start: (graph: EngineGraph, target?: string | null, useCache = true) =>
    api<RunState>('/api/flow/runs', { method: 'POST', body: JSON.stringify({ graph, target: target ?? null, use_cache: useCache }) }),
  run: (id: string) => api<RunState>(`/api/flow/runs/${id}`),
  cancel: (id: string) => api<{ cancelled: string }>(`/api/flow/runs/${id}/cancel`, { method: 'POST' }),
  output: (key: string, port: string, limit = 100, offset = 0) =>
    api<{ kind: 'table'; table: QueryResult } | { kind: Exclude<PortType, 'table'>; value: unknown }>(
      `/api/flow/outputs/${key}?port=${encodeURIComponent(port)}&limit=${limit}&offset=${offset}`),
  saveOutput: (key: string, port: string, name: string) =>
    api<DatasetInfo>(`/api/flow/outputs/${key}/save-dataset`, { method: 'POST', body: JSON.stringify({ port, name }) }),
  schema: (graph: EngineGraph, nodeId: string) =>
    api<{ columns: Record<string, ColumnInfo[]>; states: Record<string, { status: string; error: string | null }> }>(
      '/api/flow/schema', { method: 'POST', body: JSON.stringify({ graph, node_id: nodeId }) }),
  pipelines: () => api<{ id: string; name: string; description: string; updated_at: string; nodes: number }[]>('/api/flow/pipelines'),
  pipeline: (id: string) => api<SavedPipeline>(`/api/flow/pipelines/${id}`),
  savePipeline: (p: SavedPipeline) => api<SavedPipeline>('/api/flow/pipelines', { method: 'POST', body: JSON.stringify(p) }),
  deletePipeline: (id: string) => api<{ deleted: string }>(`/api/flow/pipelines/${id}`, { method: 'DELETE' }),
  exportScript: (graph: EngineGraph, name: string, runId?: string | null) =>
    api<string>('/api/flow/export', { method: 'POST', body: JSON.stringify({ graph, name, run_id: runId ?? null }) }),
};

/** Whether an output port can feed an input port. */
export function compatible(out: PortType, inp: PortType): boolean {
  return inp === 'any' || out === inp || (inp === 'text' && out === 'report');
}

/** Category colours, in the order the palette lists categories (the order a pipeline usually flows). */
export const CATEGORY_COLORS: Record<string, string> = {
  'Input / output': '#fbbf24', Transform: '#38bdf8', Combine: '#22d3ee', Statistics: '#a78bfa', 'Machine learning': '#f472b6',
  Text: '#34d399', Simulation: '#fb923c', AI: '#e879f9', Visualise: '#60a5fa',
};
