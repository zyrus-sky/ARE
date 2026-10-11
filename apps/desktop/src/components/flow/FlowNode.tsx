import { memo } from 'react';
import { Handle, Position, type NodeProps } from '@xyflow/react';
import { CheckCircle2, CircleDashed, Download, Loader2, Play, XCircle } from 'lucide-react';
import { CategoryIcon } from './categoryIcons';
import { CATEGORY_COLORS, TRUST_STYLE, outputFileUrl, type NodeSpec, type NodeState, type PortType } from './flowApi';

export interface FlowNodeData extends Record<string, unknown> {
  nodeType: string;
  label: string;
  params: Record<string, unknown>;
  spec?: NodeSpec;
  state?: NodeState;
  stale?: boolean;
  onRunTo?: (id: string) => void;
  adapter?: boolean;   // a converter inserted between mismatched ports
  flash?: 'added' | 'changed';   // just placed or changed by the assistant (outlined for a moment)
}

const PORT_COLORS: Record<PortType, string> = {
  table: 'var(--viz-1)', model: 'var(--viz-5)', text: 'var(--viz-3)', json: 'var(--viz-6)', chart: 'var(--viz-2)', report: 'var(--viz-7)', files: 'var(--viz-4)', any: 'var(--text-3)',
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
  if (s === 'running') return <Loader2 size={12} className="spin" color="var(--accent)" />;
  if (stale || !s || s === 'pending') return <CircleDashed size={12} color="var(--text-3)" />;
  if (s === 'done' || s === 'cached') return <CheckCircle2 size={12} color={s === 'cached' ? 'var(--success)' : 'var(--success)'} />;
  if (s === 'error') return <XCircle size={12} color="var(--danger)" />;
  return <CircleDashed size={12} color="var(--warning)" />;
}

export const FlowNode = memo(function FlowNode({ id, data, selected }: NodeProps) {
  const d = data as FlowNodeData;
  const spec = d.spec;
  const color = CATEGORY_COLORS[spec?.category ?? ''] ?? 'var(--text-3)';
  const err = d.state?.status === 'error';
  const rows = Math.max(spec?.inputs.length ?? 0, spec?.outputs.length ?? 0, 1);
  // a node that made one file (Export file, a report or model file): download it from the card, which also works remotely
  const st = d.state;
  const one = !d.stale && st?.key && (st.status === 'done' || st.status === 'cached')
    ? Object.entries(st.outputs ?? {}).find(([, o]) => o.kind === 'files' && (o.value as { count?: number } | null)?.count === 1) : undefined;
  const oneFile = one ? (one[1].value as { files?: string[] }).files?.[0] : undefined;
  return (
    <div style={{ minWidth: d.adapter ? 150 : 196, maxWidth: 264, background: 'var(--surface)', color: 'var(--text)', borderRadius: 'var(--radius-panel)', fontSize: 12.5,
      border: `1px ${d.adapter ? 'dashed' : 'solid'} ${selected ? 'var(--accent)' : err ? 'var(--danger)' : 'var(--line-control)'}`,
      boxShadow: selected ? '0 0 0 1px var(--accent)' : 'none',
      outline: d.flash ? `2px solid ${d.flash === 'added' ? 'var(--success)' : 'var(--accent)'}` : '2px solid transparent', outlineOffset: 3,
      transition: 'outline-color 600ms var(--ease)' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '6px 8px', borderBottom: '1px solid var(--line)' }}>
        <span title={spec?.category} style={{ width: 8, height: 8, borderRadius: 2, background: color, flexShrink: 0 }} />
        <CategoryIcon category={spec?.category} size={13} />
        <span style={{ fontWeight: 600, flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={d.label}>{d.label}</span>
        {spec?.badge && (() => { const t = TRUST_STYLE[spec.badge.trust] ?? TRUST_STYLE.unverified; return (
          <span title={t.hint} style={{ fontSize: 11, fontWeight: 500, color: t.color, border: `1px solid color-mix(in srgb, ${t.color} 40%, transparent)`, borderRadius: 'var(--radius-tag)', padding: '0 4px', whiteSpace: 'nowrap' }}>{t.label}</span>); })()}
        <StatusIcon state={d.state} stale={d.stale} />
        {d.onRunTo && (
          <button className="nodrag" title="Run up to this node" onClick={e => { e.stopPropagation(); d.onRunTo?.(id); }}
            style={{ display: 'inline-flex', padding: 2, border: 'none', background: 'transparent', color: 'var(--text-3)', cursor: 'pointer' }}>
            <Play size={11} />
          </button>
        )}
      </div>
      <div style={{ position: 'relative', minHeight: rows * 20 + 8, padding: '4px 0' }}>
        {spec?.inputs.map((p, k) => (
          <div key={p.id} style={{ position: 'absolute', left: 0, top: 6 + k * 20, display: 'flex', alignItems: 'center', fontSize: 11.5, color: 'var(--text-2)' }}>
            <Handle type="target" position={Position.Left} id={p.id} style={{ position: 'relative', left: -5, transform: 'none', top: 0, background: PORT_COLORS[p.type] }} />
            <span style={{ marginLeft: 2 }} title={p.data_type ?? p.type}>{p.label}{p.optional ? '?' : ''}</span>
          </div>
        ))}
        {spec?.outputs.map((p, k) => (
          <div key={p.id} style={{ position: 'absolute', right: 0, top: 6 + k * 20, display: 'flex', alignItems: 'center', fontSize: 11.5, color: 'var(--text-2)' }}>
            <span style={{ marginRight: 2 }} title={p.data_type ?? p.type}>{p.label}</span>
            <Handle type="source" position={Position.Right} id={p.id} style={{ position: 'relative', right: -5, transform: 'none', top: 0, background: PORT_COLORS[p.type] }} />
          </div>
        ))}
      </div>
      {(d.state && d.state.status !== 'pending') && (
        <div className="num" title={d.state.error ?? undefined} style={{ padding: '4px 8px 5px', fontSize: 11.5, color: err ? 'var(--danger)' : d.stale ? 'var(--text-3)' : 'var(--text-2)', background: 'var(--surface-2)', borderRadius: '0 0 var(--radius-panel) var(--radius-panel)',
          borderTop: '1px solid var(--line)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', display: 'flex', gap: 6 }}>
          <span style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis' }}>
            {d.stale ? 'changed — run again' : summary(d.state)}{d.state.duration_ms != null && !d.stale && !err ? ` · ${d.state.status === 'cached' ? 'cached' : `${Math.round(d.state.duration_ms)} ms`}` : ''}
          </span>
          {one && oneFile && st?.key && (
            <a className="nodrag" href={outputFileUrl(st.key, one[0], oneFile)} download={oneFile} onClick={e => e.stopPropagation()} title={`Download ${oneFile}`}
              style={{ display: 'inline-flex', alignItems: 'center', gap: 3, color: 'var(--accent)', textDecoration: 'none', flexShrink: 0 }}>
              <Download size={11} /> Download
            </a>
          )}
        </div>
      )}
    </div>
  );
});
