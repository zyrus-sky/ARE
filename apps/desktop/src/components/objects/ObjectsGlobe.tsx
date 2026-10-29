/**
 * The Globe lens (decision D4: MapLibre GL + deck.gl): every object with a latitude and longitude as a point on a
 * globe, the current one highlighted, and its outline when it has one (a Geometry property: GeoJSON files). A site's
 * index and change rasters (Index / Change over a site) are draped over it: before, after and the change between them,
 * or one date of an index series, on fixed colour scales so dates compare by eye.
 * Loaded on demand (React.lazy) so the map libraries stay out of the main bundle.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import * as maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
// MapLibre's worker, bundled by Vite: MapLibre would look for it next to its own module, which bundling moves
import maplibreWorker from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import { MapboxOverlay } from '@deck.gl/mapbox';
import { GeoJsonLayer, ScatterplotLayer } from '@deck.gl/layers';
import { Segmented } from '../ui/Segmented';
import { locate, objectsApi, type ObjRaster, type ResearchObj } from './objectsApi';

interface Point { id: string; label: string; position: [number, number]; current: boolean }
type Role = ObjRaster['role'];
const ROLE_TEXT: Record<Role, string> = { before: 'Before', after: 'After', change: 'Change', index: 'Index' };
const INDEX_TEXT: Record<string, string> = { ndvi: 'NDVI', ndwi: 'NDWI', ndmi: 'NDMI', nbr: 'NBR' };
const day = (d: string | null) => (d ? d.split(' → ').map(x => x.slice(0, 10)).join(' → ') : '');
const keyOf = (r: ObjRaster) => `${r.property}/${r.name}`;
const selectStyle: React.CSSProperties = { height: 28, fontSize: 12.5, border: '1px solid var(--line-strong)', borderRadius: 'var(--radius-control)', background: 'var(--surface)', color: 'var(--text)' };

function isDark(): boolean {
  const t = document.documentElement.dataset.theme;
  return t ? t === 'dark' : window.matchMedia('(prefers-color-scheme: dark)').matches;
}

maplibregl.setWorkerUrl(maplibreWorker);

export default function ObjectsGlobe({ objects, currentId, onSelect }: { objects: ResearchObj[]; currentId: string; onSelect: (id: string) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const overlayRef = useRef<MapboxOverlay | null>(null);
  const [found, setFound] = useState<{ id: string; geo: GeoJSON.GeoJSON } | null>(null);
  const [styled, setStyled] = useState(false);
  const [rasters, setRasters] = useState<{ id: string; list: ObjRaster[] } | null>(null);
  const [picked, setPicked] = useState<{ property: string; key: string } | null>(null);
  const current = objects.find(o => o.id === currentId);

  useEffect(() => {
    const dark = isDark();
    const map = new maplibregl.Map({
      container: box.current!,
      // OpenFreeMap: free vector tiles from OpenStreetMap data, no key (CARTO's raster tiles now need one)
      style: `https://tiles.openfreemap.org/styles/${dark ? 'dark' : 'positron'}`,
      center: [10, 15], zoom: 1.3, attributionControl: { compact: true },
    });
    map.on('style.load', () => { map.setProjection({ type: 'globe' }); setStyled(true); });
    map.addControl(new maplibregl.NavigationControl({ showCompass: true }), 'top-right');
    const overlay = new MapboxOverlay({ layers: [], getTooltip: ({ object }) => (object && (object as Point).label) || null });
    map.addControl(overlay);
    mapRef.current = map;
    overlayRef.current = overlay;
    return () => { map.remove(); mapRef.current = null; overlayRef.current = null; };
  }, []);

  // the current object's outline: the first GeoJSON file of a Geometry property
  useEffect(() => {
    const geom = current && Object.entries(current.properties).find(([, p]) => p.type === 'Geometry');
    if (!current || !geom) return;
    let alive = true;
    objectsApi.files(current.id, geom[0]).then(async list => {
      const f = list.find(x => /\.(geo)?json$/i.test(x.name));
      if (!f) return null;
      const r = await fetch(objectsApi.fileUrl(current.id, geom[0], f.name));
      return r.ok ? (await r.json()) as GeoJSON.GeoJSON : null;
    }).then(g => { if (alive && g) setFound({ id: current.id, geo: g }); }).catch(() => undefined);
    return () => { alive = false; };
  }, [current]);

  // the current object's rasters (only when it has a Raster property)
  const hasRasters = !!current && Object.values(current.properties).some(p => p.type === 'Raster');
  useEffect(() => {
    if (!current || !hasRasters) return;
    let alive = true;
    objectsApi.rasters(current.id).then(list => { if (alive) setRasters({ id: current.id, list }); }).catch(() => undefined);
    return () => { alive = false; };
  }, [current, hasRasters]);
  const list = useMemo(() => (rasters?.id === currentId ? rasters.list : []), [rasters, currentId]);
  const properties = [...new Set(list.map(r => r.property))];               // newest first
  const property = picked && properties.includes(picked.property) ? picked.property : properties[0];
  const group = list.filter(r => r.property === property);
  const isChange = group.some(r => r.role === 'change');
  const shown = group.find(r => keyOf(r) === picked?.key) ?? (isChange ? group.find(r => r.role === 'change') : group[group.length - 1]) ?? null;

  // the chosen raster as an image layer on the map, under the points; the view moves to it when the set changes
  const fitted = useRef<string | null>(null);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styled) return;
    if (map.getLayer('site-raster')) map.removeLayer('site-raster');
    if (map.getSource('site-raster')) map.removeSource('site-raster');
    if (!shown) return;
    const coords = shown.corners as [[number, number], [number, number], [number, number], [number, number]];
    map.addSource('site-raster', { type: 'image', url: objectsApi.rasterUrl(currentId, shown.property, shown.name), coordinates: coords });
    map.addLayer({ id: 'site-raster', type: 'raster', source: 'site-raster', paint: { 'raster-opacity': 0.9, 'raster-resampling': 'nearest', 'raster-fade-duration': 0 } });
    const set = `${currentId}/${shown.property}`;
    if (fitted.current !== set) {
      fitted.current = set;
      const lons = coords.map(c => c[0]), lats = coords.map(c => c[1]);
      map.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 60, duration: 1200, maxZoom: 15 });
    }
  }, [shown, styled, currentId]);

  const area = found?.id === currentId ? found.geo : null;
  useEffect(() => {
    const points: Point[] = objects.flatMap(o => { const p = locate(o); return p ? [{ id: o.id, label: o.label, position: p, current: o.id === currentId }] : []; });
    overlayRef.current?.setProps({
      layers: [
        ...(area ? [new GeoJsonLayer({ id: 'area', data: area, stroked: true, filled: true, getFillColor: [230, 159, 0, 50], getLineColor: [230, 159, 0, 230], lineWidthMinPixels: 2 })] : []),
        new ScatterplotLayer<Point>({
          id: 'objects', data: points, pickable: true, radiusUnits: 'pixels', stroked: true, lineWidthUnits: 'pixels',
          getPosition: d => d.position, getRadius: d => (d.current ? 9 : 6), getLineWidth: d => (d.current ? 2 : 1),
          getFillColor: d => (d.current ? [213, 94, 0, 235] : [0, 114, 178, 210]), getLineColor: [255, 255, 255, 220],
          onClick: info => { if (info.object) onSelect((info.object as Point).id); },
          updateTriggers: { getRadius: currentId, getFillColor: currentId, getLineWidth: currentId },
        }),
      ],
    });
    const here = current && locate(current);
    if (here && mapRef.current && !hasRasters) mapRef.current.easeTo({ center: here, zoom: Math.max(mapRef.current.getZoom(), 3), duration: 900 });
  }, [objects, currentId, current, area, onSelect, hasRasters]);

  const placed = objects.filter(o => locate(o)).length;
  return (
    <div style={{ display: 'grid', gap: 6 }}>
      {group.length > 0 && (
        <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
          {properties.length > 1 && (
            <select aria-label="Rasters" value={property} onChange={e => setPicked({ property: e.target.value, key: '' })} style={selectStyle}>
              {properties.map(p => <option key={p} value={p}>{p}</option>)}
            </select>
          )}
          {isChange ? (
            <Segmented<string> label="Before, after or change" value={shown ? keyOf(shown) : ''}
              options={(['before', 'after', 'change'] as Role[]).flatMap(role => group.filter(r => r.role === role).map(r => [keyOf(r), ROLE_TEXT[role]] as [string, string]))}
              onChange={key => setPicked({ property: property!, key })} />
          ) : (
            <select aria-label="Date" value={shown ? keyOf(shown) : ''} onChange={e => setPicked({ property: property!, key: e.target.value })} style={selectStyle}>
              {group.map(r => <option key={keyOf(r)} value={keyOf(r)}>{day(r.datetime) || r.name}</option>)}
            </select>
          )}
          {shown && <RasterLegend r={shown} />}
        </div>
      )}
      <div ref={box} style={{ height: 480, borderRadius: 'var(--radius-panel)', overflow: 'hidden', border: '1px solid var(--line)' }} />
      <div style={{ fontSize: 12, color: 'var(--text-3)' }}>
        {placed} of {objects.length} objects have a latitude and longitude{current && !locate(current) ? '; this one has none (set lat and lon to place it)' : ''}. Click a point to open it.
      </div>
    </div>
  );
}

/** The colour scale of the raster on the map (a data legend), with what it shows and when. */
function RasterLegend({ r }: { r: ObjRaster }) {
  const name = INDEX_TEXT[r.index] ?? r.index.toUpperCase();
  const signed = (v: number) => (r.role === 'change' && v > 0 ? `+${v}` : v < 0 ? `−${Math.abs(v)}` : `${v}`);
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--text-2)' }}>
      <span style={{ fontWeight: 600, color: 'var(--text)' }}>{r.role === 'change' ? `Change in ${name}` : name}</span>
      <span style={{ fontVariantNumeric: 'tabular-nums' }}>{signed(r.legend.min)}</span>
      <span aria-hidden style={{ width: 120, height: 8, borderRadius: 2, border: '1px solid var(--line)', background: `linear-gradient(to right, ${r.legend.stops.join(', ')})` }} />
      <span style={{ fontVariantNumeric: 'tabular-nums' }}>{signed(r.legend.max)}</span>
      <span style={{ color: 'var(--text-3)' }}>
        {day(r.datetime)}{r.mean != null ? ` · mean ${signed(Number(r.mean.toFixed(3)))}` : ''}{r.clear < 1 ? ` · ${Math.round(r.clear * 100)}% clear` : ''}
      </span>
    </div>
  );
}
