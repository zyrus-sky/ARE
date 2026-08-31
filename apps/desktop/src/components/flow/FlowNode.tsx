import { memo } from 'react';
import { Handle, Position, type NodeProps } from '@xyflow/react';
import { CheckCircle2, CircleDashed, Loader2, Play, XCircle } from 'lucide-react';
import { CATEGORY_COLORS, TRUST_STYLE, type NodeSpec, type NodeState, type PortType } from './flowApi';

export interface FlowNodeData extends Record<string, unknown> {
  nodeType: string;
  label: string;
  params: Record<string, unknown>;
  spec?: NodeSpec;
  state?: NodeState;
  stale?: boolean;
  onRunTo?: (id: string) => void;
  adapter?: boolean;   // a converter inserted between mismatched ports
}

const PORT_COLORS: Record<PortType, string> = {
  table: '#38bdf8', model: '#f472b6', text: '#34d399', json: '#a3e635', chart: '#60a5fa', report: '#fbbf24', files: '#fb923c', any: '#cbd5e1',
};

function summary(state?: NodeState): string {
  if (!state) return '';
  if (state.status === 'error') return state.error ?? 'error';
  if (state.status === 'skipped') return 'skipped (upstream failed)';
  const outs = Object.entries(state.outputs ?? {});
  if (!outs.length) return '';
  return outs.map(([port, o]) => {
    const name = outs.length > 1 ? `${port}: ` : '';
    if (o.kind === 'table') return `${name}${(o.rows ?? 0).toLocaleString()} × ${o.columns.length}`;
    if (o.kind === 'model') return `${name}model`;
    if (o.kind === 'chart') return `${name}chart`;
    if (o.kind === 'report') return `${name}report`;
    if (o.kind === 'files') { const v = o.value as { count?: number; data_type?: string } | null; return `${name}${v?.count ?? 0} ${v?.data_type ?? 'file'}${v?.count === 1 ? '' : 's'}`; }
    return `${name}${o.kind}`;
  }).join(' · ');
}

function StatusIcon({ state, stale }: { state?: NodeState; stale?: boolean }) {
  const s = state?.status;
  if (s === 'running') return <Loader2 size={12} className="spin" color="#38bdf8" />;
  if (stale || !s || s === 'pending') return <CircleDashed size={12} color="rgba(255,255,255,0.35)" />;
  if (s === 'done' || s === 'cached') return <CheckCircle2 size={12} color={s === 'cached' ? '#86efac' : '#34d399'} />;
  if (s === 'error') return <XCircle size={12} color="#f87171" />;
  return <CircleDashed size={12} color="#fbbf24" />;
}

export const FlowNode = memo(function FlowNode({ id, data, selected }: NodeProps) {
  const d = data as FlowNodeData;
  const spec = d.spec;
  const color = CATEGORY_COLORS[spec?.category ?? ''] ?? '#94a3b8';
  const err = d.state?.status === 'error';
  const rows = Math.max(spec?.inputs.length ?? 0, spec?.outputs.length ?? 0, 1);
  return (
    <div style={{ minWidth: d.adapter ? 150 : 190, maxWidth: 260, background: d.adapter ? '#111827' : '#0d1220', ...(d.adapter ? { borderStyle: 'dashed' } : {}), color: '#fff', borderRadius: 10, fontSize: 12,
      border: `1.5px solid ${selected ? color : err ? '#f8717180' : 'rgba(255,255,255,0.1)'}`, boxShadow: selected ? `0 0 0 3px ${color}33` : '0 4px 14px rgba(0,0,0,0.4)' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '7px 9px', borderBottom: '1px solid rgba(255,255,255,0.06)', background: `${color}14`, borderRadius: '9px 9px 0 0' }}>
        <span style={{ fontSize: 13 }}>{spec?.icon ?? '◆'}</span>
        <span style={{ fontWeight: 700, flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={d.label}>{d.label}</span>
        {spec?.badge && (() => { const t = TRUST_STYLE[spec.badge.trust] ?? TRUST_STYLE.unverified; return (
          <span title={`Paper block: ${t.hint}`} style={{ fontSize: 9, fontWeight: 700, color: t.color, border: `1px solid ${t.color}66`, borderRadius: 4, padding: '0 4px' }}>{t.label}</span>); })()}
        <StatusIcon state={d.state} stale={d.stale} />
        {d.onRunTo && (
          <button className="nodrag" title="Run up to this node" onClick={e => { e.stopPropagation(); d.onRunTo?.(id); }}
            style={{ display: 'inline-flex', padding: 2, border: 'none', background: 'transparent', color: 'rgba(255,255,255,0.55)', cursor: 'pointer' }}>
            <Play size={11} />
          </button>
        )}
      </div>
      <div style={{ position: 'relative', minHeight: rows * 20 + 8, padding: '4px 0' }}>
        {spec?.inputs.map((p, k) => (
          <div key={p.id} style={{ position: 'absolute', left: 0, top: 6 + k * 20, display: 'flex', alignItems: 'center', fontSize: 10, color: 'rgba(255,255,255,0.55)' }}>
            <Handle type="target" position={Position.Left} id={p.id} style={{ position: 'relative', left: -5, transform: 'none', top: 0, width: 9, height: 9, background: PORT_COLORS[p.type], border: '1.5px solid #0d1220' }} />
            <span style={{ marginLeft: 2 }} title={p.data_type ?? p.type}>{p.label}{p.optional ? '?' : ''}</span>
          </div>
        ))}
        {spec?.outputs.map((p, k) => (
          <div key={p.id} style={{ position: 'absolute', right: 0, top: 6 + k * 20, display: 'flex', alignItems: 'center', fontSize: 10, color: 'rgba(255,255,255,0.55)' }}>
            <span style={{ marginRight: 2 }} title={p.data_type ?? p.type}>{p.label}</span>
            <Handle type="source" position={Position.Right} id={p.id} style={{ position: 'relative', right: -5, transform: 'none', top: 0, width: 9, height: 9, background: PORT_COLORS[p.type], border: '1.5px solid #0d1220' }} />
          </div>
        ))}
      </div>
      {(d.state && d.state.status !== 'pending') && (
        <div title={d.state.error ?? undefined} style={{ padding: '4px 9px 6px', fontSize: 10.5, color: err ? '#fca5a5' : d.stale ? 'rgba(255,255,255,0.35)' : 'rgba(255,255,255,0.6)',
          borderTop: '1px solid rgba(255,255,255,0.05)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {d.stale ? 'changed — run again' : summary(d.state)}{d.state.duration_ms != null && !d.stale && !err ? ` · ${d.state.status === 'cached' ? 'cached' : `${Math.round(d.state.duration_ms)} ms`}` : ''}
        </div>
      )}
    </div>
  );
});
