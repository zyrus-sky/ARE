/**
 * The Scan lens (NiiVue): an object's volumes (CT/MR as NIfTI, NRRD, MGZ, MHA) with a segmentation over them, in
 * slices or in 3-D. Files come from the object's own folders (/api/objects/{id}/files/…). Loaded on demand.
 */
import { useEffect, useRef, useState } from 'react';
import { Niivue, SLICE_TYPE } from '@niivue/niivue';
import { input } from '../data-sources/styles';
import { Segmented } from '../ui/Segmented';
import { objectsApi, type ObjDetail } from './objectsApi';

const VOLUME = /\.(nii(\.gz)?|nrrd|nhdr|mgz|mgh|mha|mhd)$/i;
type View = 'multi' | 'axial' | 'coronal' | 'sagittal' | 'render';
const SLICE: Record<View, SLICE_TYPE> = {
  multi: SLICE_TYPE.MULTIPLANAR, axial: SLICE_TYPE.AXIAL, coronal: SLICE_TYPE.CORONAL, sagittal: SLICE_TYPE.SAGITTAL, render: SLICE_TYPE.RENDER,
};

interface FileRef { prop: string; name: string }

export default function ScanViewer({ detail }: { detail: ObjDetail }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const nv = useRef<Niivue | null>(null);
  const [volumes, setVolumes] = useState<FileRef[] | null>(null);
  const [masks, setMasks] = useState<FileRef[]>([]);
  const [vol, setVol] = useState('');
  const [mask, setMask] = useState('');
  const [view, setView] = useState<View>('multi');
  const [error, setError] = useState<string | null>(null);
  const key = (f: FileRef) => `${f.prop}/${f.name}`;

  // the volume and mask files of every data property that holds them
  useEffect(() => {
    const props = Object.entries(detail.properties).filter(([, p]) => p.type === 'Volume' || p.type === 'LabelMap');
    let alive = true;
    Promise.all(props.map(([name, p]) => objectsApi.files(detail.id, name).then(fs => fs.filter(f => VOLUME.test(f.name))
      .map(f => ({ prop: name, name: f.name, mask: p.type === 'LabelMap' }))).catch(() => [])))
      .then(lists => {
        if (!alive) return;
        const all = lists.flat();
        const vs = all.filter(f => !f.mask), ms = all.filter(f => f.mask);
        setVolumes(vs); setMasks(ms);
        setVol(vs[0] ? key(vs[0]) : '');
        // a mask with the volume's name (or the only mask) goes over it
        const base = vs[0]?.name.replace(VOLUME, '').split('/').pop();
        const match = ms.find(m => base && m.name.includes(base)) ?? (ms.length === 1 ? ms[0] : undefined);
        setMask(match ? key(match) : '');
      });
    return () => { alive = false; };
  }, [detail.id, detail.properties]);

  useEffect(() => {
    const v = new Niivue({ backColor: [0.04, 0.05, 0.07, 1], show3Dcrosshair: true, isResizeCanvas: true });
    v.attachToCanvas(canvas.current!).catch(e => setError(String(e)));
    nv.current = v;
    return () => { nv.current = null; };
  }, []);

  useEffect(() => {
    const v = nv.current;
    const chosen = volumes?.find(f => key(f) === vol);
    if (!v || !chosen) return;
    const m = masks.find(f => key(f) === mask);
    const url = (f: FileRef) => objectsApi.fileUrl(detail.id, f.prop, f.name);
    v.loadVolumes([
      { url: url(chosen), name: chosen.name.split('/').pop()! },
      ...(m ? [{ url: url(m), name: m.name.split('/').pop()!, colormap: 'red', opacity: 0.45 }] : []),
    ]).then(() => setError(null)).catch(e => setError(`could not open the scan: ${String(e).slice(0, 200)}`));
  }, [vol, mask, volumes, masks, detail.id]);

  useEffect(() => { nv.current?.setSliceType(SLICE[view]); }, [view, vol]);

  if (volumes && !volumes.length) {
    return <div style={{ fontSize: 12.5, color: 'var(--text-3)' }}>No volume files (NIfTI, NRRD, MGZ, MHA) on this object. Add scans with From data → Uploaded files, as a Volume property.</div>;
  }
  return (
    <div style={{ display: 'grid', gap: 8 }}>
      <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
        <select name="scan-volume" aria-label="Volume" style={{ ...input, width: 'auto', minWidth: 200 }} value={vol} onChange={e => setVol(e.target.value)}>
          {(volumes ?? []).map(f => <option key={key(f)} value={key(f)}>{f.prop}: {f.name}</option>)}
        </select>
        <select name="scan-mask" aria-label="Segmentation" style={{ ...input, width: 'auto', minWidth: 200 }} value={mask} onChange={e => setMask(e.target.value)}>
          <option value="">no segmentation</option>
          {masks.map(f => <option key={key(f)} value={key(f)}>{f.prop}: {f.name}</option>)}
        </select>
        <span style={{ marginLeft: 'auto' }}>
          <Segmented value={view} onChange={setView} options={[['multi', 'Slices'], ['axial', 'Axial'], ['coronal', 'Coronal'], ['sagittal', 'Sagittal'], ['render', '3-D']]} />
        </span>
      </div>
      <div style={{ height: 480, borderRadius: 'var(--radius-panel)', overflow: 'hidden', border: '1px solid var(--line)', background: '#0a0d12' }}>
        <canvas ref={canvas} style={{ width: '100%', height: '100%', display: 'block' }} />
      </div>
      {error && <div style={{ fontSize: 12, color: 'var(--danger)' }}>{error}</div>}
      <div style={{ fontSize: 12, color: 'var(--text-3)' }}>Drag to move through slices; scroll to zoom; in 3-D, drag to turn.</div>
    </div>
  );
}
