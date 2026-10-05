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

  if (mark === 'box') return <BoxPlot sheet={sheet} color={colors[0]} height={height} onPick={onPick} picked={picked} />;

  if (mark === 'heatmap') return <Heatmap sheet={sheet} height={height} onPick={onPick} picked={picked} />;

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

/** Box plot from the five numbers per category the server computed (min, P25, median, P75, max, in that order):
 *  a range bar from min to max, drawn as whiskers, a box over the quartiles and a line at the median. */
function BoxPlot({ sheet, color, height, onPick, picked }: { sheet: SheetResult; color: string; height: number | string; onPick?: (row: Row) => void; picked?: Row | null }) {
  const { encoding: enc, result } = sheet;
  const [lo, q1, med, q3, hi] = enc.y;
  const cat = enc.x[0];
  const data = result.rows
    .filter(r => [lo, q1, med, q3, hi].every(k => typeof r[k] === 'number'))
    .map(r => ({ __x: cat ? label(r[cat]) : med.replace(/^MEDIAN\((.*)\)$/, '$1'), __r: r, range: [r[lo] as number, r[hi] as number] }));
  if (!data.length) return <Empty text="No numbers to summarise" />;
  type ShapeProps = { x?: number; y?: number; width?: number; height?: number; payload?: (typeof data)[number] };
  const shape = ({ x = 0, y = 0, width = 0, height: h = 0, payload }: ShapeProps) => {
    if (!payload) return <g />;
    const r = payload.__r, top = r[hi] as number, span = top - (r[lo] as number) || 1;
    const py = (v: unknown) => y + ((top - Number(v)) / span) * h;
    const cx = x + width / 2, bw = Math.max(6, Math.min(width * 0.6, 56));
    const o = matches(r, picked) ? 1 : 0.3;
    return (
      <g opacity={o} style={onPick ? { cursor: 'pointer' } : undefined} onClick={onPick ? () => onPick(r) : undefined}>
        <line x1={cx} x2={cx} y1={py(r[hi])} y2={py(r[q3])} stroke="var(--text-2)" />
        <line x1={cx} x2={cx} y1={py(r[q1])} y2={py(r[lo])} stroke="var(--text-2)" />
        <line x1={cx - bw / 4} x2={cx + bw / 4} y1={py(r[hi])} y2={py(r[hi])} stroke="var(--text-2)" />
        <line x1={cx - bw / 4} x2={cx + bw / 4} y1={py(r[lo])} y2={py(r[lo])} stroke="var(--text-2)" />
        <rect x={cx - bw / 2} y={py(r[q3])} width={bw} height={Math.max(1, py(r[q1]) - py(r[q3]))} fill={color} fillOpacity={0.28} stroke={color} />
        <line x1={cx - bw / 2} x2={cx + bw / 2} y1={py(r[med])} y2={py(r[med])} stroke={color} strokeWidth={2.5} />
      </g>
    );
  };
  const tip = ({ active, payload }: { active?: boolean; payload?: ReadonlyArray<{ payload?: unknown }> }) => {
    const d = active ? payload?.[0]?.payload as (typeof data)[number] | undefined : undefined;
    if (!d) return null;
    const n = d.__r['Number of records'];
    return (
      <div style={tooltipStyle}>
        <div style={{ fontWeight: 600, marginBottom: 2 }}>{d.__x}</div>
        {[['max', hi], ['upper quartile', q3], ['median', med], ['lower quartile', q1], ['min', lo]].map(([t, k]) => (
          <div key={k} className="num" style={{ display: 'flex', gap: 12, justifyContent: 'space-between' }}><span>{t}</span><span>{formatNumber(d.__r[k])}</span></div>
        ))}
        {typeof n === 'number' && <div style={{ color: 'var(--text-3)' }}>{formatNumber(n)} values</div>}
      </div>
    );
  };
  return (
    <ResponsiveContainer width="100%" height={height as number}>
      <BarChart data={data} margin={{ top: 10, right: 16, bottom: 4, left: 4 }}>
        <CartesianGrid stroke={GRID} vertical={false} />
        <XAxis dataKey="__x" tick={AXIS} interval="preserveStartEnd" minTickGap={8} />
        <YAxis tick={AXIS} tickFormatter={formatNumber} width={56} domain={['auto', 'auto']} />
        <Tooltip content={tip} cursor={{ fill: 'var(--surface-2)' }} />
        <Bar dataKey="range" shape={shape} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Heatmap: one category across, one down, cells shaded by the value (the accent mixed into the surface). */
function Heatmap({ sheet, height, onPick, picked }: { sheet: SheetResult; height: number | string; onPick?: (row: Row) => void; picked?: Row | null }) {
  const { encoding: enc, result } = sheet;
  const xk = enc.x[0], yk = enc.y[0], vk = enc.color ?? '';
  const sortCats = (vals: unknown[]) => [...new Map(vals.map(v => [label(v), v])).entries()]
    .sort((a, b) => (typeof a[1] === 'number' && typeof b[1] === 'number' ? a[1] - b[1] : a[0].localeCompare(b[0], undefined, { numeric: true })))
    .map(([k]) => k);
  const xs = sortCats(result.rows.map(r => r[xk])), ys = sortCats(result.rows.map(r => r[yk]));
  const cells = new Map(result.rows.map(r => [`${label(r[xk])} ${label(r[yk])}`, r]));
  const vals = result.rows.map(r => r[vk]).filter((v): v is number => typeof v === 'number');
  const [vmin, vmax] = vals.length ? [Math.min(...vals), Math.max(...vals)] : [0, 0];
  const share = (v: number) => (vmax > vmin ? (v - vmin) / (vmax - vmin) : 1);
  const showValues = xs.length <= 14 && ys.length <= 24;
  return (
    <div style={{ height, minHeight: 120, display: 'flex', flexDirection: 'column', gap: 4, fontSize: 11.5 }}>
      <div style={{ flex: 1, minHeight: 0, display: 'grid', gridTemplateColumns: `minmax(48px, max-content) repeat(${xs.length}, minmax(0, 1fr))`,
        gridTemplateRows: `repeat(${ys.length}, minmax(0, 1fr)) auto`, gap: 1 }}>
        {ys.map(y => [
          <div key={`y:${y}`} style={{ color: 'var(--text-2)', alignSelf: 'center', paddingRight: 6, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', maxWidth: 160 }} title={y}>{y}</div>,
          ...xs.map(x => {
            const r = cells.get(`${x} ${y}`);
            const v = r?.[vk];
            const t = typeof v === 'number' ? share(v) : null;
            return (
              <div key={`${x}:${y}`} title={`${xk}: ${x}
${yk}: ${y}
${vk}: ${v == null ? '–' : formatNumber(v)}`}
                onClick={onPick && r ? () => onPick(r) : undefined}
                style={{ background: t == null ? 'var(--surface-2)' : `color-mix(in srgb, var(--accent) ${Math.round(10 + 85 * t)}%, var(--surface))`,
                  color: t != null && t > 0.55 ? 'var(--on-accent, #fff)' : 'var(--text)', display: 'flex', alignItems: 'center', justifyContent: 'center',
                  cursor: onPick && r ? 'pointer' : undefined, opacity: r && !matches(r, picked) ? 0.3 : 1, minHeight: 0, overflow: 'hidden' }}>
                {showValues && typeof v === 'number' ? <span className="num">{formatNumber(v)}</span> : null}
              </div>
            );
          }),
        ])}
        <div />
        {xs.map(x => <div key={`x:${x}`} style={{ color: 'var(--text-2)', textAlign: 'center', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', paddingTop: 3 }} title={x}>{x}</div>)}
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, justifyContent: 'flex-end', color: 'var(--text-3)' }}>
        <span>{vk}</span><span className="num">{formatNumber(vmin)}</span>
        <span style={{ width: 80, height: 8, background: 'linear-gradient(90deg, color-mix(in srgb, var(--accent) 10%, var(--surface)), var(--accent))', border: '1px solid var(--line)' }} />
        <span className="num">{formatNumber(vmax)}</span>
      </div>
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
