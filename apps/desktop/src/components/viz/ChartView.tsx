/**
 * Renders a SheetResult exactly as the backend computed it: the encoding names which result columns go on
 * which channel. Used by Authoring, dashboard widgets and pinned globe layers.
 * With onPick, clicking a bar, slice, point or table row hands back the row it stands for (dashboards cross-filter
 * with it); `picked` dims the bars and slices that do not match it.
 */
import { useMemo } from 'react';
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, Line, LineChart, Pie, PieChart, ResponsiveContainer,
  Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis,
} from 'recharts';
import { CircleMarker, MapContainer, TileLayer, Tooltip as MapTooltip } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import type { SheetResult } from '../../../../../packages/types/src/dataset';
import { PALETTES, formatNumber } from './chartFormat';

const MAX_SERIES = 20;
const AXIS = { fontSize: 12, fill: 'var(--text-2)' };
const GRID = 'var(--line)';

type Row = Record<string, unknown>;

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
  const raw = new Map<string, unknown>();            // series label → the colour value it stands for
  for (const r of rows) {
    const k = key(r);
    if (!map.has(k)) { map.set(k, { __x: k, __r: r }); order.push(k); }
    const s = colorKey ? label(r[colorKey]) : yKey;
    series.add(s);
    if (colorKey && !raw.has(s)) raw.set(s, r[colorKey]);
    map.get(k)![s] = r[yKey];
  }
  return { data: order.map(k => map.get(k)!), series: [...series].slice(0, MAX_SERIES), raw };
}

/** Does a row match every picked field it has? (fields it lacks do not count against it) */
function matches(row: Row | null | undefined, picked: Row | null | undefined) {
  if (!row || !picked) return true;
  return Object.entries(picked).every(([k, v]) => !(k in row) || label(row[k]) === label(v));
}

interface Props {
  sheet: SheetResult;
  palette?: string | null;
  height?: number | string;
  compact?: boolean;
  onPick?: (row: Row) => void;
  picked?: Row | null;
}

