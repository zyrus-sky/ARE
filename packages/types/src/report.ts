/**
 * Report schema types — defines the data model for report generation
 * from ARE_architecture_v2.md §4F.
 */

export interface ReportRequest {
  template_id: string;
  plugin_id: string;
  selected_node_ids: string[];
  output_format: 'md' | 'pdf' | 'docx';
}

export interface ReportSection {
  name: string;
  content: string;
  source_node_ids: string[];
  /** Whether this section was populated from canvas data or left empty */
  populated: boolean;
}

export interface GeneratedReport {
  id: string;
  template_id: string;
  plugin_id: string;
  sections: ReportSection[];
  output_path: string;
  generated_at: string;
  /** Every section traces back to source nodes — not optional per §4F.3c */
  citation_map: Record<string, string[]>;
}
