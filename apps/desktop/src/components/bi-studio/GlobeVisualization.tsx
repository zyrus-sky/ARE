/**
 * Globe (F2, refined in implementation_plan.md §21.1): data with latitude/longitude as bars on a 3D globe.
 *
 * - Layers: any number of datasets with coordinates, tables from recent pipeline runs (/api/flow/geo-outputs) and
 *   points sent from the Canvas, each with its own height, colour, label and time fields; layers can be hidden.
 * - Time: when a visible layer has a date (or year) column, a slider steps through its periods, with play.
 * - Legend: each visible layer's colours and height range.
 * - Selection: click a bar, or Shift-drag a box on the globe; a selection can be saved as a dataset.
 * The points are the rows of real queries (sampled to a maximum). A dataset layer can be pinned to a dashboard.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as THREE from 'three';
import { BarChart3, ChevronLeft, ChevronRight, Eye, EyeOff, Grid3x3, Layers, Loader2, Pause, Pin, Play, Plus, Save, Trash2, X } from 'lucide-react';
import type { ColumnInfo, DatasetInfo, SheetSpec } from '../../../../../packages/types/src/dataset';
import { datasets as datasetsApi, queries, sheets as sheetsApi } from '../../lib/api';
import { useDatasetStore } from '../../stores/DatasetStore';
import { AddDataDialog } from '../data-sources/AddDataDialog';
import { PageHeader } from '../shell/PageHeader';
import { PinDialog } from '../authoring/PinDialog';
import { PALETTES, formatNumber } from '../viz/chartFormat';
import { flowApi, type GeoOutput } from '../flow/flowApi';
import { BORDER, MUTED, btn, errorBox, input } from '../data-sources/styles';

type Row = Record<string, unknown>;

interface GeoPoint {
  lat: number;
  lon: number;
  height: number;          // 0..1 within its layer
  color: string;
  name: string;
  time: number | null;     // ms since 1970, or a plain number (e.g. a year)
  layer: string;
  row: Row;
}

interface Layer {
  id: string;
  kind: 'dataset' | 'pipeline' | 'canvas';
  name: string;
  datasetId?: string;
  output?: { key: string; port: string };
  columns: ColumnInfo[];
  lat: string; lon: string;
  height: string; color: string; label: string; time: string;
  limit: number;
  visible: boolean;
  slot: number;            // colour slot for single-colour layers
}

/** forKey: the layer fields the rows were fetched for; a layer whose fields changed since is still loading */
interface LayerData { rows: Row[]; total: number | null; error: string | null; forKey: string }

interface GlobeVisualizationProps {
  onOpenAuthoring: () => void;
  onBackHome: () => void;
  onPinToDashboard?: () => void;
  onOpenInGrid?: (ref: string, label: string) => void;
  /** dataset to show first (e.g. "View on Globe" from the Data page) */
  initialDatasetId?: string;
  /** rows pushed from a canvas node; need lat/lon keys */
  externalPoints?: Record<string, unknown>[];
  externalLabel?: string;
  onExternalPointsConsumed?: () => void;
}

const LIMITS = [1000, 5000, 20000];
const MAX_STEPS = 100;
// three.js needs literal colours: Okabe-Ito sky blue (low) to vermilion (high), readable on the night globe
const COLD = new THREE.Color('#56B4E9'), HOT = new THREE.Color('#D55E00');
const GLOBE_RADIUS = 75;
const PALETTE = PALETTES.vivid;

function latLonToVec3(lat: number, lon: number, r: number): THREE.Vector3 {
  const phi = (90 - lat) * (Math.PI / 180);
  const theta = (lon + 180) * (Math.PI / 180);
  return new THREE.Vector3(-r * Math.sin(phi) * Math.cos(theta), r * Math.cos(phi), r * Math.sin(phi) * Math.sin(theta));
}

const isTemporal = (c: ColumnInfo) => /^(DATE|TIMESTAMP)/i.test(c.type);
const isNumeric = (c: ColumnInfo) => /INT|DOUBLE|FLOAT|DECIMAL|REAL|NUMERIC|HUGEINT/i.test(c.type);

function timeValue(v: unknown): number | null {
  if (typeof v === 'number' && Number.isFinite(v)) return v;
  if (typeof v === 'string' && v) { const t = Date.parse(v); return Number.isNaN(t) ? null : t; }
  return null;
}

/** Sensible first fields for a layer: first measure for height, a text column with 2-12 values for colour, a name-like label,
 *  a date column (or a column named year) for time. */
