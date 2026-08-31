/**
 * Canvas node schema types — defines the data model for all node types
 * that can appear on the infinite canvas.
 *
 * v3 additions: superset_chart | pipeline_canvas | data_grid
 */

export type NodeType =
  | 'dataset'
  | 'transcript'
  | 'agent_flow'
  | 'report'
  | 'simulation'
  | 'knowledge_bank_ref'
  | 'memo'
  | 'custom'
  // --- v3 new node types ---
  | 'superset_chart'   // Embedded Superset chart or SQL Lab frame
  | 'pipeline_canvas'  // Saved React Flow pipeline graph
  | 'data_grid'        // Univer spreadsheet snapshot
  // --- Tableau-grade BI Visualizations & Authoring ---
  | 'bar_chart'
  | 'line_chart'
  | 'scatter_plot'
  | 'map_view'
  | 'globe_3d'
  | 'treemap'
  | 'heatmap_matrix'
  | 'gantt_bar'
  | 'box_plot'
  | 'waterfall'
  | 'histogram'
  | 'donut_pie'
  | 'bullet_chart'
  | 'marks_card'
  | 'shelves_config'
  | 'color_palette'
  | 'quick_filter'
  | 'kpi_metric';

export interface BIShelvesConfig {
  columns: string[];
  rows: string[];
  pages: string[];
  filters: Array<{ field: string; operator: string; value: string | string[] }>;
}

export interface MarksCardConfig {
  markType: 'automatic' | 'bar' | 'line' | 'area' | 'scatter' | 'pie' | 'map' | 'treemap';
  colorField?: string;
  colorPalette?: string;
  customColors?: Record<string, string>;
  sizeField?: string;
  sizeValue?: number;
  labelField?: string;
  showLabels?: boolean;
  detailFields?: string[];
  tooltipFields?: string[];
}

export interface ColorPaletteConfig {
  paletteName: string;
  colors: string[];
  fieldBindings: Record<string, string>;
}

export interface CanvasNode {
  id: string;
  type: NodeType;
  label: string;
  x: number;
  y: number;
  width: number;
  height: number;

  /** File metadata (for dataset/transcript nodes) */
  file?: FileMetadata;

  /** Embedding state */
  embedded: boolean;
  skipped: boolean;

  /** Custom plugin node type (when type === 'custom') */
  custom_type?: string;
  plugin_id?: string;

  /** Visual state */
  selected: boolean;
  locked: boolean;

  // --- v3 extended metadata ---

  /** superset_chart node: the Superset embed UUID and guest token URL */
  superset?: SupersetNodeMeta;

  /** pipeline_canvas node: summary of the saved pipeline */
  pipeline?: PipelineNodeMeta;

  /** data_grid node: reference to the backing dataset */
  grid?: DataGridNodeMeta;
}

/** Superset chart node metadata */
export interface SupersetNodeMeta {
  /** Superset dataset ID registered via dataset_sync */
  dataset_id: number;
  /** Dashboard UUID (for full dashboard embeds) */
  dashboard_uuid?: string;
  /** Direct explore / chart builder URL */
  embed_url: string;
  /** Superset base URL */
  superset_url: string;
}

/** Pipeline canvas node metadata */
export interface PipelineNodeMeta {
  /** Unique pipeline run ID */
  run_id: string;
  /** Serialised React Flow DAG (nodes + edges JSON) */
  dag_json: string;
  /** Human-readable summary of what the pipeline does */
  summary: string;
  /** Last execution status */
  last_status?: 'completed' | 'blocked' | 'error' | 'not_run';
}

/** Data grid node metadata */
export interface DataGridNodeMeta {
  /** Reference to the ARE canvas dataset node */
  dataset_ref: string;
  /** Path to the backing parquet/CSV file */
  file_path: string;
  /** Number of rows at last save */
  row_count?: number;
  /** Univer workbook JSON snapshot (may be large) */
  workbook_snapshot?: string;
}

// ---------------------------------------------------------------------------
// Pipeline types (used by PipelineStore and pipeline runner)
// ---------------------------------------------------------------------------

export interface PipelineNodeConfig {
  id: string;
  type: 'source' | 'transform' | 'sandbox' | 'lancedb' | 'superset' | 'visualize';
  data: Record<string, unknown>;
  position: { x: number; y: number };
}

export interface PipelineEdge {
  id: string;
  source: string;
  target: string;
}

export interface PipelineDAG {
  nodes: PipelineNodeConfig[];
  edges: PipelineEdge[];
}

export interface PipelineNodeResult {
  status: 'completed' | 'error' | 'blocked';
  result: Record<string, unknown>;
  duration_ms: number;
}

export interface PipelineRunResult {
  run_id: string;
  status: 'completed' | 'blocked' | 'error';
  duration_ms: number;
  node_results: Record<string, PipelineNodeResult>;
  blocked_node_id: string | null;
  error: string | null;
}

// ---------------------------------------------------------------------------
// Superset guest token API response
// ---------------------------------------------------------------------------

export interface SupersetGuestTokenResponse {
  token: string;
  dataset_id?: number;
  dashboard_uuid?: string;
}

// ---------------------------------------------------------------------------
// Formula gen API
// ---------------------------------------------------------------------------

export interface FormulaGenRequest {
  instruction: string;
  schema: Array<{ name: string; type: string }>;
  selected_range?: string;
}

export interface FormulaGenResponse {
  formula: string | null;
  transform_code: string | null;
  explanation: string;
  requires_sandbox: boolean;
  error: string | null;
}

export interface FileMetadata {
  filename: string;
  file_type: string;
  size_bytes: number;
  path: string;
  mime_type?: string;
}

export interface SimilarityEdge {
  id: string;
  source_id: string;
  target_id: string;
  similarity: number;
  contributing_features: string[];
}

export interface CanvasState {
  nodes: CanvasNode[];
  edges: SimilarityEdge[];
  camera: CameraState;
  similarity_toggle_global: boolean;
}

export interface CameraState {
  x: number;
  y: number;
  zoom: number;
}
