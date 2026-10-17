import { useCallback, useEffect, useState } from 'react';
import { AppNavRail, type AppPage } from './components/nav/AppNavRail';
import { HomePage } from './components/home/HomePage';
import { askApi, type RecentItem } from './components/home/homeApi';
import { GlobeVisualization } from './components/bi-studio/GlobeVisualization';
import { BIAuthoringCanvas } from './components/bi-studio/BIAuthoringCanvas';
import { DataGridPanel } from './components/grid/DataGridPanel';
import { AnalysisDashboard } from './components/dashboard/AnalysisDashboard';
import { DataSourceManager } from './components/data-sources/DataSourceManager';
import { FlowEditor, type IncomingPipeline } from './components/flow/FlowEditor';
import { PluginManager } from './components/plugins/PluginManager';
import { LibraryPage } from './components/library/LibraryPage';
import { MapPage } from './components/map/MapPage';
import { InvestigatePage } from './components/objects/InvestigatePage';
import { UserProfilePanel } from './components/user/UserProfilePanel';
import { PacksPage } from './components/packs/PacksPage';
import { TemplatesDialog } from './components/packs/TemplatesDialog';
import { ActivityDrawer } from './components/home/ActivityDrawer';
import { CommandPalette } from './components/shell/CommandPalette';
import { StatusBar } from './components/shell/StatusBar';
import './index.css';

/**
 * ARE — Agentic Research Engine. One navigation rail; every page reads and writes through the backend:
 * Home (Ask, suggestions, recent work), Data (catalog), Grid, Authoring (sheets), Dashboards, Globe,
 * Canvas (pipelines), Library (papers → blocks), Map (items by similarity), Packs, Plugins.
 */
