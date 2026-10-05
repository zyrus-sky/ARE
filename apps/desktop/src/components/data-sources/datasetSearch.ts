import type { DatasetInfo } from '../../../../../packages/types/src/dataset';

/** The Data page's search: a dataset matches by its name, description, a tag or a column name. */
export function matchesDataset(d: DatasetInfo, query: string): boolean {
  const q = query.trim().toLowerCase();
  return !q || d.name.toLowerCase().includes(q) || d.description.toLowerCase().includes(q)
    || d.tags.some(t => t.toLowerCase().includes(q)) || d.columns.some(c => c.name.toLowerCase().includes(q));
}
