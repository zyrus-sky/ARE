/**
 * References from the knowledge banks of installed plugins (/api/knowledge, services/orchestrator/knowledge.py): web
 * addresses open in the browser, files shipped inside a plugin open from ARE. The same references are on the Map and in
 * the command palette.
 */
import { useEffect, useMemo, useState } from 'react';
import { BookOpen, ExternalLink, FileText, Loader2 } from 'lucide-react';
import { knowledgeApi, referenceHref, type Reference } from './knowledgeApi';
import { errorBox, input } from '../data-sources/styles';

export function ReferencesPanel({ focusId }: { focusId?: string }) {
  const [refs, setRefs] = useState<Reference[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState('');
  useEffect(() => { knowledgeApi.list().then(setRefs).catch(e => { setRefs([]); setError((e as Error).message); }); }, []);

  const groups = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const hit = (r: Reference) => words.every(w => [r.title, r.description, r.type, r.plugin_name, ...r.tags].join(' ').toLowerCase().includes(w));
    const by = new Map<string, Reference[]>();
    for (const r of (refs ?? []).filter(hit)) by.set(r.plugin_name, [...(by.get(r.plugin_name) ?? []), r]);
    return [...by.entries()];
  }, [refs, q]);

  return (
    <div style={{ maxWidth: 900, display: 'grid', gap: 12 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <input name="references-search" style={{ ...input, maxWidth: 360 }} value={q} onChange={e => setQ(e.target.value)}
          placeholder="Search titles, descriptions and tags" aria-label="Search references" />
        <span style={{ fontSize: 12, color: 'var(--text-3)' }}>
          {refs ? `${refs.length} reference${refs.length === 1 ? '' : 's'} from the knowledge banks of installed plugins` : ''}
        </span>
      </div>
      {error && <div style={errorBox}>{error}</div>}
      {!refs && <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}><Loader2 size={12} className="spin" /> Loading…</div>}
      {refs?.length === 0 && !error && (
        <div style={{ fontSize: 12.5, color: 'var(--text-3)', lineHeight: 1.5 }}>
          No installed plugin has a knowledge bank. A plugin lists its references in <code>knowledge_bank/index.csv</code> (Plugins page).
        </div>
      )}
      {groups.map(([plugin, list]) => (
        <section key={plugin}>
          <div className="label-caps" style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 4 }}><BookOpen size={12} /> {plugin}</div>
          <div className="list-rows" style={{ border: '1px solid var(--line)', borderRadius: 'var(--radius-panel)' }}>
            {list.map(r => {
              const href = referenceHref(r);
              return (
                <div key={r.id} id={`ref-${r.id}`} style={{ padding: '9px 12px', borderBottom: '1px solid var(--line)',
                  background: r.id === focusId ? 'var(--accent-soft)' : undefined }}>
                  <div style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
                    <span style={{ fontSize: 13, fontWeight: 600, flex: 1, minWidth: 0 }}>{r.title}</span>
                    <span style={{ fontSize: 11.5, color: 'var(--text-3)', whiteSpace: 'nowrap' }}>{r.type.replace(/_/g, ' ')}</span>
                    {href ? (
                      <a href={href} target="_blank" rel="noreferrer" style={{ fontSize: 12, color: 'var(--accent)', display: 'inline-flex', alignItems: 'center', gap: 3, whiteSpace: 'nowrap' }}>
                        {r.url ? <><ExternalLink size={11} /> {new URL(r.url).hostname}</> : <><FileText size={11} /> {r.path?.split('/').pop()}</>}
                      </a>
                    ) : <span style={{ fontSize: 12, color: 'var(--warning)', whiteSpace: 'nowrap' }} title={r.path ?? ''}>file not in the plugin</span>}
                  </div>
                  {r.description && <div style={{ fontSize: 12.5, color: 'var(--text-2)', marginTop: 2 }}>{r.description}</div>}
                  {r.tags.length > 0 && <div style={{ fontSize: 11.5, color: 'var(--text-3)', marginTop: 3 }}>{r.tags.join(' · ')}</div>}
                </div>
              );
            })}
          </div>
        </section>
      ))}
      {refs && refs.length > 0 && groups.length === 0 && <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}>No reference matches.</div>}
    </div>
  );
}
