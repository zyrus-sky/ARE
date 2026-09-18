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
  tests: TestCase[]; tested_at: string | null; origin: ToolOrigin | null;
}
/** Where a tailored tool came from (tailor.json). */
export interface ToolOrigin { derived_from: string; parent_hash: string; request: string; job: string }
export interface ToolCode { key: string; files: Record<string, string>; lib: Record<string, string>; origin: ToolOrigin | null }
/** An agent-proposed copy of a tool, tested in the sandbox and waiting for the user's review (services/packs/tailor.py). */
export interface TailorJob {
  id: string; tool: string; request: string; status: 'queued' | 'running' | 'review' | 'approved' | 'rejected' | 'failed'; stage: string;
  log: { t: number; text: string }[]; parent_hash: string; variant_id: string | null; name: string | null; summary: string | null;
  kept_cases: string[]; dropped_cases: Record<string, string>; diff: Record<string, string>;
  tests: { status: 'pass' | 'fail' | 'none'; cases: TestCase[] } | null; trust: 'tested' | 'failed' | 'untested' | null;
  image: string | null; backend: string | null; attempts: number; error: string | null; created_at: string; updated_at: string;
}
export interface PackRuntime {
  id: string; description: string; models: ModelInfo[]; requirements: string[];
  language: 'python' | 'r'; r_packages: string[]; cran_snapshot: string | null;
  status: string | null; image: string | null; built_at: string | null; error: string | null; duration_s: number | null; assets: number;
}
export interface Pack {
  id: string; name: string; version: string; domain: string; description: string; icon: string; color: string; license: string;
  gated_models: ModelInfo[]; runtimes: PackRuntime[]; tools: PackTool[]; errors: string[];
  templates: { id: string; name: string; description: string }[]; playbook?: string;
  third_party: boolean; source: { kind: string; url?: string; name?: string; ref?: string; sha256?: string; installed_at?: string } | null;
  playbook_enabled: boolean;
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
  editable: boolean;   // the user's own template (saved from the Canvas), which can be deleted
}
/** A template input proposed from a pipeline (``use``: ticked by default). */
export interface InferredInput extends TemplateInput { use: boolean }
export interface TemplateNode { id: string; type: string; position: { x: number; y: number }; data: { label?: string; params: Record<string, unknown> } }
export interface Template extends TemplateSummary {
  graph: { nodes: TemplateNode[]; edges: { id?: string; source: string; sourceHandle: string | null; target: string; targetHandle: string | null }[] };
}

export const packsApi = {
  inferTemplate: (graph: unknown) => api<InferredInput[]>('/api/templates/infer', { method: 'POST', body: JSON.stringify({ graph }) }),
  saveTemplate: (t: { name: string; description: string; category: string; graph: unknown; inputs: TemplateInput[]; answer?: string[] }) =>
    api<Template>('/api/templates', { method: 'POST', body: JSON.stringify(t) }),
  deleteTemplate: (id: string) => api<{ deleted: string }>(`/api/templates/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  list: () => api<Pack[]>('/api/packs'),
  get: (id: string) => api<Pack>(`/api/packs/${encodeURIComponent(id)}`),
  build: (pack: string, runtime: string) => api<PackJob>(`/api/packs/${pack}/runtimes/${runtime}/build`, { method: 'POST' }),
  test: (pack: string, tool?: string) => api<PackJob>(`/api/packs/${pack}/test${tool ? `?tool=${encodeURIComponent(tool)}` : ''}`, { method: 'POST' }),
  jobs: () => api<PackJob[]>('/api/packs/jobs?limit=50'),
  code: (key: string) => api<ToolCode>(`/api/packs/tools/${encodeURIComponent(key)}/code`),
  tailor: (key: string, request: string) =>
    api<TailorJob>(`/api/packs/tools/${encodeURIComponent(key)}/tailor`, { method: 'POST', body: JSON.stringify({ request }) }),
  tailorJob: (id: string) => api<TailorJob>(`/api/packs/tailor/${id}`),
  tailorJobs: (tool?: string) => api<TailorJob[]>(`/api/packs/tailor?limit=20${tool ? `&tool=${encodeURIComponent(tool)}` : ''}`),
  review: (id: string, decision: 'approve' | 'reject') => api<TailorJob>(`/api/packs/tailor/${id}/${decision}`, { method: 'POST' }),
  installZip: (file: File) => api<Pack>(`/api/packs/install/zip?name=${encodeURIComponent(file.name)}`,
    { method: 'POST', body: file, headers: { 'Content-Type': 'application/zip' } }),
  installGithub: (url: string) => api<Pack>('/api/packs/install/github', { method: 'POST', body: JSON.stringify({ url }) }),
  uninstall: (id: string) => api<{ uninstalled: string }>(`/api/packs/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  setPlaybook: (id: string, enabled: boolean) =>
    api<{ playbook_enabled: boolean }>(`/api/packs/${encodeURIComponent(id)}/playbook`, { method: 'POST', body: JSON.stringify({ enabled }) }),
  removeTool: (key: string) => api<{ removed: string }>(`/api/packs/tools/${encodeURIComponent(key)}`, { method: 'DELETE' }),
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