export function ChartView({ sheet, palette, height = '100%', compact = false, onPick, picked }: Props) {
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
      const { data, series, raw } = pivot(rows, cats, meas[0], colorDim);
      return { horizontal, data, series, stacked: mark !== 'line', colorDim, raw };
    }
    const data: Row[] = rows.map(r => ({ __x: cats.map(k => label(r[k])).join(' · ') || '(all)', __r: r, ...Object.fromEntries(meas.map(m => [m, r[m]])) }));
    return { horizontal, data, series: meas, stacked: false, colorDim: null, raw: new Map<string, unknown>() };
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

  if (mark === 'table') return <ResultTable sheet={sheet} height={height} onPick={onPick} />;

  if (mark === 'map') return <PointMap sheet={sheet} colors={colors} height={height} onPick={onPick} />;

  if (mark === 'pie') {
    const name = enc.x.find(k => !measureNames.has(k)) ?? enc.y.find(k => !measureNames.has(k)) ?? enc.color ?? '';
    const value = [...enc.y, ...enc.x].find(k => measureNames.has(k)) ?? '';
    const data = rows.map(r => ({ name: label(r[name]), value: Number(r[value]) || 0, __r: r }));
    return (
      <ResponsiveContainer width="100%" height={height as number}>
        <PieChart>
          <Pie data={data} dataKey="value" nameKey="name" innerRadius="45%" outerRadius="80%" paddingAngle={1}
            onClick={onPick ? (d: { payload?: { __r?: Row } }) => { if (d.payload?.__r) onPick(d.payload.__r); } : undefined}
            style={onPick ? { cursor: 'pointer' } : undefined}
            label={compact ? false : ({ name: n, percent }: { name?: string; percent?: number }) => `${n} ${((percent ?? 0) * 100).toFixed(0)}%`}>
            {data.map((d, i) => <Cell key={i} fill={colors[i % colors.length]} stroke="none" fillOpacity={matches(d.__r, picked) ? 1 : 0.3} />)}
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
            <Scatter key={g} name={g} data={data} fill={colors[i % colors.length]} fillOpacity={0.75}
              onClick={onPick ? (d: { payload?: Row }) => { if (d.payload) onPick(d.payload); } : undefined} style={onPick ? { cursor: 'pointer' } : undefined} />
          ))}
        </ScatterChart>
      </ResponsiveContainer>
    );
  }

  if (!cartesian) return <ResultTable sheet={sheet} height={height} onPick={onPick} />;
  const { horizontal, data, series, stacked, colorDim, raw } = cartesian;
  // the row a category stands for: with a colour series, that series' colour value, else none
  const rowFor = (entry: Row | undefined, s?: string): Row | null => {
    const r = entry?.__r as Row | undefined;
    if (!r) return null;
    if (!colorDim) return r;
    const rest = Object.fromEntries(Object.entries(r).filter(([k]) => k !== colorDim));
    return s != null && raw.has(s) ? { ...rest, [colorDim]: raw.get(s) } : rest;
  };
  // lines and areas: a click anywhere picks the category under the pointer
  const chartClick = onPick ? (st: { activeLabel?: unknown } | null) => {
    const r = rowFor(data.find(d => d.__x === st?.activeLabel));
    if (r) onPick(r);
  } : undefined;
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
        <LineChart {...common} onClick={chartClick} style={onPick ? { cursor: 'pointer' } : undefined}>
          <CartesianGrid stroke={GRID} />{catAxis}{valAxis}{tip}{legend}
          {series.map((s, i) => <Line key={s} type="monotone" dataKey={s} stroke={colors[i % colors.length]} strokeWidth={2} dot={data.length < 60} connectNulls />)}
        </LineChart>
      ) : shape === 'area' ? (
        <AreaChart {...common} onClick={chartClick} style={onPick ? { cursor: 'pointer' } : undefined}>
          <CartesianGrid stroke={GRID} />{catAxis}{valAxis}{tip}{legend}
          {series.map((s, i) => <Area key={s} type="monotone" dataKey={s} stackId={stacked ? 'a' : undefined} stroke={colors[i % colors.length]} fill={colors[i % colors.length]} fillOpacity={0.3} />)}
        </AreaChart>
      ) : (
        <BarChart {...common} layout={horizontal ? 'vertical' : 'horizontal'} barCategoryGap={mark === 'histogram' ? 1 : '15%'}>
          <CartesianGrid stroke={GRID} />{catAxis}{valAxis}{tip}{legend}
          {series.map((s, i) => (
            <Bar key={s} dataKey={s} stackId={stacked ? 'a' : undefined} fill={colors[i % colors.length]} radius={stacked ? 0 : 3}
              onClick={onPick ? (d: { payload?: Row }) => { const r = rowFor(d.payload, colorDim ? s : undefined); if (r) onPick(r); } : undefined}
              style={onPick ? { cursor: 'pointer' } : undefined}>
              {picked && data.map((d, k) => <Cell key={k} fillOpacity={matches(rowFor(d, colorDim ? s : undefined), picked) ? 1 : 0.3} />)}
            </Bar>
          ))}
        </BarChart>
      )}
    </ResponsiveContainer>
  );
}

const tooltipStyle: React.CSSProperties = { background: 'var(--surface)', border: '1px solid var(--line-strong)', borderRadius: 'var(--radius-control)', fontSize: 12, color: 'var(--text)', boxShadow: 'var(--shadow-float)' };

function Empty({ text }: { text: string }) {
  return <div style={{ height: '100%', minHeight: 80, display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--text-3)', fontSize: 12 }}>{text}</div>;
}

export function ResultTable({ sheet, height = '100%', onPick }: { sheet: SheetResult; height?: number | string; onPick?: (row: Row) => void }) {
  const { columns, rows } = sheet.result;
  return (
    <div style={{ height, overflow: 'auto' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
        <thead>
          <tr>{columns.map(c => <th key={c.name} style={{ position: 'sticky', top: 0, background: 'var(--surface)', textAlign: c.role === 'measure' ? 'right' : 'left', padding: '6px 8px', color: 'var(--text-2)', borderBottom: '1px solid var(--line)', whiteSpace: 'nowrap' }}>{c.name}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} onClick={onPick ? () => onPick(r) : undefined} className={onPick ? 'row-hover' : undefined} style={onPick ? { cursor: 'pointer' } : undefined}>{columns.map(c => <td key={c.name} style={{ padding: '5px 8px', borderBottom: '1px solid var(--line)', textAlign: c.role === 'measure' ? 'right' : 'left', color: 'var(--text)', whiteSpace: 'nowrap' }}>{label(r[c.name])}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PointMap({ sheet, colors, height, onPick }: { sheet: SheetResult; colors: string[]; height: number | string; onPick?: (row: Row) => void }) {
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
            <CircleMarker key={i} center={[p[lat] as number, p[lon] as number]} radius={radius(p)} eventHandlers={onPick ? { click: () => onPick(p) } : undefined}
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
