/**
 * Globe (F2): any dataset with latitude/longitude columns as bars on a 3D globe. Height, colour and label come from
 * fields the user picks; the points are the rows of a real query (sampled to a maximum). A layer can be pinned to a
 * dashboard as a map sheet, or opened in the Grid.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { BarChart3, ChevronLeft, ChevronRight, Grid3x3, Loader2, Pin, Plus, X } from 'lucide-react';
import type { DatasetInfo, QueryResult, SheetSpec } from '../../../../../packages/types/src/dataset';
import { datasets as datasetsApi, queries, sheets as sheetsApi } from '../../lib/api';
import { useDatasetStore } from '../../stores/DatasetStore';
import { AddDataDialog } from '../data-sources/AddDataDialog';
import { PageHeader } from '../shell/PageHeader';
import { PinDialog } from '../authoring/PinDialog';
import { PALETTES, formatNumber } from '../viz/chartFormat';
import { BORDER, MUTED, btn, errorBox, input } from '../data-sources/styles';

interface GeoPoint {
  lat: number;
  lon: number;
  height: number;          // 0..1, from the height field
  color: string;
  name: string;
  row: Record<string, unknown>;
}

interface GlobeVisualizationProps {
  onOpenAuthoring: () => void;
  onBackHome: () => void;
  onPinToDashboard?: () => void;
  onOpenInGrid?: (ref: string, label: string) => void;
  /** dataset to show first (e.g. "View on Globe" from the Data page) */
  initialDatasetId?: string;
  /** rows pushed from a canvas node (GlobeDataBus); need lat/lon keys */
  externalPoints?: Record<string, unknown>[];
  externalLabel?: string;
  onExternalPointsConsumed?: () => void;
}

const LIMITS = [1000, 5000, 20000];
// three.js needs literal colours: Okabe-Ito sky blue (low) to vermilion (high), readable on the night globe
const COLD = new THREE.Color('#56B4E9'), HOT = new THREE.Color('#D55E00');
const GLOBE_RADIUS = 75;

function latLonToVec3(lat: number, lon: number, r: number): THREE.Vector3 {
  const phi = (90 - lat) * (Math.PI / 180);
  const theta = (lon + 180) * (Math.PI / 180);
  return new THREE.Vector3(-r * Math.sin(phi) * Math.cos(theta), r * Math.cos(phi), r * Math.sin(phi) * Math.sin(theta));
}

function toPoints(rows: Record<string, unknown>[], lat: string, lon: string, heightField: string, colorField: string, labelField: string): GeoPoint[] {
  const nums = (f: string) => rows.map(r => r[f]).filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
  const hv = heightField ? nums(heightField) : [];
  const [hmin, hmax] = hv.length ? [Math.min(...hv), Math.max(...hv)] : [0, 0];
  const cv = colorField ? rows.map(r => r[colorField]) : [];
  const colorNumeric = colorField !== '' && cv.every(v => v == null || typeof v === 'number');
  const cnum = colorNumeric ? nums(colorField) : [];
  const [cmin, cmax] = cnum.length ? [Math.min(...cnum), Math.max(...cnum)] : [0, 0];
  const cats = !colorNumeric && colorField ? [...new Set(cv.map(String))] : [];
  const palette = PALETTES.vivid;
  return rows.flatMap(r => {
    const la = r[lat], lo = r[lon];
    if (typeof la !== 'number' || typeof lo !== 'number') return [];
    const h = heightField && typeof r[heightField] === 'number' && hmax > hmin ? ((r[heightField] as number) - hmin) / (hmax - hmin) : 0.35;
    let color = palette[0];
    if (colorField && colorNumeric && typeof r[colorField] === 'number' && cmax > cmin) {
      color = `#${COLD.clone().lerp(HOT, ((r[colorField] as number) - cmin) / (cmax - cmin)).getHexString()}`;
    } else if (colorField && !colorNumeric) {
      color = palette[cats.indexOf(String(r[colorField])) % palette.length];
    }
    const name = labelField ? String(r[labelField] ?? '') : `${la.toFixed(3)}, ${lo.toFixed(3)}`;
    return [{ lat: la, lon: lo, height: h, color, name, row: r }];
  });
}

