/**
 * Plugin manifest schema types — mirrors plugin.json structure
 * from ARE_architecture_v2.md §6.
 */

export interface PluginManifest {
  plugin_id: string;
  name: string;
  version: string;
  sector: string;
  ui_components: PluginUIComponents;
  backend_tools: PluginBackendTool[];
  knowledge_bank?: PluginKnowledgeBank;
  report_templates?: PluginReportTemplate[];
  permissions: PluginPermissions;
}

export interface PluginUIComponents {
  left_panel: PluginPanelItem[];
  right_panel: PluginPanelItem[];
  node_types: PluginNodeType[];
}

export interface PluginPanelItem {
  id: string;
  label: string;
  tool: string;
}

export interface PluginNodeType {
  type: string;
  renderer: string;
}

export interface PluginBackendTool {
  name: string;
  entry: string;
  sandbox_tier: 'wasm' | 'e2b' | 'container';
}

export interface PluginKnowledgeBank {
  index: string;
  local_refs_dir: string;
  embed_fields: string[];
  namespace: string;
}

export interface PluginReportTemplate {
  id: string;
  label: string;
  file: string;
  output_formats: ('md' | 'pdf' | 'docx')[];
  sections: string[];
}

export interface PluginPermissions {
  network: string[];
  filesystem: 'sandbox-scoped-only' | string;
}
