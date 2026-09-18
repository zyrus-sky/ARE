/**
 * Renders a SheetResult exactly as the backend computed it: the encoding names which result columns go on
 * which channel. Used by Authoring, dashboard widgets and pinned globe layers.
 */
import { useMemo } from 'react';
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer,
  Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis,
} from 'recharts';
import { CircleMarker, MapContainer, TileLayer, Tooltip as MapTooltip } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import type { SheetResult } from '../../../../../packages/types/src/dataset';

export const PALETTES: Record<string, string[]> = {
  tableau10: ['#4e79a7', '#f28e2b', '#e15759', '#76b7b2', '#59a14f', '#edc948', '#b07aa1', '#ff9da7', '#9c755f', '#bab0ac'],
  // default: Okabe-Ito, distinguishable with colour-vision deficiencies (docs/DESIGN.md), then darker variants
  vivid: ['#0072B2', '#E69F00', '#009E73', '#D55E00', '#CC79A7', '#56B4E9', '#8C8C8C', '#004F7C', '#A16F00', '#006E50'],
  // viridis steps: perceptually uniform, for ordered categories
  ocean: ['#440154', '#482878', '#3E4A89', '#31688E', '#26828E', '#1F9E89', '#35B779', '#6DCD59', '#B4DE2C', '#FDE725'],
  warm: ['#D55E00', '#E69F00', '#CC79A7', '#A63603', '#F0A35E', '#8C510A', '#BF812D', '#DFC27D', '#B2182B', '#EF8A62'],
};
const MAX_SERIES = 20;
const AXIS = { fontSize: 12, fill: 'var(--text-2)' };
const GRID = 'var(--line)';

type Row = Record<string, unknown>;

export function formatNumber(v: unknown): string {
  if (typeof v !== 'number') return v == null ? '∅' : String(v);
  const a = Math.abs(v);
  if (a >= 1e9) return `${(v / 1e9).toFixed(1)}B`;
  if (a >= 1e6) return `${(v / 1e6).toFixed(1)}M`;
  if (a >= 1e4) return `${(v / 1e3).toFixed(1)}K`;
  return Number.isInteger(v) ? v.toLocaleString() : v.toLocaleString(undefined, { maximumFractionDigits: 3 });
}

function label(v: unknown): string {
  if (v == null) return '∅';
  if (typeof v === 'string' && /^\d{4}-\d{2}-\d{2}T00:00:00/.test(v)) return v.slice(0, 10);
  return typeof v === 'number' ? formatNumber(v) : String(v);
}

/** One row per x category; one series per measure, or per colour value when colour is a dimension. */
function pivot(rows: Row[], xKeys: string[], yKey: string, colorKey: string | null) {
  const key = (r: Row) => xKeys.map(k => label(r[k])).join(' · ');
  const order: string[] = [];
  const map = new Map<string, Row>();
  const series = new Set<string>();
  for (const r of rows) {
    const k = key(r);
    if (!map.has(k)) { map.set(k, { __x: k }); order.push(k); }
    const s = colorKey ? label(r[colorKey]) : yKey;
    series.add(s);
    map.get(k)![s] = r[yKey];
  }
  return { data: order.map(k => map.get(k)!), series: [...series].slice(0, MAX_SERIES) };
}

interface Props {
  sheet: SheetResult;
  palette?: string | null;
  height?: number | string;
  compact?: boolean;
}

