/**
 * The Molecule lens (Mol*): a structure from the object's Structure files (PDB or mmCIF), or from the Protein Data
 * Bank by its pdb_id (only that id is sent, to RCSB). Mol*'s prebuilt viewer is loaded on demand, once.
 */
import { useEffect, useRef, useState } from 'react';
import molstarScript from 'molstar/build/viewer/molstar.js?url';
import molstarStyle from 'molstar/build/viewer/molstar.css?url';
import { input } from '../data-sources/styles';
import { objectsApi, type ObjDetail } from './objectsApi';

const STRUCTURE = /\.(pdb|ent|cif|mmcif|bcif)$/i;

interface MolstarViewer {
  loadStructureFromUrl: (url: string, format: string, isBinary?: boolean) => Promise<unknown>;
  loadPdb: (id: string) => Promise<unknown>;
  plugin: { dispose: () => void; clear?: () => Promise<void> };
}
interface MolstarGlobal { Viewer: { create: (el: HTMLElement, options: Record<string, unknown>) => Promise<MolstarViewer> } }

let loading: Promise<MolstarGlobal> | null = null;
function loadMolstar(): Promise<MolstarGlobal> {
  const w = window as unknown as { molstar?: MolstarGlobal };
  if (w.molstar) return Promise.resolve(w.molstar);
  loading ??= new Promise((resolve, reject) => {
    const css = document.createElement('link');
    css.rel = 'stylesheet';
    css.href = molstarStyle;
    document.head.appendChild(css);
    const s = document.createElement('script');
    s.src = molstarScript;
    s.onload = () => (w.molstar ? resolve(w.molstar) : reject(new Error('Mol* did not load')));
    s.onerror = () => { loading = null; reject(new Error('Mol* could not be loaded')); };
    document.head.appendChild(s);
  });
  return loading;
}

interface Source { label: string; url?: string; format?: string; pdb?: string }

export default function MoleculeViewer({ detail }: { detail: ObjDetail }) {
  const box = useRef<HTMLDivElement>(null);
  const viewer = useRef<MolstarViewer | null>(null);
  const [sources, setSources] = useState<Source[] | null>(null);
  const [pick, setPick] = useState(0);
  const [status, setStatus] = useState<string | null>('Loading the viewer…');

  useEffect(() => {
    const props = Object.entries(detail.properties).filter(([, p]) => p.type === 'Structure');
    const pdb = detail.properties.pdb_id?.value;
    let alive = true;
    Promise.all(props.map(([name]) => objectsApi.files(detail.id, name).then(fs => fs.filter(f => STRUCTURE.test(f.name)).map(f => ({
      label: `${name}: ${f.name}`, url: objectsApi.fileUrl(detail.id, name, f.name),
      format: /\.(cif|mmcif)$/i.test(f.name) ? 'mmcif' : /\.bcif$/i.test(f.name) ? 'mmcif' : 'pdb',
    }))).catch(() => [] as Source[]))).then(lists => {
      if (!alive) return;
      const all: Source[] = lists.flat();
      if (typeof pdb === 'string' && /^[0-9][a-z0-9]{3}$/i.test(pdb.trim())) all.push({ label: `PDB ${pdb.trim().toUpperCase()} (from RCSB)`, pdb: pdb.trim() });
      setSources(all);
      setPick(0);
    });
    return () => { alive = false; };
  }, [detail.id, detail.properties]);

  useEffect(() => {
    let alive = true;
    loadMolstar().then(ms => ms.Viewer.create(box.current!, {
      layoutIsExpanded: false, layoutShowControls: false, layoutShowRemoteState: false, layoutShowSequence: true, layoutShowLog: false,
      layoutShowLeftPanel: false, viewportShowExpand: false, viewportShowSelectionMode: false, viewportShowAnimation: false,
      collapseLeftPanel: true, pdbProvider: 'rcsb',
    })).then(v => {
      if (!alive) { v.plugin.dispose(); return; }
      viewer.current = v;
      setStatus(null);
    }).catch(e => setStatus(String(e)));
    return () => { alive = false; viewer.current?.plugin.dispose(); viewer.current = null; };
  }, []);

  const source = sources?.[pick];
  useEffect(() => {
    const v = viewer.current;
    if (!v || !source || status) return;
    const load = async () => {
      await v.plugin.clear?.();
      if (source.pdb) await v.loadPdb(source.pdb);
      else if (source.url) await v.loadStructureFromUrl(source.url, source.format ?? 'pdb', /\.bcif$/i.test(source.url));
    };
    load().catch(e => setStatus(`could not open the structure: ${String(e).slice(0, 200)}`));
  }, [source, status]);

  if (sources && !sources.length) {
    return <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}>No structure on this object: add PDB or mmCIF files as a Structure property, or set pdb_id (e.g. 1CRN).</div>;
  }
  return (
    <div style={{ display: 'grid', gap: 8 }}>
      {sources && sources.length > 1 && (
        <select name="molecule-source" aria-label="Structure" style={{ ...input, width: 'auto', minWidth: 240 }} value={pick} onChange={e => setPick(Number(e.target.value))}>
          {sources.map((s, k) => <option key={k} value={k}>{s.label}</option>)}
        </select>
      )}
      <div ref={box} style={{ position: 'relative', height: 480, borderRadius: 'var(--radius-panel)', overflow: 'hidden', border: '1px solid var(--line)' }} />
      {status && <div style={{ fontSize: 12, color: status.startsWith('Loading') ? 'var(--text-3)' : 'var(--danger)' }}>{status}</div>}
    </div>
  );
}