function defaults(columns: ColumnInfo[], lat: string, lon: string, distinct: Record<string, number> = {}) {
  const usable = columns.filter(c => c.name !== lat && c.name !== lon);
  const measures = usable.filter(c => c.role === 'measure' || (!c.role && isNumeric(c)));
  const dims = usable.filter(c => !measures.includes(c));
  const time = usable.find(isTemporal) ?? usable.find(c => /^(year|yr)$/i.test(c.name));
  return {
    height: measures.find(c => c !== time)?.name ?? '',
    color: dims.find(c => c !== time && !/(^|_)(id|uuid|key)$|name|title|label/i.test(c.name) && (distinct[c.name] ?? 999) >= 2 && (distinct[c.name] ?? 999) <= 12)?.name ?? '',
    label: dims.find(c => /name|title|label|city|region|site|place|country/i.test(c.name))?.name ?? dims.find(c => c !== time)?.name ?? '',
    time: time?.name ?? '',
  };
}

function toPoints(layer: Layer, rows: Row[]): GeoPoint[] {
  const { lat, lon, height: hf, color: cf, label: lf, time: tf } = layer;
  const nums = (f: string) => rows.map(r => r[f]).filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
  const hv = hf ? nums(hf) : [];
  const [hmin, hmax] = hv.length ? [Math.min(...hv), Math.max(...hv)] : [0, 0];
  const cv = cf ? rows.map(r => r[cf]) : [];
  const colorNumeric = cf !== '' && cv.every(v => v == null || typeof v === 'number');
  const cnum = colorNumeric ? nums(cf) : [];
  const [cmin, cmax] = cnum.length ? [Math.min(...cnum), Math.max(...cnum)] : [0, 0];
  const cats = !colorNumeric && cf ? [...new Set(cv.map(String))] : [];
  return rows.flatMap(r => {
    const la = Number(r[lat]), lo = Number(r[lon]);
    if (!Number.isFinite(la) || !Number.isFinite(lo) || r[lat] == null || r[lon] == null) return [];
    const h = hf && typeof r[hf] === 'number' && hmax > hmin ? ((r[hf] as number) - hmin) / (hmax - hmin) : 0.35;
    let color = PALETTE[layer.slot % PALETTE.length];
    if (cf && colorNumeric && typeof r[cf] === 'number' && cmax > cmin) {
      color = `#${COLD.clone().lerp(HOT, ((r[cf] as number) - cmin) / (cmax - cmin)).getHexString()}`;
    } else if (cf && !colorNumeric) {
      color = PALETTE[cats.indexOf(String(r[cf])) % PALETTE.length];
    }
    const name = lf ? String(r[lf] ?? '') : `${la.toFixed(3)}, ${lo.toFixed(3)}`;
    return [{ lat: la, lon: lo, height: h, color, name, time: tf ? timeValue(r[tf]) : null, layer: layer.id, row: r }];
  });
}

/** Steps for the time slider: the distinct times, or equal ranges when there are many. asDate: times are ms
 *  timestamps (from date columns), else plain numbers such as years. */
function timeSteps(times: number[], asDate: boolean): { lo: number; hi: number; label: string }[] {
  const uniq = [...new Set(times)].sort((a, b) => a - b);
  if (!uniq.length) return [];
  const fmt = (t: number) => (asDate ? new Date(t).toISOString().slice(0, 10) : String(t));
  if (uniq.length <= MAX_STEPS) return uniq.map(t => ({ lo: t, hi: t, label: fmt(t) }));
  const lo = uniq[0], span = (uniq[uniq.length - 1] - lo) / MAX_STEPS;
  return Array.from({ length: MAX_STEPS }, (_, k) => ({ lo: lo + k * span, hi: k === MAX_STEPS - 1 ? Infinity : lo + (k + 1) * span,
    label: `${fmt(lo + k * span)} – ${fmt(lo + (k + 1) * span)}` }));
}

function legendFor(layer: Layer, rows: Row[]) {
  const vals = layer.color ? rows.map(r => r[layer.color]) : [];
  const numeric = layer.color !== '' && vals.every(v => v == null || typeof v === 'number');
  const nums = (f: string) => rows.map(r => r[f]).filter((v): v is number => typeof v === 'number');
  const cats = !numeric && layer.color ? [...new Set(vals.map(String))] : [];
  const cn = numeric ? nums(layer.color) : [];
  const hn = layer.height ? nums(layer.height) : [];
  return {
    cats: cats.slice(0, 8).map((c, k) => ({ label: c, color: PALETTE[k % PALETTE.length] })),
    moreCats: Math.max(0, cats.length - 8),
    colorRange: cn.length ? [Math.min(...cn), Math.max(...cn)] as const : null,
    heightRange: hn.length ? [Math.min(...hn), Math.max(...hn)] as const : null,
  };
}

