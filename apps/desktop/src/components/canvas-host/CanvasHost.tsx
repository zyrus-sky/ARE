import { useEffect, useRef, useState, useCallback } from 'react';

export interface CanvasActionRef {
  embedNode: (nodeId: string) => void;
  addAnalysisNode: (sourceNode: CanvasNodeData, findings: any) => void;
  addPlanNodes: (goal: string, steps: string[]) => void;
  addDiffNode: (title: string, diffSummary: string, scriptNodeId: string) => void;
  addReportNode: (title: string, citations: string[]) => void;
  addTranscriptNode: (title: string, codes: string[]) => void;
  addPipelineNode?: (title: string, summary: string) => void;
  addDatasetNode?: (label: string, sublabel?: string) => void;
  addSatelliteNode?: (label: string, bands?: number) => void;
  addMatrixNode?: (label: string, codes: string[]) => void;
}

interface CanvasHostProps {
  onFileDrop?: (filename: string, x: number, y: number) => void;
  selectedNodeId?: string | null;
  onSelectNode?: (node: CanvasNodeData | null) => void;
  similarityEnabled?: boolean;
  onRegisterActionRef?: (actions: CanvasActionRef) => void;
  onNodeDoubleClick?: (node: CanvasNodeData) => void;
}

export interface CanvasNodeData {
  id: string;
  type: 'dataset' | 'transcript' | 'agent_flow' | 'report' | 'simulation' | 'knowledge_bank_ref' | 'memo' | 'diff_card' | 'view_dashboard' | 'view_grid' | 'data_source' | 'sub_pipeline';
  label: string;
  sublabel?: string;
  x: number;
  y: number;
  width: number;
  height: number;
  embedded: boolean;
  skipped: boolean;
  similarityScore?: number;
}

export interface ConnectionLink {
  fromId: string;
  toId: string;
  similarity: number;
  contributingTerms?: string[];
}

const NODE_THEMES: Record<string, { base: string; accent: string; badge: string }> = {
  dataset: { base: '30, 90, 200', accent: '#3b93f7', badge: 'DATASET' },
  transcript: { base: '130, 70, 230', accent: '#9b5cf5', badge: 'AUDIO / TRANSCRIPT' },
  agent_flow: { base: '220, 120, 30', accent: '#f59e0b', badge: 'AGENT PIPELINE' },
  report: { base: '25, 170, 110', accent: '#34d399', badge: 'SYNTHESIS REPORT' },
  simulation: { base: '220, 40, 120', accent: '#ec4899', badge: 'R SIMULATION' },
  knowledge_bank_ref: { base: '190, 170, 40', accent: '#eab308', badge: 'KNOWLEDGE BANK' },
  memo: { base: '140, 140, 150', accent: '#94a3b8', badge: 'RESEARCH MEMO' },
  diff_card: { base: '234, 88, 12', accent: '#f97316', badge: 'DIFF APPROVAL REQUIRED' },
  view_dashboard: { base: '56, 189, 248', accent: '#38bdf8', badge: 'ANALYSIS DASHBOARD' },
  view_grid: { base: '52, 211, 153', accent: '#34d399', badge: 'SMART DATA GRID' },
  data_source: { base: '250, 204, 21', accent: '#facc15', badge: 'DATA SOURCE' },
  sub_pipeline: { base: '192, 132, 252', accent: '#c084fc', badge: 'SUB-PIPELINE' },
};

/**
 * CanvasHost — High-Performance Zero-Overhead Hardware-Accelerated Infinite Canvas
 *
 * Implements mathematically exact camera coordinate mapping, devicePixelRatio
 * compensation, ResizeObserver container sync, and pointer capture to guarantee
 * silky-smooth 60/120fps pan, zoom, and node dragging across any display scale.
 */
