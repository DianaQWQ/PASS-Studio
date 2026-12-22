export type BatchParam = {
  key: string;
  label: string;
  default: string;
  choices: string[];
  kind: string;
  description?: string;
  editable?: boolean;
  minimum?: number;
  maximum?: number;
};
export type Preparation = {
  source_key: string;
  source_dir: string;
  datasets: string[];
  sample_mapping: { experiment: string; group: string }[];
  source_options: Record<string, string>;
  dataset_options: Record<string, Record<string, string>>;
};
export type BatchPreset = {
  schema_version: number;
  name: string;
  stages: string[];
  design_file: string;
  analysis: Record<string, string>;
  plot: Record<string, string>;
  acetyl_plot: Record<string, string>;
  graph_settings: Record<string, Record<string, string>>;
  david_settings: Record<string, string>;
  maxquant_settings: Record<string, string>;
  preparation_settings: Partial<Preparation>;
  preparation_by_dataset: Record<string, Preparation>;
  workflow_mode: string;
  source_layout: string;
  design_rows: { column: string; group: string }[];
  migration_note?: string;
};
export type BatchConfig = {
  schema_version: number;
  preset: BatchPreset;
  items: Record<string, string>[];
  resume_id: string;
  replot_id: string;
};
export type BatchHistory = {
  id: string;
  task: string;
  title: string;
  time: string;
  status: string;
  resumable: boolean;
};
export type BatchCatalog = {
  config: BatchConfig;
  draft_error: string;
  modules: {
    key: string;
    label: string;
    group: string;
    parameters: BatchParam[];
  }[];
  presets: { name: string; builtin: boolean; value: BatchPreset }[];
  fields: { key: string; label: string; kind: string }[];
  analysis_parameters: BatchParam[];
  preparation_parameters: BatchParam[];
  dataset_parameters: Record<string, BatchParam[]>;
  preparation_default: Preparation;
  email: string;
  species: string[];
  connection_modes: Record<string, string>;
  david_defaults: Record<string, string>;
  history: BatchHistory[];
};
export type BatchRowProgress = {
  index: number;
  label: string;
  status: string;
  stage: string;
  error: string;
  steps: {
    stage?: string;
    state?: string;
    status?: string;
    message?: string;
  }[];
};
export type BatchJob = {
  phase_elapsed?: number;
  cancel_requested?: boolean;
  network_wait?: { method: string; seconds: number } | null;
  step_current?: number | null;
  step_total?: number | null;
  resources?: { python: Resource; r: Resource; scope: string };
  id: string;
  kind?: string;
  custom_scope?: string;
  custom_module?: string;
  custom_variant?: string;
  workflow_module?: string;
  title: string;
  status: string;
  phase: string;
  elapsed: number;
  error: string;
  task_id: string | null;
  project?: string;
  results_root?: string;
  batch?: {
    total: number;
    modules: number;
    completed_steps: number;
    rows: BatchRowProgress[];
    run_dir: string;
    summary: string;
  };
};
type Resource = {
  processes: number;
  cpu_percent: number | null;
  rss_bytes: number | null;
  peak_rss_bytes: number | null;
};
export type BatchProgress = {
  job: BatchJob | null;
  events: { time: string; message: string }[];
};
export type BatchPlan = {
  errors: string[];
  required: string[];
  optional: string[];
  preview: string;
  rows: { index: number; missing: string[] }[];
};