function toCsv(rows: Row[]): string {
  const cols = [...new Set(rows.flatMap(r => Object.keys(r)))];
  const esc = (v: unknown) => { const s = v == null ? '' : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
  return [cols.join(','), ...rows.map(r => cols.map(c => esc(r[c])).join(','))].join('\n');
}

export function GlobeVisualization({ onOpenAuthoring, onPinToDashboard, onOpenInGrid, initialDatasetId, externalPoints, externalLabel, onExternalPointsConsumed }: GlobeVisualizationProps) {
  const { datasets, loaded, refresh, upsert } = useDatasetStore();
  const geoSets = useMemo(() => datasets.filter(d => d.geo), [datasets]);
  const [layers, setLayers] = useState<Layer[]>([]);
  const [data, setData] = useState<Record<string, LayerData>>({});
  const [activeId, setActiveId] = useState<string | null>(null);
  const [geoOutputs, setGeoOutputs] = useState<GeoOutput[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [selected, setSelected] = useState<GeoPoint | null>(null);
  const [boxSelection, setBoxSelection] = useState<GeoPoint[] | null>(null);
  const [box, setBox] = useState<{ x: number; y: number; w: number; h: number } | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [search, setSearch] = useState('');
  const [adding, setAdding] = useState(false);
  const [pinSheet, setPinSheet] = useState<SheetSpec | null>(null);
  const [step, setStep] = useState<number | null>(null);      // null: all times
  const [playing, setPlaying] = useState(false);
  const mountRef = useRef<HTMLDivElement>(null);
  const rebuildRef = useRef<(pts: GeoPoint[]) => void>(() => undefined);
  const pointsRef = useRef<GeoPoint[]>([]);
  const inflight = useRef<Record<string, string>>({});       // layer id → the fetchKey being loaded

  useEffect(() => { if (!loaded) refresh(); }, [loaded, refresh]);
  useEffect(() => { flowApi.geoOutputs().then(setGeoOutputs).catch(() => undefined); }, []);

  const update = (id: string, patch: Partial<Layer>) => setLayers(ls => ls.map(l => (l.id === id ? { ...l, ...patch } : l)));

  // ── layers ──
  const addDatasetLayer = useCallback((d: DatasetInfo) => {
    if (!d.geo) return;
    const g = d.geo, id = `ds:${d.id}`;
    setLayers(ls => (ls.some(l => l.id === id) ? ls : [...ls, { id, kind: 'dataset', name: d.name, datasetId: d.id, columns: d.columns,
      lat: g.lat, lon: g.lon, ...defaults(d.columns, g.lat, g.lon), limit: 5000, visible: true, slot: ls.length }]));
    setActiveId(id);
    // the profile's distinct counts pick a colour field with few categories
    (d.profile ? Promise.resolve(d) : datasetsApi.get(d.id)).then(full => {
      if (!full.profile) return;
      // distinct counts are estimates; a column with (nearly) a different value on every row is a key, not a category
      const distinct = Object.fromEntries(full.profile.map(p => [p.name, p.distinct != null && p.distinct <= 0.75 * (p.count - p.nulls) ? p.distinct : 999]));
      const color = defaults(full.columns, g.lat, g.lon, distinct).color;
      if (color) setLayers(ls => ls.map(l => (l.id === id && !l.color ? { ...l, color } : l)));
    }).catch(() => undefined);
  }, []);

  const addOutputLayer = (o: GeoOutput) => {
    const cols = o.columns.map(c => ({ name: c.name, type: c.type,
      role: c.role ?? (isNumeric({ name: c.name, type: c.type } as ColumnInfo) ? 'measure' : 'dimension') }) as ColumnInfo);
    const id = `run:${o.key}:${o.port}`;
    setLayers(ls => (ls.some(l => l.id === id) ? ls : [...ls, { id, kind: 'pipeline', name: `${o.label} (pipeline)`,
      output: { key: o.key, port: o.port }, columns: cols, lat: o.lat, lon: o.lon, ...defaults(cols, o.lat, o.lon), limit: 5000,
      visible: true, slot: ls.length }]));
    setActiveId(id);
  };

  // the dataset the page was opened on (or else the first one), once
  const [seenInitial, setSeenInitial] = useState<string | undefined>(undefined);
  const want = initialDatasetId ?? (layers.length === 0 && !externalPoints?.length ? geoSets[0]?.id : undefined);
  if (want && want !== seenInitial) {
    const d = geoSets.find(x => x.id === want);
    if (d) { setSeenInitial(want); addDatasetLayer(d); }
  }
  // points pushed from the Canvas become (or replace) the canvas layer; the parent is then told they were taken
  const [seenExternal, setSeenExternal] = useState<Row[] | undefined>(undefined);
  if (externalPoints?.length && externalPoints !== seenExternal) {
    setSeenExternal(externalPoints);
    const first = externalPoints[0], keys = Object.keys(first);
    const lat = keys.find(k => /^(lat|latitude)$/i.test(k)) ?? 'lat';
    const lon = keys.find(k => /^(lon|lng|long|longitude)$/i.test(k)) ?? 'lon';
    const cols = keys.map(k => ({ name: k, type: typeof first[k] === 'number' ? 'DOUBLE' : 'VARCHAR',
      role: typeof first[k] === 'number' ? 'measure' : 'dimension' }) as ColumnInfo);
    const rows = externalPoints;
    setLayers(ls => [...ls.filter(l => l.kind !== 'canvas'), { id: 'canvas', kind: 'canvas', name: externalLabel ?? 'From the canvas',
      columns: cols, lat, lon, ...defaults(cols, lat, lon), limit: rows.length, visible: true, slot: ls.length }]);
    setData(d => ({ ...d, canvas: { rows, total: rows.length, error: null, forKey: 'canvas' } }));
    setActiveId('canvas');
  }
  useEffect(() => { if (externalPoints?.length) onExternalPointsConsumed?.(); }, [externalPoints, onExternalPointsConsumed]);

  const remove = (id: string) => {
    setLayers(ls => ls.filter(l => l.id !== id));
    setData(d => { const n = { ...d }; delete n[id]; return n; });
    delete inflight.current[id];
    if (activeId === id) setActiveId(null);
  };

  // ── data for each visible layer: fetched again when its fields change; a stale answer is dropped ──
  // whole rows are fetched (a saved selection keeps every column), so only the row order and limit matter
  const fetchKey = (l: Layer) => (l.kind === 'canvas' ? 'canvas' : [l.lat, l.lon, l.height, l.limit].join('|'));
  const pending = (l: Layer) => l.visible && data[l.id]?.forKey !== fetchKey(l);
  useEffect(() => {
    for (const l of layers) {
      const key = fetchKey(l);
      if (!l.visible || l.kind === 'canvas' || data[l.id]?.forKey === key || inflight.current[l.id] === key) continue;
      inflight.current[l.id] = key;
      const settle = (patch: Omit<LayerData, 'forKey'>) => {
        if (inflight.current[l.id] !== key) return;
        delete inflight.current[l.id];
        setData(d => ({ ...d, [l.id]: { ...patch, forKey: key } }));
      };
      const fail = (e: unknown) => settle({ rows: [], total: null, error: (e as Error).message });
      if (l.kind === 'dataset' && l.datasetId) {
        queries.run({ dataset_id: l.datasetId, limit: l.limit, count_total: true,
          filters: [{ field: l.lat, op: 'not_null' }, { field: l.lon, op: 'not_null' }],
          order_by: l.height ? [{ field: l.height, desc: true }] : [] })
          .then(r => settle({ rows: r.rows, total: r.total ?? null, error: null })).catch(fail);
      } else if (l.kind === 'pipeline' && l.output) {
        flowApi.output(l.output.key, l.output.port, l.limit)
          .then(r => (r.kind === 'table'
            ? settle({ rows: r.table.rows, total: r.table.total ?? null, error: null })
            : fail(new Error('This output is not a table.'))))
          .catch(fail);
      }
    }
  }, [layers, data]);

  const active = layers.find(l => l.id === activeId) ?? null;

  // ── points, time and legend ──
  const visibleLayers = layers.filter(l => l.visible);
  const allPoints = useMemo(() => layers.filter(l => l.visible).flatMap(l => toPoints(l, data[l.id]?.rows ?? [])), [layers, data]);
  const steps = useMemo(() => {
    const asDate = layers.some(l => l.visible && l.time && l.columns.some(c => c.name === l.time && isTemporal(c)));
    return timeSteps(allPoints.map(p => p.time).filter((t): t is number => t != null), asDate);
  }, [allPoints, layers]);
  const stepNow = step != null && step < steps.length ? steps[step] : null;
  const points = useMemo(() => (stepNow
    ? allPoints.filter(p => p.time == null || (p.time >= stepNow.lo && (stepNow.hi === stepNow.lo ? p.time === stepNow.lo : p.time < stepNow.hi)))
    : allPoints), [allPoints, stepNow]);
  useEffect(() => { pointsRef.current = points; rebuildRef.current(points); }, [points]);
  useEffect(() => {
    if (!playing || !steps.length) return;
    const t = setInterval(() => setStep(s => (s == null || s >= steps.length - 1 ? 0 : s + 1)), 700);
    return () => clearInterval(t);
  }, [playing, steps.length]);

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
      cx.fillStyle = '#0b1a2e'; cx.fillRect(0, 0, 1024, 512);
      cx.strokeStyle = '#2f6fa3'; cx.lineWidth = 0.6;
      for (let lat = -90; lat <= 90; lat += 15) { const y = ((90 - lat) / 180) * 512; cx.beginPath(); cx.moveTo(0, y); cx.lineTo(1024, y); cx.stroke(); }
      for (let lon = -180; lon <= 180; lon += 20) { const x = ((lon + 180) / 360) * 1024; cx.beginPath(); cx.moveTo(x, 0); cx.lineTo(x, 512); cx.stroke(); }
      return new THREE.CanvasTexture(c);
    })();
    const sphereGeo = new THREE.SphereGeometry(GLOBE_RADIUS, 64, 64);
    let earthMesh: THREE.Mesh | null = null;
    const buildEarth = (map: THREE.Texture, bumpMap?: THREE.Texture, specularMap?: THREE.Texture) => {
      if (earthMesh) globeGroup.remove(earthMesh);
      const params: THREE.MeshPhongMaterialParameters = { map, specular: new THREE.Color(0x2a4070), shininess: 18 };
      if (bumpMap) { params.bumpMap = bumpMap; params.bumpScale = 0.6; }
      if (specularMap) params.specularMap = specularMap;
      earthMesh = new THREE.Mesh(sphereGeo, new THREE.MeshPhongMaterial(params));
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
    rebuildRef.current(pointsRef.current);

    // Shift-drag: the points inside the rectangle, on the side of the globe facing the camera
    const pick = (b: { x: number; y: number; w: number; h: number }) => {
      const rect = renderer.domElement.getBoundingClientRect();
      globeGroup.updateMatrixWorld();
      const camDir = camera.position.clone().normalize();
      return pointsRef.current.filter(pt => {
        const world = latLonToVec3(pt.lat, pt.lon, GLOBE_RADIUS).applyMatrix4(globeGroup.matrixWorld);
        if (world.clone().normalize().dot(camDir) <= 0.05) return false;                 // far side
        const ndc = world.clone().project(camera);
        const x = ((ndc.x + 1) / 2) * rect.width, y = ((1 - ndc.y) / 2) * rect.height;
        return x >= b.x && x <= b.x + b.w && y >= b.y && y <= b.y + b.h;
      });
    };

    let dragging = false, moved = false, interacting = false, boxing = false, prev = { x: 0, y: 0 }, start = { x: 0, y: 0 };
    const raycaster = new THREE.Raycaster(), mouse = new THREE.Vector2();
    const rectTo = (e: MouseEvent) => {
      const r = renderer.domElement.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
      return { x: Math.min(start.x, x), y: Math.min(start.y, y), w: Math.abs(x - start.x), h: Math.abs(y - start.y) };
    };
    const onDown = (e: MouseEvent) => {
      interacting = true;
      if (e.shiftKey) {
        const r = renderer.domElement.getBoundingClientRect();
        boxing = true; start = { x: e.clientX - r.left, y: e.clientY - r.top };
        return;
      }
      dragging = true; moved = false; prev = { x: e.clientX, y: e.clientY };
    };
    const onUp = (e: MouseEvent) => {
      if (boxing) {
        const b = rectTo(e);
        boxing = false;
        setBox(null);
        if (b.w >= 4 && b.h >= 4) { setBoxSelection(pick(b)); setSelected(null); setSidebarOpen(true); }
      } else if (dragging && !moved && e.target === renderer.domElement) {
        const rect = renderer.domElement.getBoundingClientRect();
        mouse.set(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
        raycaster.setFromCamera(mouse, camera);
        const hit = raycaster.intersectObjects(barsGroup.children, false)[0];
        setSelected(hit ? (hit.object.userData.point as GeoPoint) : null);
        setBoxSelection(null);
      }
      dragging = false;
      setTimeout(() => { interacting = false; }, 1500);
    };
    const onMove = (e: MouseEvent) => {
      if (boxing) { setBox(rectTo(e)); return; }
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
    if (!active || active.kind !== 'dataset' || !active.datasetId) return;
    try {
      const sheet = await sheetsApi.save({
        name: `${active.name} map`, dataset_id: active.datasetId, mark: 'map', filters: [], calculated: [],
        columns: [{ field: active.lon, agg: 'none' }], rows: [{ field: active.lat, agg: 'none' }],
        color: active.color ? { field: active.color } : null, size: active.height ? { field: active.height } : null,
        label: active.label ? { field: active.label } : null, limit: active.limit,
      });
      setPinSheet(sheet);
    } catch (e) { setError((e as Error).message); }
  }, [active]);

  const saveSelection = async () => {
    if (!boxSelection?.length) return;
    try {
      const file = new File([toCsv(boxSelection.map(p => p.row))], 'globe-selection.csv', { type: 'text/csv' });
      const r = await datasetsApi.upload([file], { name: `Globe selection (${boxSelection.length} points)`, tags: ['globe'] });
      r.datasets.forEach(upsert);
      setStatus(`Saved ${boxSelection.length} points as a dataset`);
    } catch (e) { setError((e as Error).message); }
  };

  const listSource = boxSelection ?? points;
  const shownList = useMemo(() => listSource.filter(p => !search || p.name.toLowerCase().includes(search.toLowerCase())).slice(0, 300), [listSource, search]);
  const anyLoading = layers.some(pending);
  const layerName = (id: string) => layers.find(l => l.id === id)?.name ?? '';
  const addable = geoSets.filter(d => !layers.some(l => l.datasetId === d.id));
  const addableOutputs = geoOutputs.filter(o => !layers.some(l => l.id === `run:${o.key}:${o.port}`));

  return (
    <div style={{ width: '100%', height: '100%', display: 'flex', flexDirection: 'column', background: 'var(--bg)', color: 'var(--text)', overflow: 'hidden' }}>
      <PageHeader title="Globe"
        context={layers.length ? `${visibleLayers.length} of ${layers.length} layer${layers.length === 1 ? '' : 's'} · ${points.length.toLocaleString()} points${stepNow ? ` · ${stepNow.label}` : ''}` : 'Data with latitude and longitude, from datasets or pipelines'}
        actions={<>
          {status && <span style={{ fontSize: 12.5, color: 'var(--success)' }}>{status}</span>}
          {anyLoading && <Loader2 size={14} className="spin" />}
          <button style={btn()} onClick={() => setAdding(true)} title="Import a file with latitude/longitude columns"><Plus size={13} /> Add data</button>
          {active?.kind === 'dataset' && <button style={btn()} onClick={pin} title="Pin the selected layer to a dashboard"><Pin size={13} /> Pin to dashboard</button>}
          {active?.kind === 'dataset' && active.datasetId && onOpenInGrid && <button style={btn()} onClick={() => onOpenInGrid(active.datasetId!, active.name)}><Grid3x3 size={13} /> Grid</button>}
          <button style={btn()} onClick={onOpenAuthoring}><BarChart3 size={13} /> Authoring</button>
          <button style={{ ...btn(), width: 28, padding: 0 }} onClick={() => setSidebarOpen(o => !o)} aria-label={sidebarOpen ? 'Hide the point list' : 'Show the point list'} title={sidebarOpen ? 'Hide the point list' : 'Show the point list'}>{sidebarOpen ? <ChevronRight size={14} /> : <ChevronLeft size={14} />}</button>
        </>} />
      {error && <div style={{ ...errorBox, margin: '8px 16px 0', display: 'flex', gap: 8 }}><span style={{ flex: 1 }}>{error}</span><button style={{ ...btn('ghost'), padding: 2, height: 'auto' }} onClick={() => setError(null)} aria-label="Dismiss"><X size={12} /></button></div>}
      <div style={{ flex: 1, display: 'flex', minHeight: 0 }}>
        {/* layers */}
        <aside style={{ width: 270, flexShrink: 0, borderRight: `1px solid ${BORDER}`, background: 'var(--surface)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
          <div style={{ padding: '10px 12px 6px', display: 'flex', alignItems: 'center', gap: 6 }}>
            <Layers size={13} color="var(--text-3)" /><span className="label-caps" style={{ flex: 1 }}>Layers</span>
          </div>
          <div style={{ padding: '0 12px 8px' }}>
            <select name="globe-add-layer" aria-label="Add a layer" style={input} value="" onChange={e => {
              const v = e.target.value;
              if (v.startsWith('ds:')) { const d = geoSets.find(x => x.id === v.slice(3)); if (d) addDatasetLayer(d); }
              else if (v.startsWith('run:')) { const o = geoOutputs.find(x => `run:${x.key}:${x.port}` === v); if (o) addOutputLayer(o); }
            }}>
              <option value="">Add a layer…</option>
              {addable.length > 0 && <optgroup label="Datasets">{addable.map(d => <option key={d.id} value={`ds:${d.id}`}>{d.name}</option>)}</optgroup>}
              {addableOutputs.length > 0 && <optgroup label="Pipeline outputs (this session)">{addableOutputs.map(o => <option key={`${o.key}:${o.port}`} value={`run:${o.key}:${o.port}`}>{o.label}{o.rows != null ? ` · ${o.rows.toLocaleString()} rows` : ''}</option>)}</optgroup>}
            </select>
          </div>
          <div style={{ flex: 1, overflowY: 'auto', padding: '0 8px 8px' }}>
            {!layers.length && <div style={{ fontSize: 12.5, color: MUTED, padding: '6px 6px' }}>{loaded && !geoSets.length && !geoOutputs.length ? 'No data with latitude/longitude columns yet. Use Add data, or run a pipeline whose table has lat/lon columns.' : 'Add a layer to begin.'}</div>}
            {layers.map(l => {
              const d = data[l.id];
              const isActive = l.id === activeId;
              const opts = l.columns.filter(c => c.name !== l.lat && c.name !== l.lon);
              const field = (key: 'height' | 'color' | 'label' | 'time', labelText: string, none: string, cols: ColumnInfo[]) => (
                <label style={{ display: 'grid', gridTemplateColumns: '58px 1fr', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--text-2)' }}>
                  {labelText}
                  <select name={`globe-${key}`} style={{ ...input, height: 26, fontSize: 12 }} value={l[key]} onChange={e => update(l.id, { [key]: e.target.value })}>
                    <option value="">{none}</option>
                    {cols.map(c => <option key={c.name} value={c.name}>{c.name}</option>)}
                  </select>
                </label>
              );
              return (
                <div key={l.id} style={{ border: `1px solid ${isActive ? 'var(--accent)' : BORDER}`, borderRadius: 'var(--radius-panel)', marginBottom: 6, background: 'var(--surface)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '6px 8px', cursor: 'pointer' }} onClick={() => setActiveId(isActive ? null : l.id)}>
                    <span style={{ display: 'flex', flexShrink: 0 }}>
                      {(l.color ? PALETTE.slice(0, 3) : [PALETTE[l.slot % PALETTE.length]]).map(c => <span key={c} style={{ width: l.color ? 4 : 9, height: 9, background: c }} />)}
                    </span>
                    <span style={{ flex: 1, minWidth: 0, fontSize: 12.5, fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', opacity: l.visible ? 1 : 0.5 }}>{l.name}</span>
                    {pending(l) && <Loader2 size={11} className="spin" />}
                    <button style={{ ...btn('ghost'), width: 22, height: 22, padding: 0 }} onClick={e => { e.stopPropagation(); update(l.id, { visible: !l.visible }); }} aria-label={l.visible ? 'Hide layer' : 'Show layer'} title={l.visible ? 'Hide' : 'Show'}>{l.visible ? <Eye size={12} /> : <EyeOff size={12} />}</button>
                    <button style={{ ...btn('ghost'), width: 22, height: 22, padding: 0 }} onClick={e => { e.stopPropagation(); remove(l.id); }} aria-label="Remove layer" title="Remove"><Trash2 size={12} /></button>
                  </div>
                  {d && (
                    <div className="num" style={{ fontSize: 11.5, color: d.error ? 'var(--danger)' : MUTED, padding: '0 8px 6px' }}>
                      {d.error ?? `${d.rows.length.toLocaleString()} points${d.total != null && d.total > d.rows.length ? ` of ${d.total.toLocaleString()}` : ''}`}
                    </div>
                  )}
                  {isActive && (
                    <div style={{ display: 'grid', gap: 5, padding: '6px 8px 8px', borderTop: '1px solid var(--line)' }}>
                      {field('height', 'Height', '(same for all)', opts.filter(c => c.role === 'measure' || isNumeric(c)))}
                      {field('color', 'Colour', '(one colour)', opts)}
                      {field('label', 'Label', '(coordinates)', opts)}
                      {field('time', 'Time', '(none)', opts.filter(c => isTemporal(c) || isNumeric(c)))}
                      {l.kind !== 'canvas' && (
                        <label style={{ display: 'grid', gridTemplateColumns: '58px 1fr', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--text-2)' }}>
                          Points
                          <select name="globe-limit" style={{ ...input, height: 26, fontSize: 12 }} value={l.limit} onChange={e => update(l.id, { limit: Number(e.target.value) })}>
                            {LIMITS.map(n => <option key={n} value={n}>at most {n.toLocaleString()}</option>)}
                          </select>
                        </label>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </aside>

        {/* globe */}
        <div style={{ flex: 1, position: 'relative', minWidth: 0 }}>
          <div ref={mountRef} style={{ position: 'absolute', inset: 0 }} />
          {box && <div style={{ position: 'absolute', left: box.x, top: box.y, width: box.w, height: box.h, border: '1px dashed var(--accent)', background: 'color-mix(in srgb, var(--accent) 12%, transparent)', pointerEvents: 'none' }} />}
          {visibleLayers.length > 0 && (
            <div style={{ position: 'absolute', left: 12, top: 12, maxWidth: 240, maxHeight: 'calc(100% - 110px)', overflow: 'hidden', display: 'grid', alignContent: 'start', gap: 8, pointerEvents: 'none' }}>
              {visibleLayers.map(l => {
                const lg = legendFor(l, data[l.id]?.rows ?? []);
                return (
                  <div key={l.id} style={{ background: 'color-mix(in srgb, var(--surface) 88%, transparent)', border: `1px solid ${BORDER}`, borderRadius: 'var(--radius-panel)', padding: '6px 8px', fontSize: 11.5 }}>
                    <div style={{ fontWeight: 600, marginBottom: 3, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{l.name}</div>
                    {!l.color && <div style={{ display: 'flex', gap: 5, alignItems: 'center' }}><span style={{ width: 9, height: 9, borderRadius: 2, background: PALETTE[l.slot % PALETTE.length] }} />all points</div>}
                    {lg.cats.map(c => <div key={c.label} style={{ display: 'flex', gap: 5, alignItems: 'center' }}><span style={{ width: 9, height: 9, borderRadius: 2, background: c.color }} />{c.label}</div>)}
                    {lg.moreCats > 0 && <div style={{ color: MUTED }}>+{lg.moreCats} more ({l.color})</div>}
                    {lg.colorRange && <div style={{ display: 'flex', gap: 5, alignItems: 'center' }}><span style={{ width: 40, height: 7, borderRadius: 2, background: 'linear-gradient(90deg,#56B4E9,#D55E00)' }} />{l.color}: {formatNumber(lg.colorRange[0])} – {formatNumber(lg.colorRange[1])}</div>}
                    {lg.heightRange && <div style={{ color: MUTED }}>height: {l.height} {formatNumber(lg.heightRange[0])} – {formatNumber(lg.heightRange[1])}</div>}
                  </div>
                );
              })}
            </div>
          )}
          {steps.length > 1 && (
            <div style={{ position: 'absolute', left: 12, right: 12, bottom: 34, display: 'flex', alignItems: 'center', gap: 8, background: 'color-mix(in srgb, var(--surface) 90%, transparent)', border: `1px solid ${BORDER}`, borderRadius: 'var(--radius-panel)', padding: '6px 10px' }}>
              <button style={{ ...btn('ghost'), width: 26, height: 26, padding: 0 }} onClick={() => { if (step == null) setStep(0); setPlaying(p => !p); }} aria-label={playing ? 'Pause' : 'Play through time'} title={playing ? 'Pause' : 'Play through time'}>{playing ? <Pause size={13} /> : <Play size={13} />}</button>
              {/* the first position (-1) is all times */}
              <input name="globe-time" type="range" min={-1} max={steps.length - 1} value={step ?? -1} aria-label="Time"
                onChange={e => { const v = Number(e.target.value); setPlaying(false); setStep(v < 0 ? null : v); }} style={{ flex: 1, accentColor: 'var(--accent)' }} />
              <span className="num" style={{ fontSize: 12, minWidth: 130, textAlign: 'right' }}>{stepNow ? stepNow.label : 'all times'}</span>
              <button style={{ ...btn('ghost'), height: 26 }} onClick={() => { setPlaying(false); setStep(null); }} disabled={step == null}>All times</button>
            </div>
          )}
          {layers.length > 0 && (
            <div style={{ position: 'absolute', left: 12, bottom: 10, fontSize: 12, color: MUTED }}>
              drag to rotate · scroll to zoom · click a bar · Shift-drag to select an area
            </div>
          )}
        </div>

        {/* points */}
        {sidebarOpen && (
          <div style={{ width: 300, flexShrink: 0, borderLeft: `1px solid ${BORDER}`, display: 'flex', flexDirection: 'column', background: 'var(--surface)' }}>
            {boxSelection && (
              <div style={{ padding: '8px 10px', borderBottom: `1px solid ${BORDER}`, display: 'flex', alignItems: 'center', gap: 6 }}>
                <span style={{ flex: 1, fontSize: 12.5, fontWeight: 600 }}>{boxSelection.length.toLocaleString()} selected</span>
                <button style={{ ...btn('primary', !boxSelection.length), height: 26 }} disabled={!boxSelection.length} onClick={saveSelection} title="Save the selected points as a dataset"><Save size={12} /> Save as dataset</button>
                <button style={{ ...btn('ghost'), width: 26, height: 26, padding: 0 }} onClick={() => setBoxSelection(null)} aria-label="Clear the selection"><X size={12} /></button>
              </div>
            )}
            <div style={{ padding: 10, borderBottom: `1px solid ${BORDER}` }}>
              <input name="globe-search" style={input} value={search} onChange={e => setSearch(e.target.value)} placeholder="Search points…" aria-label="Search points" />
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
                  {layers.length > 1 && <div style={{ fontSize: 11.5, color: MUTED, paddingLeft: 15, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{layerName(p.layer)}</div>}
                </button>
              ))}
              {listSource.length > shownList.length && <div style={{ fontSize: 12, color: MUTED, padding: 8 }}>Showing the first {shownList.length} — search to narrow down.</div>}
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
          if (geo) { addDatasetLayer(geo); setStatus(null); }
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
