import { useEffect, useRef, useState, useCallback } from 'react';
import { BarChart2, Terminal, LayoutDashboard, Pin, X, AlertTriangle, Loader2 } from 'lucide-react';

interface SupersetPanelProps {
  open: boolean;
  datasetId?: number;
  dashboardUuid?: string;
  datasetLabel?: string;
  onClose: () => void;
  onPromoteToCanvas?: (meta: {
    embedUrl: string;
    datasetId?: number;
    dashboardUuid?: string;
    label: string;
  }) => void;
}

/**
 * SupersetPanel — embeds Apache Superset inside ARE via the embedded SDK.
 *
 * Architecture note: guest tokens are minted server-side (never in browser)
 * and fetched via GET /api/superset/guest_token. The panel uses the
 * @superset-ui/embedded-sdk embedDashboard() API under the hood; for
 * the SQL Lab and Chart Builder views it falls back to an iframe with
 * the token passed as a URL param.
 *
 * Pillar A — Superset BI Bridge
 */
export function SupersetPanel({
  open,
  datasetId,
  dashboardUuid,
  datasetLabel = 'Dataset',
  onClose,
  onPromoteToCanvas,
}: SupersetPanelProps) {
  const mountRef = useRef<HTMLDivElement>(null);
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const [errorMsg, setErrorMsg] = useState('');
  const [activeView, setActiveView] = useState<'explore' | 'sqllab' | 'dashboard'>('explore');
  const supersetUrl = 'http://localhost:8088';

  const fetchGuestToken = useCallback(async (): Promise<string> => {
    const params = new URLSearchParams();
    if (datasetId !== undefined) params.set('dataset_id', String(datasetId));
    if (dashboardUuid) params.set('dashboard_uuid', dashboardUuid);

    const resp = await fetch(`/api/superset/guest_token?${params}`);
    if (!resp.ok) throw new Error(`Guest token fetch failed (${resp.status})`);
    const data = await resp.json();
    return data.token as string;
  }, [datasetId, dashboardUuid]);

  useEffect(() => {
    if (!open || !mountRef.current) return;
    setStatus('loading');

    let cancelled = false;
    let embeddedInstance: any = null;

    (async () => {
      try {
        const token = await fetchGuestToken();
        if (cancelled) return;

        if (dashboardUuid && activeView === 'dashboard') {
          // Use the embedded SDK for full dashboards
          try {
            // Dynamic import — @superset-ui/embedded-sdk
            const sdk: any = await import('@superset-ui/embedded-sdk');
            const embedDashboard = sdk.embedDashboard || sdk.default?.embedDashboard;
            if (typeof embedDashboard === 'function') {
              embeddedInstance = embedDashboard({
                id: dashboardUuid,
                supersetDomain: supersetUrl,
                mountPoint: mountRef.current!,
                fetchGuestToken: () => Promise.resolve(token),
                dashboardUiConfig: {
                  hideTitle: false,
                  hideChartControls: false,
                  hideTab: false,
                },
              });
            } else {
              _mountIframe(mountRef.current!, buildIframeUrl(activeView, token));
            }
          } catch {
            // SDK not installed or failed — fallback to iframe
            _mountIframe(mountRef.current!, buildIframeUrl(activeView, token));
          }
        } else {
          _mountIframe(mountRef.current!, buildIframeUrl(activeView, token));
        }

        if (!cancelled) setStatus('ready');
      } catch (err: any) {
        if (!cancelled) {
          setStatus('error');
          setErrorMsg(err?.message ?? 'Unknown error connecting to Superset');
        }
      }
    })();

    return () => {
      cancelled = true;
      if (embeddedInstance?.unmount) {
        try { embeddedInstance.unmount(); } catch {}
      }
      if (mountRef.current) mountRef.current.innerHTML = '';
    };
  }, [open, activeView, datasetId, dashboardUuid, fetchGuestToken]);

  function buildIframeUrl(view: typeof activeView, token: string): string {
    if (view === 'sqllab') {
      return `${supersetUrl}/superset/sqllab/?token=${token}${datasetId ? `&db=${datasetId}` : ''}`;
    }
    if (view === 'dashboard' && dashboardUuid) {
      return `${supersetUrl}/superset/dashboard/${dashboardUuid}/?token=${token}&standalone=1`;
    }
    // explore / chart builder
    return `${supersetUrl}/explore/?datasource_type=table&datasource_id=${datasetId ?? ''}&token=${token}`;
  }

  if (!open) return null;

  return (
    <div style={{
      position: 'fixed',
      inset: 0,
      zIndex: 9000,
      display: 'flex',
      flexDirection: 'column',
      background: 'rgba(10, 10, 15, 0.96)',
      backdropFilter: 'blur(12px)',
    }}>
      {/* Header */}
      <div style={{
        display: 'flex',
        alignItems: 'center',
        gap: 12,
        padding: '10px 16px',
        borderBottom: '1px solid rgba(255,255,255,0.08)',
        background: 'rgba(18,18,26,0.9)',
        flexShrink: 0,
      }}>
        {/* Logo */}
        <div style={{
          width: 28, height: 28, borderRadius: 0,
          background: '#ea580c',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          fontSize: 14, fontWeight: 800, color: 'white',
        }}>S</div>

        <div style={{ flex: 1 }}>
          <div style={{ fontSize: 13, fontWeight: 700, color: 'white' }}>
            Superset BI — {datasetLabel}
          </div>
          <div style={{ fontSize: 10, color: 'rgba(255,255,255,0.4)' }}>
            Pillar A · Embedded Analytics
          </div>
        </div>

        {/* View switcher */}
        <div style={{ display: 'flex', gap: 4 }}>
          {(['explore', 'sqllab', 'dashboard'] as const).map(v => (
            <button
              key={v}
              id={`superset-view-${v}`}
              onClick={() => setActiveView(v)}
              style={{
                padding: '5px 12px', borderRadius: 0, fontSize: 11, fontWeight: 600,
                cursor: 'pointer', transition: 'all 120ms ease',
                display: 'inline-flex', alignItems: 'center', gap: 6,
                background: activeView === v ? 'rgba(234,88,12,0.18)' : 'transparent',
                border: activeView === v ? '1px solid rgba(234,88,12,0.6)' : '1px solid rgba(255,255,255,0.08)',
                color: activeView === v ? '#fb923c' : 'rgba(255,255,255,0.5)',
              }}
            >
              {v === 'explore' && <BarChart2 size={12} strokeWidth={2} />}
              {v === 'sqllab' && <Terminal size={12} strokeWidth={2} />}
              {v === 'dashboard' && <LayoutDashboard size={12} strokeWidth={2} />}
              <span>{v === 'explore' ? 'Explore' : v === 'sqllab' ? 'SQL Lab' : 'Dashboard'}</span>
            </button>
          ))}
        </div>

        {/* Promote to canvas */}
        {onPromoteToCanvas && (
          <button
            id="superset-promote-canvas"
            onClick={() => onPromoteToCanvas({
              embedUrl: buildIframeUrl(activeView, ''),
              datasetId,
              dashboardUuid,
              label: `${datasetLabel} — ${activeView}`,
            })}
            style={{
              padding: '6px 12px', borderRadius: 0, fontSize: 11, fontWeight: 600,
              background: 'rgba(59,130,246,0.15)', border: '1px solid rgba(59,130,246,0.45)',
              color: '#60a5fa', cursor: 'pointer',
              display: 'inline-flex', alignItems: 'center', gap: 6,
            }}
          >
            <Pin size={12} strokeWidth={2} />
            <span>Place on Canvas</span>
          </button>
        )}

        <button
          id="superset-panel-close"
          onClick={onClose}
          style={{
            width: 28, height: 28, borderRadius: 0, display: 'flex',
            alignItems: 'center', justifyContent: 'center',
            background: 'rgba(255,255,255,0.06)', border: '1px solid rgba(255,255,255,0.1)',
            color: 'rgba(255,255,255,0.6)', cursor: 'pointer',
          }}
        >
          <X size={13} strokeWidth={2} />
        </button>
      </div>

      {/* Status overlay */}
      {status === 'loading' && (
        <div style={{
          position: 'absolute', inset: 0, zIndex: 1,
          display: 'flex', flexDirection: 'column',
          alignItems: 'center', justifyContent: 'center',
          pointerEvents: 'none',
        }}>
          <Loader2 size={24} color="#ea580c" strokeWidth={2.5} style={{ animation: 'spin 1s linear infinite', marginBottom: 12 }} />
          <div style={{ fontSize: 13, color: 'rgba(255,255,255,0.5)' }}>
            Connecting to Superset…
          </div>
        </div>
      )}

      {status === 'error' && (
        <div style={{
          flex: 1, display: 'flex', flexDirection: 'column',
          alignItems: 'center', justifyContent: 'center', gap: 12,
        }}>
          <AlertTriangle size={32} color="#f87171" strokeWidth={1.8} />
          <div style={{ fontSize: 14, fontWeight: 600, color: '#f87171' }}>
            Cannot reach Superset
          </div>
          <div style={{
            fontSize: 12, color: 'rgba(255,255,255,0.5)',
            textAlign: 'center', maxWidth: 400,
          }}>
            {errorMsg}
          </div>
          <div style={{
            fontSize: 11, color: 'rgba(255,255,255,0.35)',
            background: 'rgba(255,255,255,0.04)',
            padding: '8px 14px', borderRadius: 0,
            border: '1px solid rgba(255,255,255,0.08)',
          }}>
            Start Superset: <code style={{ color: '#60a5fa' }}>docker compose -f services/superset/docker-compose.yml up -d</code>
          </div>
        </div>
      )}

      {/* Superset mount point */}
      <div ref={mountRef} style={{ flex: 1, overflow: 'hidden' }} />

      <style>{`@keyframes spin { to { transform: rotate(360deg); } }`}</style>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Internal helpers
// ---------------------------------------------------------------------------

function _mountIframe(container: HTMLElement, url: string) {
  container.innerHTML = '';
  const iframe = document.createElement('iframe');
  iframe.src = url;
  iframe.style.cssText = 'width:100%;height:100%;border:none;display:block;';
  iframe.allow = 'clipboard-read; clipboard-write';
  container.appendChild(iframe);
}
