/** Command palette (Ctrl/⌘ K): jump to any page, recent item, dataset, pipeline, template, pack tool or plugin
 *  reference, or send the text to Ask.
 *  Keyboard-first: type to filter, ↑ ↓ to move, Enter to open, Esc to close (Nielsen heuristic 7, docs/DESIGN.md). */
import { useEffect, useMemo, useRef, useState } from 'react';
import { BarChart3, BookMarked, BookOpen, Box, CornerDownLeft, Database, GitBranch, Layers, LayoutTemplate, MessageSquare, Wrench, type LucideIcon } from 'lucide-react';
import { useDatasetStore } from '../../stores/DatasetStore';
import { flowApi } from '../flow/flowApi';
import { homeApi, type RecentItem } from '../home/homeApi';
import { NAV_GROUPS, type AppPage } from '../nav/navItems';
import { packsApi, type TemplateSummary } from '../packs/packsApi';
import { knowledgeApi, type Reference } from '../library/knowledgeApi';

interface Entry { key: string; group: string; label: string; detail?: string; search?: string; icon: LucideIcon; run: () => void }

interface Props {
  onClose: () => void;
  onNavigate: (page: AppPage) => void;
  onOpenItem: (item: RecentItem) => void;
  onOpenTemplate: (id: string) => void;
  onAsk: (question: string) => void;
}

const KIND_ICON: Record<RecentItem['kind'], LucideIcon> = {
  dataset: Database, sheet: BarChart3, dashboard: Layers, pipeline: GitBranch, ask: MessageSquare, paper: BookOpen, build: Box,
  reference: BookMarked, tool: Wrench,
};

const item = (kind: RecentItem['kind'], id: string, title: string): RecentItem =>
  ({ kind, id, title, subtitle: '', updated_at: '', status: null, ref: {} });