export function ChartView({ sheet, palette, height = '100%', compact = false }: Props) {
  const colors = PALETTES[palette ?? ''] ?? PALETTES.vivid;
  const { mark, encoding: enc, result } = sheet;
  const rows = result.rows;
  const measureNames = useMemo(() => new Set(result.columns.filter(c => c.role === 'measure').map(c => c.name)), [result.columns]);

  const cartesian = useMemo(() => {
    if (!['bar', 'line', 'area', 'histogram'].includes(mark)) return null;
    // Horizontal when the measure sits on Columns (x) and the categories on Rows (y)
    const horizontal = mark === 'bar' && enc.x.length > 0 && enc.x.every(k => measureNames.has(k)) && enc.y.some(k => !measureNames.has(k));
    const cats = horizontal ? enc.y.filter(k => !measureNames.has(k)) : enc.x.filter(k => !measureNames.has(k));
    const meas = horizontal ? enc.x.filter(k => measureNames.has(k)) : enc.y.filter(k => measureNames.has(k));
    const colorDim = enc.color && !measureNames.has(enc.color) ? enc.color : null;
    if (colorDim && meas.length === 1) {
      const { data, series } = pivot(rows, cats, meas[0], colorDim);
      return { horizontal, data, series, stacked: mark !== 'line' };
    }
    const data = rows.map(r => ({ __x: cats.map(k => label(r[k])).join(' · ') || '(all)', ...Object.fromEntries(meas.map(m => [m, r[m]])) }));
    return { horizontal, data, series: meas, stacked: false };
  }, [mark, enc, rows, measureNames]);

  if (!rows.length) return <Empty text="No rows match" />;

  if (mark === 'kpi') {
    const row = rows[0];
    const cols = result.columns.map(c => c.name);
    return (
      <div style={{ height, display: 'flex', alignItems: 'center', justifyContent: 'space-evenly', flexWrap: 'wrap', gap: 16 }}>
        {cols.map(c => (
          <div key={c} style={{ textAlign: 'center' }}>
            <div className="num" style={{ fontSize: compact ? 26 : 36, fontWeight: 600, color: 'var(--text)' }}>{formatNumber(row[c])}</div>
            <div style={{ fontSize: 12, color: 'var(--text-3)', marginTop: 4 }}>{c}</div>
          </div>
        ))}
      </div>
    );
  }

  if (mark === 'table') return <ResultTable sheet={sheet} height={height} />;

  if (mark === 'map') return <PointMap sheet={sheet} colors={colors} height={height} />;

  if (mark === 'pie') {
    const name = enc.x.find(k => !measureNames.has(k)) ?? enc.y.find(k => !measureNames.has(k)) ?? enc.color ?? '';
    const value = [...enc.y, ...enc.x].find(k => measureNames.has(k)) ?? '';
    const data = rows.map(r => ({ name: label(r[name]), value: Number(r[value]) || 0 }));
    return (
      <ResponsiveContainer width="100%" height={height as number}>
        <PieChart>
          <Pie data={data} dataKey="value" nameKey="name" innerRadius="45%" outerRadius="80%" paddingAngle={1}
            label={compact ? false : ({ name: n, percent }: { name?: string; percent?: number }) => `${n} ${((percent ?? 0) * 100).toFixed(0)}%`}>
            {data.map((_, i) => <Cell key={i} fill={colors[i % colors.length]} stroke="none" />)}
          </Pie>
          <Tooltip formatter={v => formatNumber(Number(v))} contentStyle={tooltipStyle} />
          {!compact && <Legend wrapperStyle={{ fontSize: 12 }} />}
        </PieChart>
      </ResponsiveContainer>
    );
  }

  if (mark === 'scatter') {
    const xKey = enc.x.find(k => measureNames.has(k)) ?? enc.x[0];
    const yKey = enc.y.find(k => measureNames.has(k)) ?? enc.y[0];
    const colorDim = enc.color && !measureNames.has(enc.color) ? enc.color : null;
    const groups = new Map<string, Row[]>();
    for (const r of rows) {
      const g = colorDim ? label(r[colorDim]) : 'all';
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g)!.push(r);
    }
    return (
      <ResponsiveContainer width="100%" height={height as number}>
        <ScatterChart margin={{ top: 10, right: 16, bottom: 10, left: 4 }}>
          <CartesianGrid stroke={GRID} />
          <XAxis type="number" dataKey={xKey} name={xKey} tick={AXIS} tickFormatter={formatNumber} />
          <YAxis type="number" dataKey={yKey} name={yKey} tick={AXIS} tickFormatter={formatNumber} width={56} />
          {enc.size && <ZAxis type="number" dataKey={enc.size} range={[20, 400]} name={enc.size} />}
          <Tooltip contentStyle={tooltipStyle} formatter={v => formatNumber(Number(v))} />
          {colorDim && !compact && <Legend wrapperStyle={{ fontSize: 12 }} />}
          {[...groups.entries()].slice(0, MAX_SERIES).map(([g, data], i) => (
            <Scatter key={g} name={g} data={data} fill={colors[i % colors.length]} fillOpacity={0.75} />
          ))}
        </ScatterChart>
      </ResponsiveContainer>
    );
  }

  if (!cartesian) return <ResultTable sheet={sheet} height={height} />;
  const { horizontal, data, series, stacked } = cartesian;
  // A line or area through one point draws nothing: show the single value as a bar
  const shape = (mark === 'line' || mark === 'area') && data.length < 2 ? 'bar' : mark;
  const catAxis = horizontal
    ? <YAxis type="category" dataKey="__x" tick={AXIS} width={110} interval={0} />
    : <XAxis dataKey="__x" tick={AXIS} interval="preserveStartEnd" minTickGap={8} />;
  const valAxis = horizontal
    ? <XAxis type="number" tick={AXIS} tickFormatter={formatNumber} />
    : <YAxis tick={AXIS} tickFormatter={formatNumber} width={56} />;
  const common = { data, margin: { top: 10, right: 16, bottom: 4, left: 4 } };
  const legend = series.length > 1 && !compact ? <Legend wrapperStyle={{ fontSize: 12 }} /> : null;
  const tip = <Tooltip contentStyle={tooltipStyle} formatter={v => formatNumber(Number(v))} />;

  return (
    <ResponsiveContainer width="100%" height={height as number}>
      {shape === 'line' ? (
        <LineChart {...common}>
          <CartesianGrid stroke={GRID} />{catAxis}{valAxis}{tip}{legend}
          {series.map((s, i) => <Line key={s} type="monotone" dataKey={s} stroke={colors[i % colors.length]} strokeWidth={2} dot={data.length < 60} connectNulls />)}
        </LineChart>
      ) : shape === 'area' ? (
        <AreaChart {...common}>
          <CartesianGrid stroke={GRID} />{catAxis}{valAxis}{tip}{legend}
          {series.map((s, i) => <Area key={s} type="monotone" dataKey={s} stackId={stacked ? 'a' : undefined} stroke={colors[i % colors.length]} fill={colors[i % colors.length]} fillOpacity={0.3} />)}
        </AreaChart>
      ) : (
        <BarChart {...common} layout={horizontal ? 'vertical' : 'horizontal'} barCategoryGap={mark === 'histogram' ? 1 : '15%'}>
          <CartesianGrid stroke={GRID} />{catAxis}{valAxis}{tip}{legend}
          {series.map((s, i) => <Bar key={s} dataKey={s} stackId={stacked ? 'a' : undefined} fill={colors[i % colors.length]} radius={stacked ? 0 : 3} />)}
        </BarChart>
      )}
    </ResponsiveContainer>
  );
}