export function CanvasHost({
  onFileDrop,
  selectedNodeId,
  onSelectNode,
  similarityEnabled = true,
  onRegisterActionRef,
  onNodeDoubleClick,
}: CanvasHostProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [showIngestMenu, setShowIngestMenu] = useState(false);
  const [isDragOver, setIsDragOver] = useState(false);
  const [zoomPercent, setZoomPercent] = useState(100);
  const [nodeCount, setNodeCount] = useState(5);
  const [activeCursor, setActiveCursor] = useState<'default' | 'grab' | 'grabbing' | 'pointer'>('grab');
  const [hoveredEdgeTooltip, setHoveredEdgeTooltip] = useState<{
    screenX: number;
    screenY: number;
    similarity: number;
    terms: string[];
  } | null>(null);

  // Mutable internal state (keeps 60fps render loop decoupled from React state renders)
  const stateRef = useRef({
    camera: { x: 0, y: 0, zoom: 1.0 },
    viewportWidth: 800,
    viewportHeight: 600,
    nodes: [
      { id: 'node-1', type: 'dataset', label: 'landsat_ndvi_2026.parquet', sublabel: '42,800 rows • 12 bands', x: -280, y: -140, width: 220, height: 86, embedded: true, skipped: false, similarityScore: 0.94 },
      { id: 'node-2', type: 'dataset', label: 'ground_sensor_telemetry.csv', sublabel: '18 stations • 1Hz sample', x: 20, y: -160, width: 220, height: 86, embedded: true, skipped: false, similarityScore: 0.88 },
      { id: 'node-3', type: 'simulation', label: 'canopy_microclimate.R', sublabel: 'E2B Sandbox • diff ready', x: 80, y: 40, width: 220, height: 86, embedded: true, skipped: false, similarityScore: 0.81 },
      { id: 'node-4', type: 'transcript', label: 'ranger_field_interview_04.m4a', sublabel: '32:15 • 3 speakers diarized', x: -290, y: 80, width: 220, height: 86, embedded: false, skipped: true },
      { id: 'node-5', type: 'report', label: 'Deforestation Impact Assessment', sublabel: 'Auto-synthesis draft v2', x: -80, y: 220, width: 240, height: 90, embedded: true, skipped: false, similarityScore: 0.76 },
    ] as CanvasNodeData[],
    links: [
      { fromId: 'node-1', toId: 'node-2', similarity: 0.88, contributingTerms: ['ndvi_index', 'canopy_density', 'ground_sensors', 'multispectral'] },
      { fromId: 'node-2', toId: 'node-3', similarity: 0.81, contributingTerms: ['sensor_telemetry', 'microclimate_model', 'temperature_gradients'] },
      { fromId: 'node-1', toId: 'node-5', similarity: 0.76, contributingTerms: ['deforestation_trends', 'canopy_loss_metric', 'eia_indicators'] },
    ] as ConnectionLink[],
    isPanning: false,
    isDraggingNode: false,
    selectedNodeId: null as string | null,
    hoveredNodeId: null as string | null,
    dragOffset: { x: 0, y: 0 },
    lastScreenPos: { x: 0, y: 0 },
    pointerDownPos: { x: 0, y: 0 },
    isSpacePressed: false,
    needsRedraw: true,
    animationFrameId: 0,
  });

  // Sync selectedNodeId prop with canvas internal selection
  useEffect(() => {
    if (selectedNodeId !== undefined) {
      if (stateRef.current.selectedNodeId !== selectedNodeId) {
        stateRef.current.selectedNodeId = selectedNodeId;
        stateRef.current.needsRedraw = true;
      }
    }
  }, [selectedNodeId]);

  // Register action functions for parent components
  useEffect(() => {
    onRegisterActionRef?.({
      embedNode: (nodeId: string) => {
        const node = stateRef.current.nodes.find(n => n.id === nodeId);
        if (node) {
          node.embedded = true;
          node.skipped = false;
          node.similarityScore = 0.84;
          // Connect to neighbor cluster
          stateRef.current.links.push({
            fromId: node.id,
            toId: 'node-1',
            similarity: 0.84,
            contributingTerms: ['field_observation', 'canopy_evidence', 'ground_truth'],
          });
          stateRef.current.needsRedraw = true;
          onSelectNode?.({ ...node });
        }
      },
      addAnalysisNode: (sourceNode: CanvasNodeData, findings: any) => {
        const newId = `analysis-${Date.now()}`;
        const rows = findings?.rows || 42800;
        const newNode: CanvasNodeData = {
          id: newId,
          type: 'agent_flow',
          label: `Stats: ${sourceNode.label.split('.')[0]}`,
          sublabel: `Sandbox: ${rows} rows • Outliers flagged`,
          x: sourceNode.x + sourceNode.width + 90,
          y: sourceNode.y + 10,
          width: 230,
          height: 86,
          embedded: true,
          skipped: false,
          similarityScore: 0.98,
        };
        stateRef.current.nodes.push(newNode);
        stateRef.current.links.push({
          fromId: sourceNode.id,
          toId: newId,
          similarity: 0.98,
          contributingTerms: ['descriptive_statistics', 'e2b_sandbox_run', 'iqr_outliers'],
        });
        stateRef.current.selectedNodeId = newId;
        stateRef.current.needsRedraw = true;
        setNodeCount(stateRef.current.nodes.length);
        onSelectNode?.(newNode);
      },
      addPlanNodes: (goal: string, steps: string[]) => {
        const startX = -120;
        const startY = -340;
        let prevId: string | null = null;
        steps.forEach((step, idx) => {
          const planNodeId = `plan-step-${Date.now()}-${idx}`;
          const planNode: CanvasNodeData = {
            id: planNodeId,
            type: 'agent_flow',
            label: `Step ${idx + 1}: ${step}`,
            sublabel: `Goal: ${goal.slice(0, 24)}…`,
            x: startX + idx * 240,
            y: startY,
            width: 210,
            height: 82,
            embedded: true,
            skipped: false,
            similarityScore: 0.95,
          };
          stateRef.current.nodes.push(planNode);
          if (prevId) {
            stateRef.current.links.push({
              fromId: prevId,
              toId: planNodeId,
              similarity: 0.95,
              contributingTerms: ['agent_pipeline_step', 'deterministic_plan'],
            });
          }
          prevId = planNodeId;
        });
        stateRef.current.needsRedraw = true;
        setNodeCount(stateRef.current.nodes.length);
      },
      addDiffNode: (title: string, diffSummary: string, scriptNodeId: string) => {
        const scriptNode = stateRef.current.nodes.find(n => n.id === scriptNodeId) || stateRef.current.nodes[2];
        const diffNodeId = `diff-card-${Date.now()}`;
        const diffNode: CanvasNodeData = {
          id: diffNodeId,
          type: 'diff_card',
          label: title,
          sublabel: diffSummary,
          x: scriptNode ? scriptNode.x + 240 : 320,
          y: scriptNode ? scriptNode.y : 60,
          width: 240,
          height: 90,
          embedded: true,
          skipped: false,
          similarityScore: 0.99,
        };
        stateRef.current.nodes.push(diffNode);
        if (scriptNode) {
          stateRef.current.links.push({
            fromId: scriptNode.id,
            toId: diffNodeId,
            similarity: 0.99,
            contributingTerms: ['agent_proposed_diff', 'human_in_the_loop', 'sandbox_gate'],
          });
        }
        stateRef.current.selectedNodeId = diffNodeId;
        stateRef.current.needsRedraw = true;
        setNodeCount(stateRef.current.nodes.length);
        onSelectNode?.(diffNode);
      },
      addReportNode: (title: string, citations: string[]) => {
        const reportNodeId = `report-${Date.now()}`;
        const reportNode: CanvasNodeData = {
          id: reportNodeId,
          type: 'report',
          label: title,
          sublabel: `Citations: ${citations.length} verified nodes`,
          x: 180,
          y: 240,
          width: 260,
          height: 96,
          embedded: true,
          skipped: false,
          similarityScore: 0.92,
        };
        stateRef.current.nodes.push(reportNode);
        // Connect to cited nodes
        stateRef.current.links.push({
          fromId: 'node-1',
          toId: reportNodeId,
          similarity: 0.92,
          contributingTerms: ['landsat_citation', 'vegetation_index', 'provable_source'],
        });
        stateRef.current.links.push({
          fromId: 'node-3',
          toId: reportNodeId,
          similarity: 0.89,
          contributingTerms: ['microclimate_simulation', 'sandbox_output', 'eia_evidence'],
        });
        stateRef.current.selectedNodeId = reportNodeId;
        stateRef.current.needsRedraw = true;
        setNodeCount(stateRef.current.nodes.length);
        onSelectNode?.(reportNode);
      },
      addTranscriptNode: (title: string, codes: string[]) => {
        const transcriptNodeId = `transcript-${Date.now()}`;
        const transcriptNode: CanvasNodeData = {
          id: transcriptNodeId,
          type: 'transcript',
          label: title,
          sublabel: `QDA Codes: ${codes.join(', ')}`,
          x: -320,
          y: 220,
          width: 230,
          height: 90,
          embedded: true,
          skipped: false,
          similarityScore: 0.85,
        };
        stateRef.current.nodes.push(transcriptNode);
        stateRef.current.links.push({
          fromId: 'node-4',
          toId: transcriptNodeId,
          similarity: 0.85,
          contributingTerms: ['thematic_coding', 'interview_transcript', 'grounded_theory'],
        });
        stateRef.current.selectedNodeId = transcriptNodeId;
        stateRef.current.needsRedraw = true;
        setNodeCount(stateRef.current.nodes.length);
        onSelectNode?.(transcriptNode);
      },
      addPipelineNode: (title: string, summary: string) => {
        const pipelineNodeId = `pipeline-${Date.now()}`;
        const pipelineNode: CanvasNodeData = {
          id: pipelineNodeId,
          type: 'agent_flow',
          label: `Pipeline: ${title}`,
          sublabel: summary.slice(0, 50),
          x: 100 + Math.random() * 80,
          y: 200 + Math.random() * 80,
          width: 220,
          height: 85,
          embedded: true,
          skipped: false,
          similarityScore: 0.9,
        };
        stateRef.current.nodes.push(pipelineNode);
        stateRef.current.selectedNodeId = pipelineNodeId;
        stateRef.current.needsRedraw = true;
        setNodeCount(stateRef.current.nodes.length);
        onSelectNode?.(pipelineNode);
      },
      addDatasetNode: (label: string, sublabel?: string) => {
        const datasetId = `dataset-${Date.now()}`;
        const datasetNode: CanvasNodeData = {
          id: datasetId,
          type: 'dataset',
          label: label || 'research_dataset.csv',
          sublabel: sublabel || 'Ingested tabular data • 12 columns',
          x: -120 + (Math.random() - 0.5) * 160,
          y: -80 + (Math.random() - 0.5) * 120,
          width: 220,
          height: 86,
          embedded: true,
          skipped: false,
          similarityScore: 0.91,
        };
        stateRef.current.nodes.push(datasetNode);
        stateRef.current.links.push({
          fromId: 'node-1',
          toId: datasetId,
          similarity: 0.91,
          contributingTerms: ['tabular_telemetry', 'vector_embedding', 'feature_sync'],
        });
        stateRef.current.selectedNodeId = datasetId;
        stateRef.current.needsRedraw = true;
        setNodeCount(stateRef.current.nodes.length);
        onSelectNode?.(datasetNode);
      },
      addSatelliteNode: (label: string, bands: number = 12) => {
        const ndviId = `ndvi-${Date.now()}`;
        const ndviNode: CanvasNodeData = {
          id: ndviId,
          type: 'dataset',
          label: label || 'sentinel2_ndvi_multispectral.tif',
          sublabel: `${bands} bands • 10m Ground Resolution • GeoTIFF`,
          x: -240 + (Math.random() - 0.5) * 80,
          y: -240 + (Math.random() - 0.5) * 80,
          width: 230,
          height: 88,
          embedded: true,
          skipped: false,
          similarityScore: 0.96,
        };
        stateRef.current.nodes.push(ndviNode);
        stateRef.current.links.push({
          fromId: 'node-1',
          toId: ndviId,
          similarity: 0.96,
          contributingTerms: ['multispectral', 'ndvi_canopy_index', 'sentinel_b8_b4', 'surface_reflectance'],
        });
        stateRef.current.selectedNodeId = ndviId;
        stateRef.current.needsRedraw = true;
        setNodeCount(stateRef.current.nodes.length);
        onSelectNode?.(ndviNode);
      },
      addMatrixNode: (label: string, codes: string[]) => {
        const matrixId = `qda-matrix-${Date.now()}`;
        const matrixNode: CanvasNodeData = {
          id: matrixId,
          type: 'memo',
          label: label || 'Thematic Coding Matrix',
          sublabel: `Grounded Theory: ${codes.join(', ')}`,
          x: -360 + (Math.random() - 0.5) * 60,
          y: 180 + (Math.random() - 0.5) * 60,
          width: 240,
          height: 90,
          embedded: true,
          skipped: false,
          similarityScore: 0.88,
        };
        stateRef.current.nodes.push(matrixNode);
        stateRef.current.links.push({
          fromId: 'node-4',
          toId: matrixId,
          similarity: 0.88,
          contributingTerms: ['qualitative_synthesis', 'axial_coding', 'interview_cross_tab'],
        });
        stateRef.current.selectedNodeId = matrixId;
        stateRef.current.needsRedraw = true;
        setNodeCount(stateRef.current.nodes.length);
        onSelectNode?.(matrixNode);
      },
    });
  }, [onRegisterActionRef, onSelectNode]);

  // Coordinate transforms: Pure mathematical bijections
  const screenToWorld = useCallback((screenX: number, screenY: number) => {
    const { camera, viewportWidth, viewportHeight } = stateRef.current;
    const worldX = camera.x + (screenX - viewportWidth / 2) / camera.zoom;
    const worldY = camera.y + (screenY - viewportHeight / 2) / camera.zoom;
    return { x: worldX, y: worldY };
  }, []);

  const worldToScreen = useCallback((worldX: number, worldY: number) => {
    const { camera, viewportWidth, viewportHeight } = stateRef.current;
    const screenX = (worldX - camera.x) * camera.zoom + viewportWidth / 2;
    const screenY = (worldY - camera.y) * camera.zoom + viewportHeight / 2;
    return { x: screenX, y: screenY };
  }, []);

  // Hit testing
  const hitTestNode = useCallback((worldX: number, worldY: number): CanvasNodeData | null => {
    const nodes = stateRef.current.nodes;
    for (let i = nodes.length - 1; i >= 0; i--) {
      const n = nodes[i];
      if (worldX >= n.x && worldX <= n.x + n.width && worldY >= n.y && worldY <= n.y + n.height) {
        return n;
      }
    }
    return null;
  }, []);

  // Render loop
  const render = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const state = stateRef.current;
    const { viewportWidth: w, viewportHeight: h, camera, nodes, links, selectedNodeId, hoveredNodeId } = state;
    const dpr = window.devicePixelRatio || 1;

    // Set logical coordinate transform (1 unit = 1 CSS pixel)
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    // Deep slate background
    ctx.fillStyle = '#090a0f';
    ctx.fillRect(0, 0, w, h);

    // Camera space
    ctx.save();
    ctx.translate(w / 2, h / 2);
    ctx.scale(camera.zoom, camera.zoom);
    ctx.translate(-camera.x, -camera.y);

    // 1. Grid
    drawInfiniteGrid(ctx, camera, w, h);

    // 2. Similarity cluster links
    drawSimilarityLinks(ctx, nodes, links, camera.zoom);

    // 3. Nodes
    for (const node of nodes) {
      const isSelected = node.id === selectedNodeId;
      const isHovered = node.id === hoveredNodeId;
      drawNodeCard(ctx, node, camera.zoom, isSelected, isHovered);
    }

    ctx.restore();
  }, []);

  // Sync ResizeObserver with container
  useEffect(() => {
    const container = containerRef.current;
    const canvas = canvasRef.current;
    if (!container || !canvas) return;

    const handleResize = (width: number, height: number) => {
      if (width <= 0 || height <= 0) return;
      const dpr = window.devicePixelRatio || 1;
      stateRef.current.viewportWidth = width;
      stateRef.current.viewportHeight = height;

      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      stateRef.current.needsRedraw = true;
    };

    const resizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const { width, height } = entry.contentRect;
        handleResize(width, height);
      }
    });

    resizeObserver.observe(container);

    // Immediate initial dimensions
    const rect = container.getBoundingClientRect();
    handleResize(rect.width, rect.height);

    // Animation frame loop
    const frameLoop = () => {
      if (stateRef.current.needsRedraw) {
        render();
        stateRef.current.needsRedraw = false;
      }
      stateRef.current.animationFrameId = requestAnimationFrame(frameLoop);
    };
    stateRef.current.animationFrameId = requestAnimationFrame(frameLoop);

    return () => {
      resizeObserver.disconnect();
      cancelAnimationFrame(stateRef.current.animationFrameId);
    };
  }, [render]);

  // Keyboard spacebar pan modifier
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.code === 'Space' && !e.repeat && (e.target as HTMLElement).tagName !== 'INPUT') {
        stateRef.current.isSpacePressed = true;
        setActiveCursor('grab');
      }
    };
    const handleKeyUp = (e: KeyboardEvent) => {
      if (e.code === 'Space') {
        stateRef.current.isSpacePressed = false;
        setActiveCursor('default');
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('keyup', handleKeyUp);
    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('keyup', handleKeyUp);
    };
  }, []);

  // Pointer events with Pointer Capture (never drops clicks or drags)
  const handlePointerDown = useCallback((e: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    canvas.setPointerCapture(e.pointerId);
    const rect = canvas.getBoundingClientRect();
    const screenX = e.clientX - rect.left;
    const screenY = e.clientY - rect.top;

    const state = stateRef.current;
    state.lastScreenPos = { x: screenX, y: screenY };
    state.pointerDownPos = { x: screenX, y: screenY };

    const worldPos = screenToWorld(screenX, screenY);
    const hitNode = hitTestNode(worldPos.x, worldPos.y);

    // Middle button (1) or Space+Left button always pans
    if (e.button === 1 || (e.button === 0 && state.isSpacePressed)) {
      state.isPanning = true;
      setActiveCursor('grabbing');
    } else if (e.button === 0) {
      if (hitNode) {
        state.selectedNodeId = hitNode.id;
        state.isDraggingNode = true;
        state.dragOffset = {
          x: worldPos.x - hitNode.x,
          y: worldPos.y - hitNode.y,
        };
        // Bring node to front
        const idx = state.nodes.findIndex(n => n.id === hitNode.id);
        if (idx !== -1) {
          const [dragged] = state.nodes.splice(idx, 1);
          state.nodes.push(dragged);
        }
        setActiveCursor('grabbing');
        onSelectNode?.(hitNode);
      } else {
        state.selectedNodeId = null;
        state.isPanning = true;
        setActiveCursor('grabbing');
        onSelectNode?.(null);
      }
    }

    state.needsRedraw = true;
  }, [screenToWorld, hitTestNode, onSelectNode]);

  const handlePointerMove = useCallback((e: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const rect = canvas.getBoundingClientRect();
    const screenX = e.clientX - rect.left;
    const screenY = e.clientY - rect.top;
    const state = stateRef.current;

    const dx = screenX - state.lastScreenPos.x;
    const dy = screenY - state.lastScreenPos.y;

    if (state.isPanning) {
      state.camera.x -= dx / state.camera.zoom;
      state.camera.y -= dy / state.camera.zoom;
      state.needsRedraw = true;
    } else if (state.isDraggingNode && state.selectedNodeId) {
      const worldPos = screenToWorld(screenX, screenY);
      const node = state.nodes.find(n => n.id === state.selectedNodeId);
      if (node) {
        node.x = worldPos.x - state.dragOffset.x;
        node.y = worldPos.y - state.dragOffset.y;
        state.needsRedraw = true;
      }
    } else {
      // Hover detection on nodes
      const worldPos = screenToWorld(screenX, screenY);
      const hit = hitTestNode(worldPos.x, worldPos.y);
      const newHoveredId = hit ? hit.id : null;
      if (newHoveredId !== state.hoveredNodeId) {
        state.hoveredNodeId = newHoveredId;
        state.needsRedraw = true;
        setActiveCursor(hit ? 'pointer' : state.isSpacePressed ? 'grab' : 'default');
      }

      // Hover detection on similarity edges (Task 2.5)
      let foundEdgeTooltip = null;
      for (const link of state.links) {
        const from = state.nodes.find(n => n.id === link.fromId);
        const to = state.nodes.find(n => n.id === link.toId);
        if (!from || !to) continue;

        const midWorldX = ((from.x + from.width) + to.x) / 2;
        const midWorldY = ((from.y + from.height / 2) + (to.y + to.height / 2)) / 2;
        const midScreen = worldToScreen(midWorldX, midWorldY);
        const dist = Math.hypot(screenX - midScreen.x, screenY - midScreen.y);

        if (dist < 32) {
          foundEdgeTooltip = {
            screenX: midScreen.x,
            screenY: midScreen.y,
            similarity: link.similarity,
            terms: link.contributingTerms || ['semantic_overlap', 'domain_index'],
          };
          break;
        }
      }
      setHoveredEdgeTooltip(foundEdgeTooltip);
    }

    state.lastScreenPos = { x: screenX, y: screenY };
  }, [screenToWorld, worldToScreen, hitTestNode]);

  const handlePointerUp = useCallback((e: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (canvas && canvas.hasPointerCapture(e.pointerId)) {
      canvas.releasePointerCapture(e.pointerId);
    }
    const state = stateRef.current;
    state.isPanning = false;
    state.isDraggingNode = false;
    setActiveCursor(state.isSpacePressed ? 'grab' : state.hoveredNodeId ? 'pointer' : 'default');
    state.needsRedraw = true;
  }, []);

  // Smooth wheel zoom anchored precisely to mouse cursor
  const handleWheel = useCallback((e: React.WheelEvent<HTMLCanvasElement>) => {
    e.preventDefault();
    const canvas = canvasRef.current;
    if (!canvas) return;

    const rect = canvas.getBoundingClientRect();
    const screenX = e.clientX - rect.left;
    const screenY = e.clientY - rect.top;
    const state = stateRef.current;

    // Trackpad two-finger pan vs pinch zoom
    if (e.ctrlKey) {
      // Pinch gesture
      const zoomDelta = -e.deltaY * 0.01;
      const factor = Math.exp(zoomDelta);
      applyZoomAtScreen(screenX, screenY, factor);
    } else if (Math.abs(e.deltaX) > 0 && Math.abs(e.deltaY) < 10) {
      // Horizontal trackpad pan
      state.camera.x += e.deltaX / state.camera.zoom;
      state.needsRedraw = true;
    } else {
      // Standard wheel zoom
      const factor = e.deltaY < 0 ? 1.12 : 0.89;
      applyZoomAtScreen(screenX, screenY, factor);
    }
  }, []);

  const applyZoomAtScreen = useCallback((screenX: number, screenY: number, factor: number) => {
    const state = stateRef.current;
    const oldZoom = state.camera.zoom;
    const newZoom = Math.max(0.05, Math.min(10.0, oldZoom * factor));
    if (Math.abs(newZoom - oldZoom) < 0.0001) return;

    const worldBefore = screenToWorld(screenX, screenY);
    state.camera.zoom = newZoom;

    // Solve for new camera x, y so worldBefore stays at screenX, screenY
    const w = state.viewportWidth;
    const h = state.viewportHeight;
    state.camera.x = worldBefore.x - (screenX - w / 2) / newZoom;
    state.camera.y = worldBefore.y - (screenY - h / 2) / newZoom;

    state.needsRedraw = true;
    setZoomPercent(Math.round(newZoom * 100));
  }, [screenToWorld]);

  // Drag & drop files onto canvas
  const handleDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragOver(true);
  }, []);

  const handleDragLeave = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setIsDragOver(false);
  }, []);

  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setIsDragOver(false);

    const canvas = canvasRef.current;
    if (!canvas) return;

    const rect = canvas.getBoundingClientRect();
    const screenX = e.clientX - rect.left;
    const screenY = e.clientY - rect.top;
    const worldPos = screenToWorld(screenX, screenY);

    const files = e.dataTransfer.files;
    const reactflowType = e.dataTransfer.getData('application/reactflow');
    const areNodeType = e.dataTransfer.getData('application/are-node-type');
    const state = stateRef.current;

    if (areNodeType) {
      let mappedType = 'agent_flow';
      if (['view_dashboard', 'view_grid', 'data_source', 'sub_pipeline'].includes(areNodeType)) {
        mappedType = areNodeType;
      }

      const newNode: CanvasNodeData = {
        id: `node-${Date.now()}-${areNodeType}`,
        type: mappedType as CanvasNodeData['type'],
        label: areNodeType.split('_').map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(' '),
        sublabel: 'Double-click to open view',
        x: worldPos.x - 120,
        y: worldPos.y - 45,
        width: 240,
        height: 86,
        embedded: true,
        skipped: false,
        similarityScore: 1.0,
      };
      state.nodes.push(newNode);
      state.needsRedraw = true;
      setNodeCount(state.nodes.length);
      return;
    }

    if (reactflowType === 'social-post') {
      const postId = e.dataTransfer.getData('are/post-id');
      const postText = e.dataTransfer.getData('are/post-text');
      
      const newNode: CanvasNodeData = {
        id: `social-${Date.now()}-${postId}`,
        type: 'memo',
        label: `Social Intelligence`,
        sublabel: postText.length > 50 ? postText.slice(0, 47) + '...' : postText,
        x: worldPos.x - 120,
        y: worldPos.y - 45,
        width: 240,
        height: 86,
        embedded: true,
        skipped: false,
        similarityScore: 0.95,
      };
      
      state.nodes.push(newNode);
      
      // Auto-connect to analysis nodes
      state.links.push({
        fromId: state.nodes[0]?.id || newNode.id,
        toId: newNode.id,
        similarity: 0.95,
        contributingTerms: ['social_sentiment', 'trend_correlation'],
      });
      
      state.needsRedraw = true;
      setNodeCount(state.nodes.length);
      return;
    }

    if (files.length === 0) return;
    for (let i = 0; i < files.length; i++) {
      const file = files[i];
      const ext = file.name.split('.').pop()?.toLowerCase() || '';

      let type: CanvasNodeData['type'] = 'dataset';
      if (['mp3', 'wav', 'm4a', 'flac', 'ogg'].includes(ext)) type = 'transcript';
      else if (['r', 'py', 'ipynb'].includes(ext)) type = 'simulation';
      else if (['md', 'txt', 'docx', 'pdf'].includes(ext)) type = 'knowledge_bank_ref';

      const newNode: CanvasNodeData = {
        id: `node-${Date.now()}-${i}`,
        type,
        label: file.name,
        sublabel: `${(file.size / 1024).toFixed(1)} KB • dropped file`,
        x: worldPos.x - 110 + i * 35,
        y: worldPos.y - 45 + i * 25,
        width: 220,
        height: 86,
        embedded: true,
        skipped: false,
        similarityScore: 0.85,
      };

      state.nodes.push(newNode);
      onFileDrop?.(file.name, newNode.x, newNode.y);
    }

    state.needsRedraw = true;
    setNodeCount(state.nodes.length);
  }, [screenToWorld, onFileDrop]);

  const handleDoubleClick = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const screenX = e.clientX - rect.left;
    const screenY = e.clientY - rect.top;
    const world = screenToWorld(screenX, screenY);
    const hitNode = stateRef.current.nodes.slice().reverse().find(node => {
      return (
        world.x >= node.x &&
        world.x <= node.x + node.width &&
        world.y >= node.y &&
        world.y <= node.y + node.height
      );
    });
    if (hitNode) {
      onNodeDoubleClick?.(hitNode);
    }
  }, [screenToWorld, onNodeDoubleClick]);

  const handleFileInputChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (!files || files.length === 0) return;
    const state = stateRef.current;
    for (let i = 0; i < files.length; i++) {
      const file = files[i];
      const ext = file.name.split('.').pop()?.toLowerCase() || '';
      let type: CanvasNodeData['type'] = 'dataset';
      if (['mp3', 'wav', 'm4a', 'flac', 'ogg'].includes(ext)) type = 'transcript';
      else if (['r', 'py', 'ipynb'].includes(ext)) type = 'simulation';
      else if (['md', 'txt', 'docx', 'pdf'].includes(ext)) type = 'knowledge_bank_ref';

      const newNode: CanvasNodeData = {
        id: `node-${Date.now()}-${i}`,
        type,
        label: file.name,
        sublabel: `${(file.size / 1024).toFixed(1)} KB • Ingested file`,
        x: -60 + i * 35,
        y: -40 + i * 25,
        width: 220,
        height: 86,
        embedded: true,
        skipped: false,
        similarityScore: 0.88,
      };
      state.nodes.push(newNode);
      onFileDrop?.(file.name, newNode.x, newNode.y);
      onSelectNode?.(newNode);
    }
    state.needsRedraw = true;
    setNodeCount(state.nodes.length);
    e.target.value = '';
  }, [onFileDrop, onSelectNode]);

  // Zoom control helpers
  const handleZoomIn = () => {
    const { viewportWidth, viewportHeight } = stateRef.current;
    applyZoomAtScreen(viewportWidth / 2, viewportHeight / 2, 1.25);
  };

  const handleZoomOut = () => {
    const { viewportWidth, viewportHeight } = stateRef.current;
    applyZoomAtScreen(viewportWidth / 2, viewportHeight / 2, 0.8);
  };

  const handleResetView = () => {
    const state = stateRef.current;
    state.camera = { x: 0, y: 0, zoom: 1.0 };
    state.needsRedraw = true;
    setZoomPercent(100);
  };

  const handleFitView = () => {
    const state = stateRef.current;
    if (state.nodes.length === 0) return;

    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const n of state.nodes) {
      minX = Math.min(minX, n.x);
      minY = Math.min(minY, n.y);
      maxX = Math.max(maxX, n.x + n.width);
      maxY = Math.max(maxY, n.y + n.height);
    }

    const padding = 100;
    const contentW = maxX - minX + padding * 2;
    const contentH = maxY - minY + padding * 2;

    const zoomX = state.viewportWidth / contentW;
    const zoomY = state.viewportHeight / contentH;
    const fitZoom = Math.max(0.1, Math.min(1.5, Math.min(zoomX, zoomY)));

    state.camera = {
      x: (minX + maxX) / 2,
      y: (minY + maxY) / 2,
      zoom: fitZoom,
    };
    state.needsRedraw = true;
    setZoomPercent(Math.round(fitZoom * 100));
  };

  return (
    <div ref={containerRef} className="relative w-full h-full overflow-hidden select-none bg-[#090a0f]">
      <canvas
        id="are-canvas"
        ref={canvasRef}
        style={{ cursor: activeCursor }}
        className="w-full h-full block absolute inset-0 touch-none"
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        onWheel={handleWheel}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        onDoubleClick={handleDoubleClick}
      />

      {/* Hidden file input for native browsing */}
      <input
        ref={fileInputRef}
        type="file"
        multiple
        accept=".csv,.parquet,.json,.tsv,.xlsx,.m4a,.wav,.mp3,.R,.py,.md,.pdf"
        style={{ display: 'none' }}
        onChange={handleFileInputChange}
      />

      {/* Drop zone feedback */}
      <div className={`drop-overlay ${isDragOver ? 'active' : ''}`}>
        <span className="drop-overlay-text">Drop research datasets to position by similarity</span>
      </div>

      {/* Floating Canvas HUD */}
      <div className="absolute top-4 left-4 z-20 flex items-center gap-3 px-3 py-2 rounded-xl bg-[#12121c]/80 backdrop-blur-md border border-white/10 text-xs text-white/70 shadow-2xl pointer-events-none">
        <div className="flex items-center gap-1.5 font-mono text-[11px] text-white/90">
          <span className={`w-2 h-2 rounded-full ${similarityEnabled ? 'bg-emerald-400 animate-pulse' : 'bg-amber-400'}`} />
          <span>{similarityEnabled ? 'SIMILARITY CLUSTER ON' : 'SIMILARITY PAUSED'}</span>
        </div>
        <span className="text-white/20">|</span>
        <span>{nodeCount} Nodes</span>
        <span className="text-white/20">|</span>
        <span className="font-mono text-white/90">{zoomPercent}%</span>
      </div>

      {/* Ingest Data Button & Popover */}
      <div className="absolute top-4 right-4 z-20 flex items-center gap-2">
        <button
          onClick={() => setShowIngestMenu(!showIngestMenu)}
          id="canvas-ingest-button"
          className="flex items-center gap-2 px-3 py-1.5 rounded-xl bg-gradient-to-r from-blue-600 to-indigo-600 hover:from-blue-500 hover:to-indigo-500 text-white text-xs font-semibold shadow-lg transition-all border border-blue-400/30 cursor-pointer"
          title="Ingest new research datasets, code, or audio onto canvas"
        >
          <span>➕</span>
          <span>Ingest Data</span>
        </button>

        {showIngestMenu && (
          <div
            className="absolute top-10 right-0 w-64 p-2.5 rounded-xl bg-[#12121c]/95 backdrop-blur-xl border border-white/15 shadow-2xl flex flex-col gap-1.5 z-30"
            style={{ background: 'rgba(18, 18, 28, 0.98)', border: '1px solid rgba(255, 255, 255, 0.15)' }}
          >
            <div style={{ fontSize: 10, fontWeight: 700, color: '#60a5fa', textTransform: 'uppercase', letterSpacing: '0.05em', padding: '2px 4px' }}>
              Data Ingestion
            </div>
            <button
              onClick={() => {
                fileInputRef.current?.click();
                setShowIngestMenu(false);
              }}
              style={{
                display: 'flex', alignItems: 'center', gap: 8, padding: '6px 8px', borderRadius: 6,
                background: 'rgba(255, 255, 255, 0.05)', border: '1px solid rgba(255, 255, 255, 0.08)',
                color: 'white', fontSize: 11, cursor: 'pointer', textAlign: 'left',
              }}
            >
              <span style={{ fontSize: 14 }}>📁</span>
              <div>
                <div style={{ fontWeight: 600 }}>Browse Computer Files...</div>
                <div style={{ fontSize: 9, color: 'rgba(255,255,255,0.45)' }}>CSV, Parquet, JSON, Audio, R</div>
              </div>
            </button>
            <div style={{ height: 1, background: 'rgba(255,255,255,0.08)', margin: '3px 0' }} />
            <div style={{ fontSize: 9, fontWeight: 600, color: 'rgba(255,255,255,0.4)', textTransform: 'uppercase', padding: '0 4px' }}>
              Quick Add Sample Datasets
            </div>
            <button
              onClick={() => {
                const state = stateRef.current;
                const newNode: CanvasNodeData = {
                  id: `dataset-${Date.now()}`,
                  type: 'dataset',
                  label: 'amazon_sentinel2_ndvi.parquet',
                  sublabel: '42,800 rows • 12 bands • Multispectral',
                  x: -140 + Math.random() * 60,
                  y: -100 + Math.random() * 60,
                  width: 220,
                  height: 86,
                  embedded: true,
                  skipped: false,
                  similarityScore: 0.94,
                };
                state.nodes.push(newNode);
                state.links.push({
                  fromId: 'node-1',
                  toId: newNode.id,
                  similarity: 0.94,
                  contributingTerms: ['multispectral', 'ndvi_index', 'sentinel_b8_b4'],
                });
                state.needsRedraw = true;
                setNodeCount(state.nodes.length);
                onSelectNode?.(newNode);
                setShowIngestMenu(false);
              }}
              style={{
                display: 'flex', alignItems: 'center', gap: 6, padding: '5px 8px', borderRadius: 6,
                background: 'transparent', border: 'none', color: 'rgba(255,255,255,0.85)',
                fontSize: 11, cursor: 'pointer', textAlign: 'left',
              }}
            >
              <span>🛰️</span>
              <span>Amazon Sentinel-2 NDVI</span>
            </button>
            <button
              onClick={() => {
                const state = stateRef.current;
                const newNode: CanvasNodeData = {
                  id: `dataset-${Date.now()}`,
                  type: 'dataset',
                  label: 'sensor_iot_telemetry_100hz.csv',
                  sublabel: '18 stations • 1Hz sample • Temp/Humidity',
                  x: 30 + Math.random() * 60,
                  y: -120 + Math.random() * 60,
                  width: 220,
                  height: 86,
                  embedded: true,
                  skipped: false,
                  similarityScore: 0.88,
                };
                state.nodes.push(newNode);
                state.links.push({
                  fromId: 'node-2',
                  toId: newNode.id,
                  similarity: 0.88,
                  contributingTerms: ['sensor_telemetry', 'microclimate', 'iot_time_series'],
                });
                state.needsRedraw = true;
                setNodeCount(state.nodes.length);
                onSelectNode?.(newNode);
                setShowIngestMenu(false);
              }}
              style={{
                display: 'flex', alignItems: 'center', gap: 6, padding: '5px 8px', borderRadius: 6,
                background: 'transparent', border: 'none', color: 'rgba(255,255,255,0.85)',
                fontSize: 11, cursor: 'pointer', textAlign: 'left',
              }}
            >
              <span>📊</span>
              <span>Sensor IoT Telemetry (CSV)</span>
            </button>
            <button
              onClick={() => {
                const state = stateRef.current;
                const newNode: CanvasNodeData = {
                  id: `transcript-${Date.now()}`,
                  type: 'transcript',
                  label: 'ranger_interview_station07.wav',
                  sublabel: '28:40 • 3 speakers diarized',
                  x: -310 + Math.random() * 50,
                  y: 110 + Math.random() * 50,
                  width: 220,
                  height: 86,
                  embedded: true,
                  skipped: false,
                  similarityScore: 0.86,
                };
                state.nodes.push(newNode);
                state.links.push({
                  fromId: 'node-4',
                  toId: newNode.id,
                  similarity: 0.86,
                  contributingTerms: ['interview_transcript', 'thematic_coding', 'grounded_theory'],
                });
                state.needsRedraw = true;
                setNodeCount(state.nodes.length);
                onSelectNode?.(newNode);
                setShowIngestMenu(false);
              }}
              style={{
                display: 'flex', alignItems: 'center', gap: 6, padding: '5px 8px', borderRadius: 6,
                background: 'transparent', border: 'none', color: 'rgba(255,255,255,0.85)',
                fontSize: 11, cursor: 'pointer', textAlign: 'left',
              }}
            >
              <span>🎙️</span>
              <span>Ranger Field Interview (.WAV)</span>
            </button>
          </div>
        )}
      </div>

      {/* Onboarding Explainer for Similarity Edges (§9 / Task 2.5) */}
      {hoveredEdgeTooltip && (
        <div
          style={{
            position: 'absolute',
            left: hoveredEdgeTooltip.screenX + 14,
            top: hoveredEdgeTooltip.screenY - 38,
            zIndex: 35,
            pointerEvents: 'none',
            padding: '8px 12px',
            borderRadius: 8,
            background: 'rgba(15, 17, 26, 0.95)',
            backdropFilter: 'blur(16px)',
            border: '1px solid rgba(59, 147, 247, 0.4)',
            boxShadow: '0 8px 30px rgba(0,0,0,0.7)',
            display: 'flex',
            flexDirection: 'column',
            gap: 4,
            maxWidth: 240,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <span style={{ fontSize: 10, fontWeight: 700, color: '#60a5fa', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
              Similarity Edge
            </span>
            <span style={{ fontSize: 10, fontWeight: 700, color: '#34d399', fontFamily: 'monospace' }}>
              {Math.round(hoveredEdgeTooltip.similarity * 100)}% Match
            </span>
          </div>
          <div style={{ fontSize: 10, color: 'rgba(255, 255, 255, 0.5)' }}>
            Top contributing features:
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 2 }}>
            {hoveredEdgeTooltip.terms.map((term, i) => (
              <span key={i} style={{ fontSize: 9, padding: '2px 6px', borderRadius: 4, background: 'rgba(59, 147, 247, 0.15)', color: '#93c5fd', fontFamily: 'monospace' }}>
                {term}
              </span>
            ))}
          </div>
        </div>
      )}

      {/* Bottom Floating Navigation Controls */}
      <div className="absolute bottom-4 right-4 z-20 flex items-center gap-1.5 p-1.5 rounded-xl bg-[#12121c]/85 backdrop-blur-md border border-white/10 shadow-2xl">
        <button
          onClick={handleZoomOut}
          title="Zoom Out"
          className="w-8 h-8 rounded-lg flex items-center justify-center text-white/70 hover:text-white hover:bg-white/10 transition-colors text-sm font-bold"
        >
          −
        </button>
        <button
          onClick={handleResetView}
          title="Reset to 100%"
          className="px-2.5 h-8 rounded-lg flex items-center justify-center text-white/70 hover:text-white hover:bg-white/10 font-mono text-xs transition-colors"
        >
          {zoomPercent}%
        </button>
        <button
          onClick={handleZoomIn}
          title="Zoom In"
          className="w-8 h-8 rounded-lg flex items-center justify-center text-white/70 hover:text-white hover:bg-white/10 transition-colors text-sm font-bold"
        >
          +
        </button>
        <div className="w-[1px] h-5 bg-white/15 my-auto mx-0.5" />
        <button
          onClick={handleFitView}
          title="Fit All Nodes to View"
          className="px-2.5 h-8 rounded-lg flex items-center justify-center text-white/70 hover:text-white hover:bg-white/10 text-xs font-medium transition-colors"
        >
          Fit All
        </button>
      </div>
    </div>
  );
}

// ============================================================================
// Canvas 2D Fast GPU Rendering Routines
// ============================================================================

function drawInfiniteGrid(ctx: CanvasRenderingContext2D, camera: { x: number; y: number; zoom: number }, screenW: number, screenH: number) {
  const { x: camX, y: camY, zoom } = camera;
  const halfW = (screenW / 2) / zoom;
  const halfH = (screenH / 2) / zoom;

  const baseSpacing = 40;
  let mult = 1;
  if (zoom < 0.25) mult = 8;
  else if (zoom < 0.5) mult = 4;
  else if (zoom < 0.8) mult = 2;

  const step = baseSpacing * mult;
  const startX = Math.floor((camX - halfW) / step) * step;
  const startY = Math.floor((camY - halfH) / step) * step;
  const endX = camX + halfW;
  const endY = camY + halfH;

  const dotRadius = Math.max(0.6, Math.min(2.0, 1.2 / zoom));

  ctx.fillStyle = 'rgba(255, 255, 255, 0.08)';
  for (let x = startX; x <= endX; x += step) {
    for (let y = startY; y <= endY; y += step) {
      // Draw grid points
      const isMajor = (Math.round(x) % (step * 4) === 0) && (Math.round(y) % (step * 4) === 0);
      if (isMajor) {
        ctx.fillStyle = 'rgba(255, 255, 255, 0.18)';
        ctx.fillRect(x - dotRadius * 1.4, y - dotRadius * 1.4, dotRadius * 2.8, dotRadius * 2.8);
        ctx.fillStyle = 'rgba(255, 255, 255, 0.08)';
      } else {
        ctx.fillRect(x - dotRadius, y - dotRadius, dotRadius * 2, dotRadius * 2);
      }
    }
  }
}

function drawSimilarityLinks(
  ctx: CanvasRenderingContext2D,
  nodes: CanvasNodeData[],
  links: ConnectionLink[],
  zoom: number
) {
  if (zoom < 0.15) return;

  const nodeMap = new Map<string, CanvasNodeData>();
  for (const n of nodes) nodeMap.set(n.id, n);

  for (const link of links) {
    const from = nodeMap.get(link.fromId);
    const to = nodeMap.get(link.toId);
    if (!from || !to) continue;

    const startX = from.x + from.width;
    const startY = from.y + from.height / 2;
    const endX = to.x;
    const endY = to.y + to.height / 2;

    const dx = Math.abs(endX - startX) * 0.5;
    const cp1x = startX + Math.max(40, dx);
    const cp1y = startY;
    const cp2x = endX - Math.max(40, dx);
    const cp2y = endY;

    ctx.save();
    ctx.beginPath();
    ctx.moveTo(startX, startY);
    ctx.bezierCurveTo(cp1x, cp1y, cp2x, cp2y, endX, endY);
    ctx.strokeStyle = `rgba(59, 147, 247, ${0.15 + link.similarity * 0.25})`;
    ctx.lineWidth = Math.max(1, 1.5 * link.similarity);
    ctx.setLineDash([4, 4]);
    ctx.stroke();

    // Small similarity badge in middle of curve
    if (zoom > 0.4) {
      const midX = (startX + endX) / 2;
      const midY = (startY + endY) / 2;
      ctx.fillStyle = 'rgba(18, 18, 28, 0.85)';
      ctx.strokeStyle = 'rgba(59, 147, 247, 0.3)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.roundRect(midX - 22, midY - 10, 44, 20, 6);
      ctx.fill();
      ctx.stroke();

      ctx.font = "600 10px 'JetBrains Mono', monospace";
      ctx.fillStyle = '#60a5fa';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(`${Math.round(link.similarity * 100)}%`, midX, midY);
    }

    ctx.restore();
  }
}

function drawNodeCard(
  ctx: CanvasRenderingContext2D,
  node: CanvasNodeData,
  zoom: number,
  selected: boolean,
  hovered: boolean
) {
  const { x, y, width: w, height: h } = node;
  const theme = NODE_THEMES[node.type] || NODE_THEMES.dataset;
  const radius = 12;

  ctx.save();

  // Glow on select or hover
  if (selected) {
    ctx.shadowColor = theme.accent;
    ctx.shadowBlur = 24;
  } else if (hovered) {
    ctx.shadowColor = 'rgba(255, 255, 255, 0.25)';
    ctx.shadowBlur = 12;
  }

  // Card Background
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, radius);
  ctx.fillStyle = selected
    ? `rgba(${theme.base}, 0.22)`
    : hovered
    ? `rgba(${theme.base}, 0.16)`
    : 'rgba(15, 16, 24, 0.88)';
  ctx.fill();

  // Border
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, radius);
  if (selected) {
    ctx.strokeStyle = theme.accent;
    ctx.lineWidth = 2;
  } else if (node.skipped) {
    ctx.strokeStyle = 'rgba(234, 179, 8, 0.5)';
    ctx.lineWidth = 1.5;
    ctx.setLineDash([5, 4]);
  } else {
    ctx.strokeStyle = hovered ? 'rgba(255, 255, 255, 0.25)' : 'rgba(255, 255, 255, 0.09)';
    ctx.lineWidth = 1;
  }
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.shadowBlur = 0;

  // Left accent bar
  ctx.fillStyle = theme.accent;
  ctx.beginPath();
  ctx.roundRect(x + 1, y + 6, 4, h - 12, 2);
  ctx.fill();

  // Connection ports (Left / Right handles)
  if (zoom > 0.3) {
    ctx.fillStyle = theme.accent;
    ctx.beginPath();
    ctx.arc(x, y + h / 2, 4, 0, Math.PI * 2);
    ctx.arc(x + w, y + h / 2, 4, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = '#090a0f';
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }

  // Content (scales with zoom)
  if (zoom > 0.18) {
    // Type Tag Badge
    ctx.font = "700 9px 'Inter', sans-serif";
    ctx.fillStyle = theme.accent;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText(theme.badge, x + 16, y + 14);

    // Skipped Indicator (§4A.1)
    if (node.skipped) {
      ctx.font = "600 8px 'Inter', sans-serif";
      ctx.fillStyle = 'rgba(234, 179, 8, 0.9)';
      ctx.textAlign = 'right';
      ctx.fillText('⚡ RAW (NO EMBED)', x + w - 12, y + 14);
    } else if (node.similarityScore) {
      ctx.font = "600 9px 'JetBrains Mono', monospace";
      ctx.fillStyle = 'rgba(255, 255, 255, 0.4)';
      ctx.textAlign = 'right';
      ctx.fillText(`sim: ${(node.similarityScore).toFixed(2)}`, x + w - 12, y + 14);
    }

    // Title
    ctx.font = "600 13px 'Inter', sans-serif";
    ctx.fillStyle = selected ? '#ffffff' : 'rgba(255, 255, 255, 0.95)';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    const truncated = node.label.length > 25 ? node.label.slice(0, 24) + '…' : node.label;
    ctx.fillText(truncated, x + 16, y + 32);

    // Sublabel / Meta
    if (node.sublabel) {
      ctx.font = "400 11px 'Inter', sans-serif";
      ctx.fillStyle = 'rgba(255, 255, 255, 0.45)';
      ctx.fillText(node.sublabel, x + 16, y + 54);
    }
  }

  ctx.restore();
}
