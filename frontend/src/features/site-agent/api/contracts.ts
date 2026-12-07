export type Config = { configured: boolean; model: string | null; message: string };
export type AgentEvent = { kind: string; message: string; data: unknown; at: string };
type RunProgress = {
  stage: string;
  label: string;
  completed_stages: string[];
  skipped_stages: string[];
};
export type Run = {
  id: string;
  site_url: string;
  keyword: string;
  status: string;
  error: string | null;
  adapter_id: string | null;
  created_at: string;
  events?: AgentEvent[];
  operation?: string;
  result?: unknown;
  workflow?: Workflow;
  reused?: boolean;
  progress?: RunProgress;
};
type Manifest = {
  url: string;
  duration_seconds: number;
  master: boolean;
  headers: Record<string, string>;
};
export type Media = {
  manifests: Manifest[];
  verified: boolean;
  manifest_verified?: boolean;
  playback_verified: boolean;
  duration_seconds: number | null;
  note: string;
  resolved?: boolean;
  media_url?: string | null;
  headers?: Record<string, string>;
  strategy?: string;
  source?: string;
  rule_reused?: boolean;
  verification_error?: string | null;
};
export type Adapter = {
  id: string;
  status?: string;
  source_site_url?: string;
  node_script_sha256?: string;
  quickjs_export?: boolean;
  created_at?: string;
  spec: { name: string; base_url: string };
  validation: {
    warnings: string[];
    scope: string;
    search_count: number;
    detail_count: number;
  };
};
export type Repair = { status: "repairing"; run_id: string; message: string };
export type SearchItem = { title: string; url: string };
type Line = {
  id?: string;
  name: string;
  episodes_loaded?: boolean;
  episodes: { name: string; url: string }[];
};
export type Detail = {
  title: string;
  url: string;
  selected_line_id?: string;
  lines: Line[];
};
export type LineResult = { detail_url: string; line: Line };
type Workflow = {
  keyword: string;
  search: { items: SearchItem[] };
  detail: Detail | null;
};
export type Operation = "search" | "detail" | "line" | "resolve";
export type Payload = {
  operation: Operation;
  keyword?: string;
  url?: string;
  line_id?: string;
};
export type AdapterFile =
  | "adapter.py"
  | "adapter.mjs"
  | "adapter.quickjs.js"
  | "quickjs.config.json"
  | "recipe.json"
  | "package.json";