const tooltipStyle: React.CSSProperties = { background: 'var(--surface)', border: '1px solid var(--line-strong)', borderRadius: 'var(--radius-control)', fontSize: 12, color: 'var(--text)', boxShadow: 'var(--shadow-float)' };

function Empty({ text }: { text: string }) {
  return <div style={{ height: '100%', minHeight: 80, display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-3)', fontSize: 12 }}>{text}</div>;
}

export function ResultTable({ sheet, height = '100%' }: { sheet: SheetResult; height?: number | string }) {
  const { columns, rows } = sheet.result;
  return (
    <div style={{ height, overflow: 'auto' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
        <thead>
          <tr>{columns.map(c => <th key={c.name} style={{ position: 'sticky', top: 0, background: 'var(--surface)', textAlign: c.role === 'measure' ? 'right' : 'left', padding: '6px 8px', color: 'var(--text-2)', borderBottom: '1px solid var(--line)', whiteSpace: 'nowrap' }}>{c.name}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>{columns.map(c => <td key={c.name} style={{ padding: '5px 8px', borderBottom: '1px solid var(--line)', textAlign: c.role === 'measure' ? 'right' : 'left', color: 'var(--text)', whiteSpace: 'nowrap' }}>{label(r[c.name])}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PointMap({ sheet, colors, height }: { sheet: SheetResult; colors: string[]; height: number | string }) {
  const { encoding: enc, result } = sheet;
  const lat = enc.lat!, lon = enc.lon!;
  const pts = result.rows.filter(r => typeof r[lat] === 'number' && typeof r[lon] === 'number');
  const colorVals = enc.color ? [...new Set(pts.map(p => label(p[enc.color!])))] : [];
  const sizeVals = enc.size ? pts.map(p => Number(p[enc.size!])).filter(Number.isFinite) : [];
  const [smin, smax] = sizeVals.length ? [Math.min(...sizeVals), Math.max(...sizeVals)] : [0, 0];
  const radius = (p: Row) => {
    if (!enc.size || smax === smin) return 6;
    return 4 + 14 * ((Number(p[enc.size]) - smin) / (smax - smin));
  };
  const lats = pts.map(p => p[lat] as number), lons = pts.map(p => p[lon] as number);
  const bounds: [[number, number], [number, number]] | undefined = pts.length
    ? [[Math.min(...lats), Math.min(...lons)], [Math.max(...lats), Math.max(...lons)]] : undefined;
  return (
    <div style={{ height, minHeight: 200, borderRadius: 'var(--radius-panel)', overflow: 'hidden' }}>
      <MapContainer bounds={bounds} boundsOptions={{ padding: [30, 30], maxZoom: 9 }} center={bounds ? undefined : [20, 0]} zoom={bounds ? undefined : 2}
        style={{ width: '100%', height: '100%', background: 'var(--surface)' }} worldCopyJump>
        <TileLayer url={`https://{s}.basemaps.cartocdn.com/${document.documentElement.dataset.theme === 'dark' ? 'dark_all' : 'light_all'}/{z}/{x}/{y}{r}.png`} attribution="© OpenStreetMap, © CARTO" />
        {pts.map((p, i) => {
          const c = enc.color ? colors[colorVals.indexOf(label(p[enc.color])) % colors.length] : colors[0];
          return (
            <CircleMarker key={i} center={[p[lat] as number, p[lon] as number]} radius={radius(p)}
              pathOptions={{ color: c, fillColor: c, fillOpacity: 0.7, weight: 1 }}>
              <MapTooltip>
                {enc.label ? <b>{label(p[enc.label])}<br /></b> : null}
                {Object.entries(p).filter(([k]) => k !== lat && k !== lon).slice(0, 6).map(([k, v]) => <div key={k}>{k}: {label(v)}</div>)}
              </MapTooltip>
            </CircleMarker>
          );
        })}
      </MapContainer>
    </div>
  );
}
