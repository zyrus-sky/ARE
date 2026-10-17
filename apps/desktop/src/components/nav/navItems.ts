/** The app's pages and how the sidebar groups them. */
import {
  BarChart3, BookOpen, Boxes, Database, GitBranch, Globe, Grid2x2, Home, Layers, Network, Package, Puzzle, type LucideIcon,
} from 'lucide-react';

export type AppPage =
  | 'bi_home'
  | 'canvas'
  | 'globe'
  | 'bi_authoring'
  | 'grid'
  | 'dashboard'
  | 'data_sources'
  | 'library'
  | 'plugins'
  | 'packs'
  | 'map'
  | 'investigate';

export interface NavItem { page: AppPage; icon: LucideIcon; label: string; hint: string }

export const NAV_GROUPS: { label: string | null; items: NavItem[] }[] = [
  { label: null, items: [{ page: 'bi_home', icon: Home, label: 'Home', hint: 'Ask, recent work, suggestions' }] },
  { label: 'Analyse', items: [
    { page: 'canvas', icon: GitBranch, label: 'Canvas', hint: 'Build and run pipelines' },
    { page: 'data_sources', icon: Database, label: 'Data', hint: 'Datasets and imports' },
    { page: 'grid', icon: Grid2x2, label: 'Grid', hint: 'Browse a dataset as a table' },
    { page: 'bi_authoring', icon: BarChart3, label: 'Authoring', hint: 'Charts and sheets' },
    { page: 'dashboard', icon: Layers, label: 'Dashboards', hint: 'Pinned charts' },
    { page: 'globe', icon: Globe, label: 'Globe', hint: 'Geographic data' },
  ] },
  { label: 'Research', items: [
    { page: 'investigate', icon: Boxes, label: 'Investigate', hint: 'Things you study, their sources and what runs on them' },
    { page: 'library', icon: BookOpen, label: 'Library', hint: 'Papers, builds and paper blocks' },
    { page: 'map', icon: Network, label: 'Map', hint: 'Datasets, papers and pipelines by similarity' },
    { page: 'packs', icon: Package, label: 'Packs', hint: 'Verified domain tools and templates' },
    { page: 'plugins', icon: Puzzle, label: 'Plugins', hint: 'Installed plugins' },
  ] },
];
