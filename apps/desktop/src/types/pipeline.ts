export interface FormulaGenResponse {
  formula: string | null;
  transform_code: string | null;
  explanation: string;
  requires_sandbox: boolean;
  error: string | null;
}

export interface NodeResult {
  node_id: string;
  status: 'completed' | 'blocked' | 'error' | 'skipped';
  result?: any;
  error?: string;
  duration_ms: number;
}

export interface PipelineRunResult {
  run_id: string;
  status: 'completed' | 'blocked' | 'error';
  node_results: Record<string, NodeResult>;
  error?: string;
  total_duration_ms?: number;
  duration_ms?: number;
  blocked_node_id?: string | null;
}

export interface SupersetGuestTokenResponse {
  token: string;
  dataset_id?: number;
  dashboard_uuid?: string;
}