function App() {
  const [activePage, setActivePage] = useState<AppPage>('bi_home');
  const [gridDatasetRef, setGridDatasetRef] = useState('');
  const [gridLabel, setGridLabel] = useState('');
  const [globeDatasetId, setGlobeDatasetId] = useState<string | undefined>(undefined);
  const [authoring, setAuthoring] = useState<{ sheetId?: string; chartType?: string } | null>(null);
  const [incomingPipeline, setIncomingPipeline] = useState<IncomingPipeline | null>(null);
  const [canvasMounted, setCanvasMounted] = useState(false);
  const [askSessionId, setAskSessionId] = useState<string | null>(null);
  const [templates, setTemplates] = useState<{ id?: string } | null>(null);   // the Templates dialog, open on a template
  const [palette, setPalette] = useState(false);
  const [activity, setActivity] = useState(false);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); setPalette(v => !v); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  // Which item a page opens on when it is reached from Home (cleared when the rail is used)
  const [focus, setFocus] = useState<{ dataset?: string; dashboard?: string; paper?: string; reference?: string; tool?: { pack: string; tool: string } }>({});
  if (activePage === 'canvas' && !canvasMounted) setCanvasMounted(true);   // adjust state during render, no extra effect pass

  const navigate = useCallback((page: AppPage) => { setFocus({}); setAuthoring(null); setActivePage(page); }, []);
  const openGrid = useCallback((ref: string, label: string) => {
    setGridDatasetRef(ref); setGridLabel(label); setActivePage('grid');
  }, []);
  const openOnGlobe = useCallback((ref: string) => {
    setGlobeDatasetId(ref); setActivePage('globe');
  }, []);
  const openSheet = useCallback((sheetId: string) => {
    setAuthoring({ sheetId }); setActivePage('bi_authoring');
  }, []);
  const openInCanvas = useCallback((p: IncomingPipeline) => {
    setIncomingPipeline(p); setActivePage('canvas');
  }, []);
  const askFromPalette = useCallback((question: string) => {
    navigate('bi_home');
    askApi.ask({ question, dataset_ids: [] }).then(s => setAskSessionId(s.id)).catch(() => undefined);
  }, [navigate]);
  const openItem = useCallback((item: RecentItem) => {
    switch (item.kind) {
      case 'dataset': setFocus({ dataset: item.id }); setActivePage('data_sources'); break;
      case 'sheet': openSheet(item.id); break;
      case 'dashboard': setFocus({ dashboard: item.id }); setActivePage('dashboard'); break;
      case 'pipeline': openInCanvas({ name: item.title, pipelineId: item.id }); break;
      case 'paper': setFocus({ paper: item.id }); setActivePage('library'); break;
      case 'build': setFocus({ paper: item.ref.intake_job_id }); setActivePage('library'); break;
      case 'reference': setFocus({ reference: item.id }); setActivePage('library'); break;
      case 'tool': setFocus({ tool: { pack: item.ref.pack, tool: item.id } }); setActivePage('packs'); break;
      default: break;
    }
  }, [openInCanvas, openSheet]);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', width: '100vw', height: '100vh', overflow: 'hidden', background: 'var(--bg)' }}>
    <div style={{ display: 'flex', flex: 1, minHeight: 0, position: 'relative' }}>
      <AppNavRail activePage={activePage} onNavigate={navigate} onOpenPalette={() => setPalette(true)} />
      <div style={{ flex: 1, height: '100%', position: 'relative', overflow: 'hidden', minWidth: 0 }}>
        {activePage === 'bi_home' && (
          <HomePage sessionId={askSessionId} onSessionChange={setAskSessionId} onNavigate={navigate} onOpenItem={openItem} onOpenInCanvas={openInCanvas}
            onOpenTemplates={id => setTemplates({ id })} />
        )}
        {activePage === 'globe' && (
          <GlobeVisualization onOpenAuthoring={() => setActivePage('bi_authoring')} onBackHome={() => setActivePage('bi_home')}
            onPinToDashboard={() => setActivePage('dashboard')} onOpenInGrid={openGrid} initialDatasetId={globeDatasetId} />
        )}
        {activePage === 'bi_authoring' && (
          <BIAuthoringCanvas onBack={() => setActivePage('bi_home')} initialChartType={authoring?.chartType} initialSheetId={authoring?.sheetId}
            onSaveToCanvas={meta => openInCanvas({ name: `${meta.title} pipeline`, sheet: meta })} />
        )}
        {activePage === 'library' && <LibraryPage onNavigate={navigate} initialJobId={focus.paper} initialReference={focus.reference} onOpenInCanvas={openInCanvas} />}
        {activePage === 'map' && <MapPage onOpenItem={openItem} />}
        {activePage === 'investigate' && <InvestigatePage onOpenItem={openItem} />}
        {activePage === 'plugins' && <PluginManager />}
        {activePage === 'packs' && <PacksPage onUseTemplate={id => setTemplates({ id })} focusTool={focus.tool} />}
        {activePage === 'grid' && (
          <div style={{ width: '100%', height: '100%', position: 'relative' }}>
            <DataGridPanel open datasetRef={gridDatasetRef} datasetLabel={gridLabel} onClose={() => setActivePage('data_sources')} />
          </div>
        )}
        {activePage === 'dashboard' && (
          <div style={{ width: '100%', height: '100%', background: 'var(--bg)', overflow: 'hidden' }}>
            <AnalysisDashboard onOpenSheet={openSheet} initialDashboardId={focus.dashboard} />
          </div>
        )}
        {activePage === 'data_sources' && (
          <div style={{ width: '100%', height: '100%', background: 'var(--bg)', overflow: 'hidden' }}>
            <DataSourceManager onOpenInGrid={openGrid} onOpenOnGlobe={openOnGlobe} initialDatasetId={focus.dataset} />
          </div>
        )}
        {/* Mounted on first visit, then kept so an unsaved pipeline survives switching pages */}
        {canvasMounted && (
          // visibility (not display:none) keeps the canvas sized, so React Flow never sees a 0×0 container
          <div className={activePage === 'canvas' ? undefined : 'offstage'} style={{ position: 'absolute', inset: 0 }} aria-hidden={activePage !== 'canvas'}>
            <FlowEditor incoming={incomingPipeline} onIncomingConsumed={() => setIncomingPipeline(null)} onOpenTemplates={() => setTemplates({})}
              onOpenLibrary={jobId => { setFocus({ paper: jobId }); setActivePage('library'); }} />
          </div>
        )}
      </div>
      {activity && <ActivityDrawer onClose={() => setActivity(false)} />}
    </div>
      <StatusBar onOpenActivity={() => setActivity(v => !v)} />
      {templates && <TemplatesDialog initialId={templates.id} onClose={() => setTemplates(null)} onOpen={openInCanvas} onOpenPacks={() => navigate('packs')} />}
      {palette && <CommandPalette onClose={() => setPalette(false)} onNavigate={navigate} onOpenItem={openItem}
        onOpenTemplate={id => setTemplates({ id })} onAsk={askFromPalette} />}
      <UserProfilePanel />
    </div>
  );
}

export default App;