export function GlobeVisualization({ onOpenAuthoring, onPinToDashboard, onOpenInGrid, initialDatasetId, externalPoints, externalLabel, onExternalPointsConsumed }: GlobeVisualizationProps) {
  const { datasets, loaded, refresh, upsert } = useDatasetStore();
  const geoSets = useMemo(() => datasets.filter(d => d.geo), [datasets]);
  const [datasetId, setDatasetId] = useState<string>(initialDatasetId ?? '');
  const [info, setInfo] = useState<DatasetInfo | null>(null);
  const [heightField, setHeightField] = useState('');
  const [colorField, setColorField] = useState('');
  const [labelField, setLabelField] = useState('');
  const [limit, setLimit] = useState(5000);
  const [result, setResult] = useState<QueryResult | null>(null);
  const [external, setExternal] = useState<{ label: string; rows: Record<string, unknown>[] } | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<GeoPoint | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [search, setSearch] = useState('');
  const [adding, setAdding] = useState(false);
  const [pinSheet, setPinSheet] = useState<SheetSpec | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const mountRef = useRef<HTMLDivElement>(null);
  const rebuildRef = useRef<(pts: GeoPoint[]) => void>(() => undefined);
  const selectRef = useRef<(p: GeoPoint | null) => void>(() => undefined);
  selectRef.current = setSelected;

  useEffect(() => { if (!loaded) refresh(); }, [loaded, refresh]);
  useEffect(() => { if (initialDatasetId) { setDatasetId(initialDatasetId); setExternal(null); } }, [initialDatasetId]);
  useEffect(() => {
    if (!datasetId && !external && geoSets[0]) setDatasetId(geoSets[0].id);
  }, [datasetId, external, geoSets]);
  useEffect(() => {
    if (!externalPoints?.length) return;
    setExternal({ label: externalLabel ?? 'From canvas', rows: externalPoints });
    onExternalPointsConsumed?.();
  }, [externalPoints, externalLabel, onExternalPointsConsumed]);

  // Dataset → full info; default encodings: first measure for height, first low-cardinality text for colour
  useEffect(() => {
    if (!datasetId || external) return;
    let alive = true;
    setInfo(null); setResult(null); setSelected(null); setError(null);
    datasetsApi.get(datasetId).then(d => {
      if (!alive) return;
      setInfo(d);
      const prof = Object.fromEntries((d.profile ?? []).map(p => [p.name, p]));
      const measures = d.columns.filter(c => c.role === 'measure' && c.name !== d.geo?.lat && c.name !== d.geo?.lon);
      const cats = d.columns.filter(c => c.role === 'dimension' && (prof[c.name]?.distinct ?? 999) <= 20);
      const names = d.columns.filter(c => c.role === 'dimension' && /name|title|label|city|region|site|place/i.test(c.name));
      setHeightField(measures[0]?.name ?? '');
      setColorField(cats[0]?.name ?? '');
      setLabelField(names[0]?.name ?? d.columns.find(c => c.role === 'dimension')?.name ?? '');
    }).catch(e => alive && setError((e as Error).message));
    return () => { alive = false; };
  }, [datasetId, external]);

  // Query the points
  useEffect(() => {
    if (!info?.geo || external) return;
    const g = info.geo;
    let alive = true;
    setLoading(true);
    const select = [...new Set([g.lat, g.lon, heightField, colorField, labelField].filter(Boolean))];
    queries.run({
      dataset_id: info.id, select, limit, count_total: true,
      filters: [{ field: g.lat, op: 'not_null' }, { field: g.lon, op: 'not_null' }],
      order_by: heightField ? [{ field: heightField, desc: true }] : [],
    }).then(r => { if (alive) { setResult(r); setError(null); } })
      .catch(e => alive && setError((e as Error).message))
      .finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, [info, heightField, colorField, labelField, limit, external]);

  const points = useMemo(() => {
    if (external) {
      const keys = Object.keys(external.rows[0] ?? {});
      const lat = keys.find(k => /^(lat|latitude)$/i.test(k)) ?? 'lat';
      const lon = keys.find(k => /^(lon|lng|long|longitude)$/i.test(k)) ?? 'lon';
      return toPoints(external.rows, lat, lon, keys.find(k => k !== lat && k !== lon && typeof external.rows[0][k] === 'number') ?? '', '', keys.find(k => /name|label/i.test(k)) ?? '');
    }
    return result && info?.geo ? toPoints(result.rows, info.geo.lat, info.geo.lon, heightField, colorField, labelField) : [];
  }, [external, result, info, heightField, colorField, labelField]);

  useEffect(() => { rebuildRef.current(points); setSelected(null); }, [points]);

  // ── THREE.js scene (built once; points are swapped in through rebuildRef) ──
  useEffect(() => {
    const container = mountRef.current;
    if (!container) return;
    const width = container.clientWidth || 800, height = container.clientHeight || 600;
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setSize(width, height);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    container.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 1000);
    camera.position.z = 240;
    const globeGroup = new THREE.Group();
    scene.add(globeGroup);

    const loader = new THREE.TextureLoader();
    const CDN = 'https://unpkg.com/three-globe/example/img';
    const fallback = (() => {
      const c = document.createElement('canvas');
      c.width = 1024; c.height = 512;
      const cx = c.getContext('2d')!;
      cx.fillStyle = 'var(--bg)'; cx.fillRect(0, 0, 1024, 512);
      cx.strokeStyle = 'var(--accent)'; cx.lineWidth = 0.6;
      for (let lat = -90; lat <= 90; lat += 15) { const y = ((90 - lat) / 180) * 512; cx.beginPath(); cx.moveTo(0, y); cx.lineTo(1024, y); cx.stroke(); }
      for (let lon = -180; lon <= 180; lon += 20) { const x = ((lon + 180) / 360) * 1024; cx.beginPath(); cx.moveTo(x, 0); cx.lineTo(x, 512); cx.stroke(); }
      return new THREE.CanvasTexture(c);
    })();
    const sphereGeo = new THREE.SphereGeometry(GLOBE_RADIUS, 64, 64);
    let earthMesh: THREE.Mesh | null = null;
    const buildEarth = (map: THREE.Texture, bumpMap?: THREE.Texture, specularMap?: THREE.Texture) => {
      if (earthMesh) globeGroup.remove(earthMesh);
      earthMesh = new THREE.Mesh(sphereGeo, new THREE.MeshPhongMaterial({ map, bumpMap, bumpScale: 0.6, specularMap, specular: new THREE.Color(0x2a4070), shininess: 18 }));
      globeGroup.add(earthMesh);
    };
    buildEarth(fallback);
    loader.load(`${CDN}/earth-blue-marble.jpg`, earth => {
      loader.load(`${CDN}/earth-topology.png`, bump => loader.load(`${CDN}/earth-water.png`, spec => buildEarth(earth, bump, spec), undefined, () => buildEarth(earth, bump)), undefined, () => buildEarth(earth));
    });
    scene.add(new THREE.AmbientLight(0xffffff, 0.45));
    const sun = new THREE.DirectionalLight(0xfff4e0, 1.4);
    sun.position.set(300, 200, 300);
    scene.add(sun);

    const barsGroup = new THREE.Group();
    globeGroup.add(barsGroup);
    rebuildRef.current = (pts: GeoPoint[]) => {
      barsGroup.children.forEach(c => { const m = c as THREE.Mesh; m.geometry.dispose(); (m.material as THREE.Material).dispose(); });
      barsGroup.clear();
      const thin = pts.length > 3000;
      pts.forEach(pt => {
        const h = Math.max(1.5, pt.height * 28);
        const bar = new THREE.Mesh(new THREE.BoxGeometry(thin ? 0.8 : 1.6, h, thin ? 0.8 : 1.6), new THREE.MeshPhongMaterial({ color: pt.color, transparent: true, opacity: 0.88 }));
        bar.position.copy(latLonToVec3(pt.lat, pt.lon, GLOBE_RADIUS + h / 2));
        bar.lookAt(new THREE.Vector3(0, 0, 0));
        bar.rotateX(Math.PI / 2);
        bar.userData = { point: pt };
        barsGroup.add(bar);
      });
    };

    let dragging = false, moved = false, interacting = false, prev = { x: 0, y: 0 };
    const raycaster = new THREE.Raycaster(), mouse = new THREE.Vector2();
    const onDown = (e: MouseEvent) => { dragging = true; moved = false; interacting = true; prev = { x: e.clientX, y: e.clientY }; };
    const onUp = (e: MouseEvent) => {
      if (dragging && !moved && e.target === renderer.domElement) {
        const rect = renderer.domElement.getBoundingClientRect();
        mouse.set(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
        raycaster.setFromCamera(mouse, camera);
        const hit = raycaster.intersectObjects(barsGroup.children, false)[0];
        selectRef.current(hit ? (hit.object.userData.point as GeoPoint) : null);
      }
      dragging = false;
      setTimeout(() => { interacting = false; }, 1500);
    };
    const onMove = (e: MouseEvent) => {
      if (!dragging) return;
      const dx = e.clientX - prev.x, dy = e.clientY - prev.y;
      if (Math.abs(dx) + Math.abs(dy) > 2) moved = true;
      globeGroup.rotation.y += dx * 0.005;
      globeGroup.rotation.x = Math.max(-Math.PI / 3, Math.min(Math.PI / 3, globeGroup.rotation.x + dy * 0.005));
      prev = { x: e.clientX, y: e.clientY };
    };
    const onWheel = (e: WheelEvent) => { e.preventDefault(); camera.position.z = Math.max(120, Math.min(420, camera.position.z + e.deltaY * 0.15)); };
    renderer.domElement.addEventListener('mousedown', onDown);
    renderer.domElement.addEventListener('wheel', onWheel, { passive: false });
    window.addEventListener('mouseup', onUp);
    window.addEventListener('mousemove', onMove);
    const resize = new ResizeObserver(() => {
      const w = container.clientWidth, h = container.clientHeight;
      if (!w || !h) return;
      camera.aspect = w / h; camera.updateProjectionMatrix(); renderer.setSize(w, h);
    });
    resize.observe(container);
    let raf = 0;
    const animate = () => { raf = requestAnimationFrame(animate); if (!interacting) globeGroup.rotation.y += 0.0012; renderer.render(scene, camera); };
    animate();
    return () => {
      cancelAnimationFrame(raf);
      resize.disconnect();
      renderer.domElement.removeEventListener('mousedown', onDown);
      renderer.domElement.removeEventListener('wheel', onWheel);
      window.removeEventListener('mouseup', onUp);
      window.removeEventListener('mousemove', onMove);
      if (container.contains(renderer.domElement)) container.removeChild(renderer.domElement);
      renderer.dispose();
    };
  }, []);

  const pin = useCallback(async () => {
    if (!info?.geo) return;
    try {
      const sheet = await sheetsApi.save({
        name: `${info.name} map`, dataset_id: info.id, mark: 'map', filters: [], calculated: [],
        columns: [{ field: info.geo.lon, agg: 'none' }], rows: [{ field: info.geo.lat, agg: 'none' }],
        color: colorField ? { field: colorField } : null, size: heightField ? { field: heightField } : null,
        label: labelField ? { field: labelField } : null, limit,
      });
      setPinSheet(sheet);
    } catch (e) { setError((e as Error).message); }
  }, [info, colorField, heightField, labelField, limit]);

  const shownList = useMemo(() => points.filter(p => !search || p.name.toLowerCase().includes(search.toLowerCase())).slice(0, 300), [points, search]);
  const fieldOptions = (role?: 'measure') => (info?.columns ?? []).filter(c => (!role || c.role === role) && c.name !== info?.geo?.lat && c.name !== info?.geo?.lon);

  return (
    <div style={{ width: '100%', height: '100%', display: 'flex', flexDirection: 'column', background: 'var(--bg)', color: 'var(--text)', overflow: 'hidden' }}>
      <PageHeader title="Globe"
        context={external ? `${external.label} (from the canvas)` : info ? `${info.name} · ${points.length.toLocaleString()} points` : 'Datasets with latitude and longitude columns'}
        actions={<>
          {status && <span style={{ fontSize: 12.5, color: 'var(--success)' }}>{status}</span>}
          {loading && <Loader2 size={14} className="spin" />}
          <button style={btn()} onClick={() => setAdding(true)} title="Import a file with latitude/longitude columns"><Plus size={13} /> Add data</button>
          {!external && info && <button style={btn()} onClick={pin}><Pin size={13} /> Pin to dashboard</button>}
          {!external && info && onOpenInGrid && <button style={btn()} onClick={() => onOpenInGrid(info.id, info.name)}><Grid3x3 size={13} /> Grid</button>}
          <button style={btn()} onClick={onOpenAuthoring}><BarChart3 size={13} /> Authoring</button>
          <button style={{ ...btn(), width: 28, padding: 0 }} onClick={() => setSidebarOpen(o => !o)} aria-label={sidebarOpen ? 'Hide the point list' : 'Show the point list'} title={sidebarOpen ? 'Hide the point list' : 'Show the point list'}>{sidebarOpen ? <ChevronRight size={14} /> : <ChevronLeft size={14} />}</button>
        </>}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', padding: '0 20px 10px' }}>
          <select name="globevisualization-dataset" aria-label="Dataset" style={{ ...input, width: 240 }} value={external ? '__external' : datasetId} onChange={e => { setExternal(null); setDatasetId(e.target.value); }}>
            {external && <option value="__external">{external.label} (from canvas)</option>}
            {!geoSets.length && <option value="">No dataset with coordinates</option>}
            {geoSets.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
          </select>
          {!external && info && (
            <>
              <label style={{ fontSize: 12.5, color: 'var(--text-2)', display: 'flex', alignItems: 'center' }}>Height
                <select name="globevisualization-heightfield" style={{ ...input, width: 140, marginLeft: 4 }} value={heightField} onChange={e => setHeightField(e.target.value)}>
                  <option value="">(same for all)</option>
                  {fieldOptions('measure').map(c => <option key={c.name} value={c.name}>{c.name}</option>)}
                </select>
              </label>
              <label style={{ fontSize: 12.5, color: 'var(--text-2)', display: 'flex', alignItems: 'center' }}>Colour
                <select name="globevisualization-colorfield" style={{ ...input, width: 140, marginLeft: 4 }} value={colorField} onChange={e => setColorField(e.target.value)}>
                  <option value="">(single colour)</option>
                  {fieldOptions().map(c => <option key={c.name} value={c.name}>{c.name}</option>)}
                </select>
              </label>
              <label style={{ fontSize: 12.5, color: 'var(--text-2)', display: 'flex', alignItems: 'center' }}>Label
                <select name="globevisualization-labelfield" style={{ ...input, width: 130, marginLeft: 4 }} value={labelField} onChange={e => setLabelField(e.target.value)}>
                  <option value="">(coordinates)</option>
                  {fieldOptions().map(c => <option key={c.name} value={c.name}>{c.name}</option>)}
                </select>
              </label>
              <select name="globevisualization-limit" style={{ ...input, width: 110 }} value={limit} onChange={e => setLimit(Number(e.target.value))} title="Maximum points">
                {LIMITS.map(l => <option key={l} value={l}>max {l.toLocaleString()}</option>)}
              </select>
            </>
          )}
        </div>
      </PageHeader>
      {error && <div style={{ ...errorBox, margin: '8px 16px 0' }}>{error}</div>}
      <div style={{ flex: 1, display: 'flex', minHeight: 0 }}>
        <div style={{ flex: 1, position: 'relative' }}>
          <div ref={mountRef} style={{ position: 'absolute', inset: 0 }} />
          {loaded && !geoSets.length && !external && (
            <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', pointerEvents: 'none' }}>
              <div style={{ background: 'var(--surface)', border: `1px solid ${BORDER}`, borderRadius: 'var(--radius-panel)', padding: 16, fontSize: 13, color: MUTED, maxWidth: 360, textAlign: 'center' }}>
                No dataset with latitude/longitude columns yet. Use <b style={{ color: 'var(--text)' }}>Add data</b> to import one.
              </div>
            </div>
          )}
          {result && !external && (
            <div style={{ position: 'absolute', left: 12, bottom: 10, fontSize: 12, color: MUTED }}>
              {points.length.toLocaleString()} points{result.total != null && result.total > points.length ? ` of ${result.total.toLocaleString()} (highest ${heightField || 'first'} shown)` : ''} · drag to rotate, scroll to zoom, click a bar
            </div>
          )}
        </div>
        {sidebarOpen && (
          <div style={{ width: 300, flexShrink: 0, borderLeft: `1px solid ${BORDER}`, display: 'flex', flexDirection: 'column', background: 'var(--surface)' }}>
            <div style={{ padding: 10, borderBottom: `1px solid ${BORDER}` }}>
              <input name="globevisualization-search" style={input} value={search} onChange={e => setSearch(e.target.value)} placeholder={`Search ${labelField || 'points'}…`} />
            </div>
            <div style={{ flex: 1, overflowY: 'auto', padding: 6 }}>
              {shownList.map((p, i) => (
                <button key={i} onClick={() => setSelected(selected === p ? null : p)}
                  style={{ display: 'block', width: '100%', textAlign: 'left', padding: '7px 10px', marginBottom: 3, borderRadius: 'var(--radius-panel)', cursor: 'pointer', border: 'none',
                    background: selected === p ? `color-mix(in srgb, ${p.color} 13%, transparent)` : 'var(--surface)', outline: selected === p ? `1px solid color-mix(in srgb, ${p.color} 40%, transparent)` : 'none' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 7 }}>
                    <span style={{ width: 8, height: 8, borderRadius: 'var(--radius-control)', background: p.color, flexShrink: 0 }} />
                    <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{p.name || '(unnamed)'}</span>
                  </div>
                  {heightField && !external && <div style={{ fontSize: 12, color: MUTED, paddingLeft: 15 }}>{heightField}: {formatNumber(p.row[heightField])}</div>}
                </button>
              ))}
              {points.length > shownList.length && <div style={{ fontSize: 12, color: MUTED, padding: 8 }}>Showing the first {shownList.length} — search to narrow down.</div>}
            </div>
            {selected && (
              <div style={{ borderTop: `1px solid ${BORDER}`, padding: 12, maxHeight: '45%', overflowY: 'auto' }}>
                <div style={{ display: 'flex', alignItems: 'center', marginBottom: 8 }}>
                  <div style={{ fontSize: 13, fontWeight: 600, flex: 1 }}>{selected.name}</div>
                  <button style={{ ...btn(), padding: 3 }} onClick={() => setSelected(null)} aria-label="Close"><X size={12} /></button>
                </div>
                {Object.entries(selected.row).map(([k, v]) => (
                  <div key={k} style={{ display: 'flex', justifyContent: 'space-between', gap: 8, fontSize: 12, padding: '3px 0', borderBottom: '1px solid var(--line)' }}>
                    <span style={{ color: MUTED }}>{k}</span><span style={{ color: 'var(--text)', textAlign: 'right' }}>{formatNumber(v)}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
      {adding && (
        <AddDataDialog onClose={() => setAdding(false)} onImported={added => {
          added.forEach(upsert);
          const geo = added.find(d => d.geo);
          if (geo) { setExternal(null); setDatasetId(geo.id); setStatus(null); }
          else setError('The imported data has no latitude/longitude columns (named lat/latitude and lon/lng/longitude).');
        }} />
      )}
      {pinSheet?.id && (
        <PinDialog sheetId={pinSheet.id} title={pinSheet.name} onClose={() => setPinSheet(null)}
          onDone={d => { setPinSheet(null); setStatus(`Pinned to “${d.name}”`); onPinToDashboard?.(); }} />
      )}
    </div>
  );
}
