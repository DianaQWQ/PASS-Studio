export type WorkflowConfig = {
  mode: "prepare" | "preprocess" | "graph";
  dataset: string;
  source: string;
  design: string;
  protein: string;
  analysis: Record<string, string>;
  charts: string[];
  graph_settings: Record<string, Record<string, string>>;
  editing_chart?: string;
  sample_mapping: { experiment: string; group: string }[];
  source_options: Record<string, string>;
  design_rows: { column: string; group: string }[];
  design_dirty: boolean;
};
export type Preset = {
  name: string;
  compatible: boolean;
  reason: string;
  dataset?: string;
  mode?: string;
};
export type RuntimeReport = {
  ready: boolean;
  available?: boolean;
  path: string;
  configured_path?: string;
  checked_at?: string | null;
  version?: string;
  python_version?: string;
  error?: string;
  saved?: boolean;
  python?: { name: string; ready: boolean; version: string; error?: string }[];
  packages?: {
    name: string;
    ready: boolean;
    version: string;
    error?: string;
  }[];
  libraries?: string[];
};
export type TableView = {
  path: string;
  sheets: string[];
  sheet: string;
  header_row: number;
  columns: string[];
  rows: (string | number | boolean | null)[][];
  total: number;
  read_rows: number;
  offset: number;
  limit: number;
  scan_limit: number;
  truncated: boolean;
  column_truncated: boolean;
};
export type FileOption = {
  path: string;
  label: string;
  source_dir?: string;
  figure_files?: string[];
};
export type InputView = TableView & {
  files: FileOption[];
  samples: {
    column: string;
    sample: string;
    group: string;
    missing: number;
    zeros: number;
    positive: number;
    invalid: number;
  }[];
};
