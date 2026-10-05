/** Canvas engine API (/api/flow): node catalog, runs, outputs, saved pipelines, export. */
import type { ColumnInfo, DatasetInfo, QueryResult } from '../../../../../packages/types/src/dataset';
import { api, uploadWithProgress } from '../../lib/api';

export type PortType = 'table' | 'model' | 'text' | 'json' | 'chart' | 'report' | 'files' | 'any';
export type ParamType = 'string' | 'text' | 'number' | 'integer' | 'boolean' | 'select' | 'column' | 'columns' | 'dataset'
  | 'expression' | 'code' | 'json' | 'conditions' | 'aggregations' | 'mapping';

/** A pipeline output table that has coordinates (GET /api/flow/geo-outputs). */
export interface GeoOutput {
  key: string; port: string; label: string; run_id: string; source: string; finished: number | null;
  rows: number | null; columns: { name: string; type: string; role?: string }[]; lat: string; lon: string;
}

/** data_type: for files ports, what the files hold (Image2D, Volume, Audio, …: packages/types/src/data.ts). */
export interface PortSpec { id: string; label: string; type: PortType; optional: boolean; data_type?: string | null }
export interface ParamSpec {
  key: string; label: string; type: ParamType; default: unknown; options: unknown[] | null;
  required: boolean; help: string; port: string;
}
export interface NodeSpec {
  id: string; label: string; category: string; description: string; icon: string;
  inputs: PortSpec[]; outputs: PortSpec[]; params: ParamSpec[];
  version?: string; badge?: { trust: string; block_id?: string; tool?: string } | null;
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
  /** Files for the File folder and Transcribe nodes; returns the folder on the ARE computer that now holds them.
   *  ``relativePath`` keeps a folder upload's subfolders. */
  uploadFiles: (files: File[], onProgress?: (fraction: number) => void) => {
    const form = new FormData();
    for (const f of files) {
      form.append('files', f, f.name);
      form.append('paths', (f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name);
    }
    return uploadWithProgress<{ folder: string; files: number; bytes: number }>('/api/flow/uploads', form, onProgress);
  },
  start: (graph: EngineGraph, target?: string | null, useCache = true) =>
    api<RunState>('/api/flow/runs', { method: 'POST', body: JSON.stringify({ graph, target: target ?? null, use_cache: useCache }) }),
  run: (id: string) => api<RunState>(`/api/flow/runs/${id}`),
  cancel: (id: string) => api<{ cancelled: string }>(`/api/flow/runs/${id}/cancel`, { method: 'POST' }),
  output: (key: string, port: string, limit = 100, offset = 0) =>
    api<{ kind: 'table'; table: QueryResult } | { kind: Exclude<PortType, 'table'>; value: unknown }>(
      `/api/flow/outputs/${key}?port=${encodeURIComponent(port)}&limit=${limit}&offset=${offset}`),
  /** recent table outputs with latitude/longitude columns, for Globe layers */
  geoOutputs: () => api<GeoOutput[]>('/api/flow/geo-outputs'),
  saveOutput: (key: string, port: string, name: string) =>
    api<DatasetInfo>(`/api/flow/outputs/${key}/save-dataset`, { method: 'POST', body: JSON.stringify({ port, name }) }),
  schema: (graph: EngineGraph, nodeId: string) =>
    api<{ columns: Record<string, ColumnInfo[]>; states: Record<string, { status: string; error: string | null }> }>(
      '/api/flow/schema', { method: 'POST', body: JSON.stringify({ graph, node_id: nodeId }) }),
  pipelines: () => api<{ id: string; name: string; description: string; updated_at: string; nodes: number }[]>('/api/flow/pipelines'),
  pipeline: (id: string) => api<SavedPipeline>(`/api/flow/pipelines/${id}`),
  savePipeline: (p: SavedPipeline) => api<SavedPipeline>('/api/flow/pipelines', { method: 'POST', body: JSON.stringify(p) }),
  deletePipeline: (id: string) => api<{ deleted: string }>(`/api/flow/pipelines/${id}`, { method: 'DELETE' }),
  converters: () => api<Converter[]>('/api/flow/converters'),
  exportScript: (graph: EngineGraph, name: string, runId?: string | null) =>
    api<string>('/api/flow/export', { method: 'POST', body: JSON.stringify({ graph, name, run_id: runId ?? null }) }),
};

/** A node that turns one kind of port into another (inserted between mismatched ports). */
export interface Converter {
  node: string; label: string; in_port: string; out_port: string;
  from: { type: PortType; data_type: string | null }; to: { type: PortType; data_type: string | null };
}

const asPort = (p: { type: PortType; data_type: string | null }): PortSpec => ({ id: '', label: '', optional: false, ...p });

/** The converter to put between an output and an input that cannot be connected directly, if any. */
export function findConverter(out: PortSpec, inp: PortSpec, converters: Converter[]): Converter | undefined {
  if (compatible(out, inp)) return undefined;
  return converters.find(c => compatible(out, asPort(c.from)) && compatible(asPort(c.to), inp));
}

/** Whether an output port can feed an input port (files must also hold the same kind of data, when both say). */
export function compatible(out: PortSpec, inp: PortSpec): boolean {
  if (inp.type === 'files' && out.type === 'files') return !inp.data_type || !out.data_type || inp.data_type === out.data_type;
  return inp.type === 'any' || out.type === inp.type || (inp.type === 'text' && out.type === 'report');
}

/** Trust levels of paper blocks (implementation_plan.md S5), best first. */
export const TRUST_STYLE: Record<string, { label: string; color: string; hint: string }> = {
  reproduced: { label: 'Reproduced', color: 'var(--success)', hint: "matched the paper's reported metric" },
  example: { label: 'Example', color: 'var(--success)', hint: "agrees with the repository's own example output or ground truth" },
  tested: { label: 'Tested', color: 'var(--success)', hint: 'passes golden tests with independently known answers' },
  smoke: { label: 'Smoke', color: 'var(--accent)', hint: 'ran on a synthetic input and produced valid output' },
  failed: { label: 'Tests failing', color: 'var(--danger)', hint: 'its golden tests fail: check the Packs page before relying on it' },
  untested: { label: 'Untested', color: 'var(--text-3)', hint: 'golden tests have not run for this version (build its runtime on the Packs page)' },
  modified: { label: 'Modified', color: 'var(--warning)', hint: 'adapter edited since it was last verified' },
  unverified: { label: 'Unverified', color: 'var(--text-3)', hint: 'not verified yet' },
};

/** URL of one file of a files output; preview=true returns a browser-viewable PNG. */
export function outputFileUrl(key: string, port: string, name: string, preview = false): string {
  return `/api/flow/outputs/${key}/file?port=${encodeURIComponent(port)}&name=${encodeURIComponent(name)}${preview ? '&preview=true' : ''}`;
}

/** Category colours, in the order the palette lists categories (the order a pipeline usually flows). */
export const CATEGORY_COLORS: Record<string, string> = {
  // Okabe-Ito data colours (docs/DESIGN.md): shown as a small square marker, never as a tint or a side stripe
  'Input / output': 'var(--viz-7)', Transform: 'var(--viz-1)', Combine: 'var(--viz-6)', Statistics: 'var(--viz-2)',
  'Machine learning': 'var(--viz-5)', Text: 'var(--viz-3)', Simulation: 'var(--viz-4)', AI: 'var(--viz-5)',
  'Paper blocks': 'var(--viz-4)', Visualise: 'var(--viz-3)',
};
