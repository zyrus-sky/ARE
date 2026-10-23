/**
 * The Globe lens (decision D4: MapLibre GL + deck.gl): every object with a latitude and longitude as a point on a
 * globe, the current one highlighted, and its outline when it has one (a Geometry property: GeoJSON files).
 * Loaded on demand (React.lazy) so the map libraries stay out of the main bundle.
 */
import { useEffect, useRef, useState } from 'react';
import * as maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
// MapLibre's worker, bundled by Vite: MapLibre would look for it next to its own module, which bundling moves
import maplibreWorker from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import { MapboxOverlay } from '@deck.gl/mapbox';
import { GeoJsonLayer, ScatterplotLayer } from '@deck.gl/layers';
import { locate, objectsApi, type ResearchObj } from './objectsApi';

interface Point { id: string; label: string; position: [number, number]; current: boolean }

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
  const current = objects.find(o => o.id === currentId);

  useEffect(() => {
    const dark = isDark();
    const map = new maplibregl.Map({
      container: box.current!,
      // OpenFreeMap: free vector tiles from OpenStreetMap data, no key (CARTO's raster tiles now need one)
      style: `https://tiles.openfreemap.org/styles/${dark ? 'dark' : 'positron'}`,
      center: [10, 15], zoom: 1.3, attributionControl: { compact: true },
    });
    map.on('style.load', () => map.setProjection({ type: 'globe' }));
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
    if (here && mapRef.current) mapRef.current.easeTo({ center: here, zoom: Math.max(mapRef.current.getZoom(), 3), duration: 900 });
  }, [objects, currentId, current, area, onSelect]);

  const placed = objects.filter(o => locate(o)).length;
  return (
    <div style={{ display: 'grid', gap: 6 }}>
      <div ref={box} style={{ height: 480, borderRadius: 'var(--radius-panel)', overflow: 'hidden', border: '1px solid var(--line)' }} />
      <div style={{ fontSize: 12, color: 'var(--text-3)' }}>
        {placed} of {objects.length} objects have a latitude and longitude{current && !locate(current) ? '; this one has none (set lat and lon to place it)' : ''}. Click a point to open it.
      </div>
    </div>
  );
}
