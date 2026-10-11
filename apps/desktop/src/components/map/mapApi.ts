/** The workspace map (/api/map, services/embeddings/workspace_map.py): items placed by how alike their descriptions are. */
import { api } from '../../lib/api';

export type MapKind = 'dataset' | 'paper' | 'pipeline' | 'reference';
export interface MapItem { id: string; kind: MapKind; ref: string; label: string; sublabel: string; skipped: boolean; x: number; y: number }
export interface MapEdge { from: string; to: string; similarity: number; terms: string[] }
export interface WorkspaceMap {
  enabled: boolean; threshold: number; backend: string; items: MapItem[]; edges: MapEdge[];
  neighbours: Record<string, { id: string; similarity: number }[]>;
}

export const mapApi = {
  get: (threshold: number) => api<WorkspaceMap>(`/api/map?threshold=${threshold}`),
  setEnabled: (enabled: boolean) => api<{ enabled: boolean }>('/api/map/settings', { method: 'POST', body: JSON.stringify({ enabled }) }),
  setSkipped: (id: string, skip: boolean) =>
    api<{ id: string; skipped: boolean }>(`/api/map/items/${encodeURIComponent(id)}/skip`, { method: 'POST', body: JSON.stringify({ skip }) }),
};
