/** Research objects (/api/objects; services/objects, implementation_plan.md §22.1). */
import { API_BASE, api } from '../../lib/api';

export interface Provenance { kind: 'user' | 'block_run' | 'connector' | 'import'; run_id?: string; block_id?: string; source?: string; at: string }
export interface ObjProperty { value: unknown; type: string | null; provenance: Provenance; versions: number }
export interface ResearchObj {
  id: string; type: string; label: string; created_at: string; updated_at: string; properties: Record<string, ObjProperty>;
}
export interface ObjLink {
  id: string; type: string; from: string; to: string; provenance: Provenance; direction: 'in' | 'out';
  other: { id: string; label: string; type: string } | null;
}
export interface ObjRun {
  id: string; node: string; label: string; run_id: string | null; status: 'running' | 'done' | 'failed'; error: string | null;
  started: string; finished: string | null; written: string[];
}
export interface ObjAction {
  node: string; label: string; category: string; trust: string; description: string;
  /** a connector fetches data for the object; ``fills`` names the object properties that fill its settings */
  kind?: 'connector'; fills?: Record<string, string>;
  inputs: Record<string, { property: string; converter?: string; converter_label?: string }>;
  outputs: { id: string; label: string; type: string; data_type: string | null }[];
}
export interface ObjDetail extends ResearchObj { links: ObjLink[]; runs: ObjRun[]; actions: ObjAction[] }
export interface ObjTypeDef {
  name: string; label: string; declared_by: string;
  properties: { name: string; type: string; doc: string }[]; links: { name: string; to_type: string }[];
}
export interface HistoryEntry { name: string; type: string | null; value: unknown; provenance: Provenance; at: string }

/** An index or change GeoTIFF of an object, coloured for the Globe lens (/api/objects/{id}/rasters). */
export interface ObjRaster {
  property: string; name: string; role: 'index' | 'before' | 'after' | 'change'; index: string;
  scene: string | null; datetime: string | null; corners: [number, number][]; width: number; height: number;
  mean: number | null; clear: number; legend: { min: number; max: number; stops: string[] };
}

/** Data types whose values are folders of files (packages/types/src/data.ts). */
export const FILE_TYPES = ['Image2D', 'Volume', 'LabelMap', 'Raster', 'Geometry', 'Sequence', 'Structure', 'Audio', 'Document'];
export const PLAIN_TYPES = ['string', 'number', 'boolean', 'date', 'url'];

const json = (b: unknown) => ({ method: 'POST', body: JSON.stringify(b) });
const enc = encodeURIComponent;

export const objectsApi = {
  types: () => api<ObjTypeDef[]>('/api/objects/types'),
  list: (type?: string, q?: string) =>
    api<ResearchObj[]>(`/api/objects?${new URLSearchParams({ ...(type ? { type } : {}), ...(q ? { q } : {}) })}`),
  get: (id: string) => api<ObjDetail>(`/api/objects/${enc(id)}`),
  create: (type: string, label: string, properties: Record<string, unknown> = {}) => api<ResearchObj>('/api/objects', json({ type, label, properties })),
  edit: (id: string, body: { label?: string; properties?: Record<string, unknown> }) =>
    api<ObjDetail>(`/api/objects/${enc(id)}`, { method: 'PATCH', body: JSON.stringify(body) }),
  remove: (id: string) => api<{ deleted: string }>(`/api/objects/${enc(id)}`, { method: 'DELETE' }),
  history: (id: string, name?: string) => api<HistoryEntry[]>(`/api/objects/${enc(id)}/history${name ? `?name=${enc(name)}` : ''}`),
  link: (id: string, type: string, to: string) => api<ObjLink>(`/api/objects/${enc(id)}/links`, json({ type, to })),
  unlink: (linkId: string) => api<{ deleted: string }>(`/api/objects/links/${enc(linkId)}`, { method: 'DELETE' }),
  run: (id: string, node: string, params: Record<string, unknown> = {}) => api<{ run: string }>(`/api/objects/${enc(id)}/actions`, json({ node, params })),
  fromDataset: (body: { dataset_id: string; type: string; label_field?: string; rows?: number[] }) =>
    api<ResearchObj[]>('/api/objects/from-dataset', json(body)),
  fromPaper: (intakeJobId: string) => api<ResearchObj>('/api/objects/from-paper', json({ intake_job_id: intakeJobId })),
  files: (id: string, prop: string) => api<{ name: string; bytes: number }[]>(`/api/objects/${enc(id)}/files/${enc(prop)}`),
  fileUrl: (id: string, prop: string, name: string) =>
    `${API_BASE}/api/objects/${enc(id)}/files/${enc(prop)}/${name.split('/').map(enc).join('/')}`,
  rasters: (id: string) => api<ObjRaster[]>(`/api/objects/${enc(id)}/rasters`),
  rasterUrl: (id: string, prop: string, name: string) =>
    `${API_BASE}/api/objects/${enc(id)}/raster/${enc(prop)}/${name.split('/').map(enc).join('/')}`,
  fromFolder: (body: { folder: string; type: string; label: string; property: string; data_type: string; object_id?: string }) =>
    api<ResearchObj>('/api/objects/from-folder', json(body)),
};

/** Who or what a property value came from, in words. */
export function provenanceText(p: Provenance): string {
  const day = p.at ? p.at.slice(0, 10) : '';
  if (p.kind === 'user') return `you · ${day}`;
  if (p.kind === 'import') return `imported from ${p.source ?? 'a file'} · ${day}`;
  if (p.kind === 'block_run') return `made by ${p.source?.replace(/^(block|tool):/, '') ?? 'a run'}${p.run_id ? ` (run ${p.run_id})` : ''} · ${day}`;
  return `${p.source ?? 'a connector'} · ${day}`;
}

/** A value typed in a form: a number when it reads as one, true/false, otherwise text. */
export function parseValue(text: string): unknown {
  const t = text.trim();
  if (/^-?\d+(\.\d+)?(e-?\d+)?$/i.test(t)) return Number(t);
  if (t === 'true' || t === 'false') return t === 'true';
  return t;
}

const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : typeof v === 'string' && v.trim() && Number.isFinite(Number(v)) ? Number(v) : null);

/** [longitude, latitude] of an object with lat/lon (or latitude/longitude) properties, else null. */
export function locate(o: ResearchObj): [number, number] | null {
  const lat = num(o.properties.lat?.value ?? o.properties.latitude?.value);
  const lon = num(o.properties.lon?.value ?? o.properties.lng?.value ?? o.properties.longitude?.value);
  return lat != null && lon != null && Math.abs(lat) <= 90 && Math.abs(lon) <= 180 ? [lon, lat] : null;
}