export function CommandPalette({ onClose, onNavigate, onOpenItem, onOpenTemplate, onAsk }: Props) {
  const [q, setQ] = useState('');
  const [sel, setSel] = useState(0);
  const [recent, setRecent] = useState<RecentItem[]>([]);
  const [pipelines, setPipelines] = useState<{ id: string; name: string; nodes: number }[]>([]);
  const [templates, setTemplates] = useState<TemplateSummary[]>([]);
  const [tools, setTools] = useState<{ key: string; name: string; description: string; pack: string; packName: string; tags: string[] }[]>([]);
  const [refs, setRefs] = useState<Reference[]>([]);
  const { datasets, loaded, refresh } = useDatasetStore();
  const input = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => { input.current?.focus(); }, []);
  useEffect(() => { if (!loaded) refresh(); }, [loaded, refresh]);
  useEffect(() => {
    homeApi.recent(12).then(setRecent).catch(() => undefined);
    flowApi.pipelines().then(setPipelines).catch(() => undefined);
    packsApi.templates().then(setTemplates).catch(() => undefined);
    packsApi.list().then(ps => setTools(ps.flatMap(p => (p.tools ?? []).map(t =>
      ({ key: t.key, name: t.name, description: t.description, pack: p.id, packName: p.name, tags: t.tags ?? [] }))))).catch(() => undefined);
    knowledgeApi.list().then(setRefs).catch(() => undefined);
  }, []);

  const entries = useMemo<Entry[]>(() => {
    const done = (f: () => void) => () => { onClose(); f(); };
    const all: Entry[] = [
      ...NAV_GROUPS.flatMap(g => g.items).map(n => ({ key: `page:${n.page}`, group: 'Go to', label: n.label, detail: n.hint, icon: n.icon, run: done(() => onNavigate(n.page)) })),
      ...recent.filter(r => r.kind !== 'ask').map(r => ({ key: `recent:${r.kind}:${r.id}`, group: 'Recent', label: r.title, detail: r.kind, icon: KIND_ICON[r.kind], run: done(() => onOpenItem(r)) })),
      ...datasets.map(d => ({ key: `ds:${d.id}`, group: 'Datasets', label: d.name, detail: `${d.row_count.toLocaleString()} rows`, icon: Database, run: done(() => onOpenItem(item('dataset', d.id, d.name))) })),
      ...pipelines.map(p => ({ key: `pl:${p.id}`, group: 'Pipelines', label: p.name, detail: `${p.nodes} nodes`, icon: GitBranch, run: done(() => onOpenItem(item('pipeline', p.id, p.name))) })),
      ...templates.map(t => ({ key: `tpl:${t.id}`, group: 'Templates', label: t.name, detail: t.pack_name, icon: LayoutTemplate, run: done(() => onOpenTemplate(t.id)) })),
      // tools and references are found by their descriptions and tags too, which are not shown
      ...tools.map(t => ({ key: `tool:${t.key}`, group: 'Pack tools', label: t.name, detail: t.packName, search: `${t.description} ${t.tags.join(' ')}`,
        icon: Wrench, run: done(() => onOpenItem({ ...item('tool', t.key, t.name), ref: { pack: t.pack } })) })),
      ...refs.map(r => ({ key: `ref:${r.id}`, group: 'References', label: r.title, detail: `${r.type.replace(/_/g, ' ')} · ${r.plugin_name}`,
        search: `${r.description} ${r.tags.join(' ')}`, icon: BookMarked, run: done(() => onOpenItem(item('reference', r.id, r.title))) })),
    ];
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const recentIds = new Set(recent.map(r => `${r.kind}:${r.id}`));
    const dup = (e: Entry) => (e.key.startsWith('ds:') && recentIds.has(`dataset:${e.key.slice(3)}`)) || (e.key.startsWith('pl:') && recentIds.has(`pipeline:${e.key.slice(3)}`));
    const hits = words.length
      ? all.filter(e => !dup(e) && words.every(w => `${e.label} ${e.detail ?? ''} ${e.group} ${e.search ?? ''}`.toLowerCase().includes(w)))
      : all.filter(e => e.group === 'Go to' || e.group === 'Recent');
    if (q.trim().length > 2) hits.push({ key: 'ask', group: 'Ask', label: `Ask: ${q.trim()}`, detail: 'Plan and run it on your data', icon: MessageSquare, run: done(() => onAsk(q.trim())) });
    return hits.slice(0, 60);
  }, [q, recent, datasets, pipelines, templates, tools, refs, onClose, onNavigate, onOpenItem, onOpenTemplate, onAsk]);

  const active = Math.min(sel, Math.max(entries.length - 1, 0));
  useEffect(() => { listRef.current?.querySelector(`[data-i="${active}"]`)?.scrollIntoView({ block: 'nearest' }); }, [active]);

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') onClose();
    else if (e.key === 'ArrowDown') { e.preventDefault(); setSel(Math.min(active + 1, entries.length - 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setSel(Math.max(active - 1, 0)); }
    else if (e.key === 'Enter') { e.preventDefault(); entries[active]?.run(); }
  };

  let lastGroup = '';
  return (
    <div style={{ position: 'fixed', inset: 0, background: 'var(--scrim)', zIndex: 80, display: 'flex', justifyContent: 'center', paddingTop: '12vh' }} onMouseDown={onClose}>
      <div role="dialog" aria-label="Command palette" onMouseDown={e => e.stopPropagation()} onKeyDown={onKey}
        style={{ width: 'min(620px, 92vw)', maxHeight: '64vh', display: 'flex', flexDirection: 'column', background: 'var(--surface)',
                 border: '1px solid var(--line-strong)', borderRadius: 'var(--radius-panel)', boxShadow: 'var(--shadow-float)', overflow: 'hidden', alignSelf: 'flex-start' }}>
        <input name="commandpalette-search" ref={input} value={q} onChange={e => { setQ(e.target.value); setSel(0); }} placeholder="Type a page, dataset, pipeline, template, tool or reference — or a question to Ask"
          aria-label="Search" style={{ height: 44, padding: '0 14px', border: 'none', borderBottom: '1px solid var(--line)', outline: 'none', fontSize: 14, background: 'var(--surface)' }} />
        <div ref={listRef} style={{ overflowY: 'auto', padding: '4px 0' }} role="listbox">
          {entries.length === 0 && <div style={{ padding: '14px', color: 'var(--text-3)' }}>Nothing matches.</div>}
          {entries.map((e, i) => {
            const header = e.group !== lastGroup ? (lastGroup = e.group) : null;
            return (
              <div key={e.key}>
                {header && <div className="label-caps" style={{ padding: '8px 14px 3px' }}>{header}</div>}
                <div data-i={i} role="option" aria-selected={i === active} onMouseMove={() => setSel(i)} onClick={e.run}
                  style={{ display: 'flex', alignItems: 'center', gap: 10, height: 32, padding: '0 14px', cursor: 'pointer',
                           background: i === active ? 'var(--accent-soft)' : 'transparent' }}>
                  <e.icon size={14} color={i === active ? 'var(--accent)' : 'var(--text-3)'} />
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{e.label}</span>
                  {e.detail && <span style={{ marginLeft: 'auto', paddingLeft: 12, fontSize: 12, color: 'var(--text-3)', whiteSpace: 'nowrap' }}>{e.detail}</span>}
                  {i === active && <CornerDownLeft size={12} color="var(--text-3)" style={{ marginLeft: e.detail ? 6 : 'auto' }} />}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
