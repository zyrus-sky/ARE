/** Knowledge banks of installed plugins (/api/knowledge, services/orchestrator/knowledge.py). */
import { API_BASE, api } from '../../lib/api';

export interface Reference {
  id: string; plugin: string; plugin_name: string; title: string; type: string;
  url: string | null; path: string | null; available: boolean; tags: string[]; description: string;
}

export const knowledgeApi = {
  list: () => api<Reference[]>('/api/knowledge'),
  fileUrl: (id: string) => `${API_BASE}/api/knowledge/${encodeURIComponent(id)}/file`,
};

/** Where a reference opens: its web address, or its file in the plugin; null when the file is not there. */
export function referenceHref(r: Reference): string | null {
  return r.url ?? (r.path && r.available ? knowledgeApi.fileUrl(r.id) : null);
}
