/** Domain packs and templates (/api/packs, /api/templates; services/packs/api.py). */
import { api } from '../../lib/api';

export interface Reference { text: string; url?: string | null }
export interface ModelInfo { name: string; source: string; license: string; notes: string }
export interface PackPort { name: string; type: string; doc: string; optional: boolean }
export interface PackParam {
  name: string; type: string; label: string; default: unknown; choices: string[] | null;
  min: number | null; max: number | null; port: string | null; required: boolean; doc: string;
}
export interface TestCase { case: string; status: 'pass' | 'fail'; problems: string[]; description: string; seconds: number }
export interface PackTool {
  id: string; key: string; name: string; description: string; runtime: string; inputs: PackPort[]; outputs: PackPort[];
  params: PackParam[]; references: Reference[]; tags: string[]; trust: 'tested' | 'failed' | 'untested';
  tests: TestCase[]; tested_at: string | null;
}
export interface PackRuntime {
  id: string; description: string; models: ModelInfo[]; requirements: string[];
  status: string | null; image: string | null; built_at: string | null; error: string | null; duration_s: number | null; assets: number;
}
export interface Pack {
  id: string; name: string; version: string; domain: string; description: string; icon: string; color: string; license: string;
  gated_models: ModelInfo[]; runtimes: PackRuntime[]; tools: PackTool[]; errors: string[];
  templates: { id: string; name: string; description: string }[]; playbook?: string;
}
export interface PackJob {
  id: string; kind: 'runtime' | 'test'; pack: string; target: string; status: 'queued' | 'running' | 'done' | 'failed';
  log: { t: number; text: string }[]; result: Record<string, unknown> | null; error: string | null; created_at: string; updated_at: string;
}

export interface TemplateInput {
  key: string; label: string; kind: 'dataset' | 'folder' | 'column' | 'columns' | 'number' | 'text' | 'select';
  targets: { node: string; param: string; as_list: boolean }[]; from_input: string | null; data_type: string | null;
  default: unknown; choices: string[] | null; help: string; required: boolean;
}
export interface TemplateSummary {
  id: string; name: string; description: string; category: string; inputs: TemplateInput[]; answer: string[];
  references: Reference[]; pack: string; pack_name: string; icon: string; nodes: number; ready: boolean; missing: string[];
}
export interface TemplateNode { id: string; type: string; position: { x: number; y: number }; data: { label?: string; params: Record<string, unknown> } }
export interface Template extends TemplateSummary {
  graph: { nodes: TemplateNode[]; edges: { id?: string; source: string; sourceHandle: string | null; target: string; targetHandle: string | null }[] };
}

export const packsApi = {
  list: () => api<Pack[]>('/api/packs'),
  get: (id: string) => api<Pack>(`/api/packs/${encodeURIComponent(id)}`),
  build: (pack: string, runtime: string) => api<PackJob>(`/api/packs/${pack}/runtimes/${runtime}/build`, { method: 'POST' }),
  test: (pack: string, tool?: string) => api<PackJob>(`/api/packs/${pack}/test${tool ? `?tool=${encodeURIComponent(tool)}` : ''}`, { method: 'POST' }),
  jobs: () => api<PackJob[]>('/api/packs/jobs?limit=50'),
  templates: () => api<TemplateSummary[]>('/api/templates'),
  template: (id: string) => api<Template>(`/api/templates/${encodeURIComponent(id)}`),
};

/** A template's graph with the user's inputs written into the node parameters it names. */
export function fillTemplate(t: Template, values: Record<string, unknown>): Template['graph'] {
  const nodes = t.graph.nodes.map(n => ({ ...n, data: { ...n.data, params: { ...n.data.params } } }));
  for (const input of t.inputs) {
    const v = values[input.key];
    if (v === undefined || v === '' || v === null) continue;
    for (const tg of input.targets) {
      const node = nodes.find(n => n.id === tg.node);
      if (node) node.data.params[tg.param] = tg.as_list && !Array.isArray(v) ? [v] : v;
    }
  }
  return { nodes, edges: t.graph.edges };
}
