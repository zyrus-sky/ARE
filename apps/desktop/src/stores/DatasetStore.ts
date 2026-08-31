/**
 * Datasets from the backend catalog (/api/datasets). Pages read from here instead of hardcoded lists;
 * call refresh() after imports, edits or deletions.
 */
import { create } from 'zustand';
import type { DatasetInfo } from '../../../../packages/types/src/dataset';
import { datasets as datasetsApi } from '../lib/api';

interface DatasetState {
  datasets: DatasetInfo[];
  loaded: boolean;
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
  byId: (id: string | null | undefined) => DatasetInfo | undefined;
  upsert: (d: DatasetInfo) => void;
  drop: (id: string) => void;
}

export const useDatasetStore = create<DatasetState>((set, get) => ({
  datasets: [],
  loaded: false,
  loading: false,
  error: null,
  refresh: async () => {
    set({ loading: true });
    try {
      const list = await datasetsApi.list();
      set({ datasets: list, loaded: true, loading: false, error: null });
    } catch (e) {
      set({ loading: false, loaded: true, error: (e as Error).message });
    }
  },
  byId: id => (id ? get().datasets.find(d => d.id === id) : undefined),
  upsert: d => set(s => ({ datasets: [d, ...s.datasets.filter(x => x.id !== d.id)] })),
  drop: id => set(s => ({ datasets: s.datasets.filter(d => d.id !== id) })),
}));
