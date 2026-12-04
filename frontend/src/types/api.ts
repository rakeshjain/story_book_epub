export type WorkflowMode = "manual" | "crawl" | "batch";
export type IndexType = "books" | "authors";
export type JobStatus = "queued" | "running" | "completed" | "failed" | "cancelled";
export type LogLevel = "info" | "success" | "warning" | "error" | "debug";

export interface MediaSettings {
  extract_covers: boolean;
  embed_images: boolean;
}

export interface VerificationSettings {
  verify_output: boolean;
  block_invalid_output: boolean;
  overwrite_existing: boolean;
}

export interface AppSettings {
  mode: WorkflowMode;
  allowOutside: boolean;
  debugLogs: boolean;
  media: MediaSettings;
  verification: VerificationSettings;
}

export interface DiscoveredItem {
  title: string;
  url: string;
  kind: "chapter" | "book" | "landing";
}

export interface DiscoveryResponse {
  items: DiscoveredItem[];
  landing_included: boolean;
  book_title: string | null;
  author: string | null;
  resolved_index_url: string | null;
  note: string | null;
}

export interface VerificationIssue {
  severity: "error" | "warning";
  code: string;
  message: string;
  location: string | null;
}

export interface VerificationSummary {
  source: string;
  valid: boolean;
  summary: string;
  error_count: number;
  warning_count: number;
  stats: Record<string, unknown>;
  issues: VerificationIssue[];
}

export interface GeneratedArtifact {
  file_name: string;
  relative_path: string;
  title: string;
  author: string | null;
  size_bytes: number;
  reused_existing: boolean;
  verification: VerificationSummary | null;
}

export interface LibraryItem {
  file_name: string;
  relative_path: string;
  author_dir: string | null;
  size_bytes: number;
  modified_at: string;
  verification: VerificationSummary;
}

export interface LibraryResponse {
  items: LibraryItem[];
  total: number;
  valid_count: number;
  invalid_count: number;
}

export interface JobLogEntry {
  id: number;
  timestamp: string;
  level: LogLevel;
  message: string;
}

export interface JobResult {
  artifacts: GeneratedArtifact[];
  skipped_count: number;
  failed_count: number;
  discovered_items: DiscoveredItem[];
}

export interface JobSnapshot {
  job_id: string;
  mode: WorkflowMode;
  status: JobStatus;
  stage: string;
  current: number;
  total: number;
  progress: number;
  status_message: string;
  error: string | null;
  logs: JobLogEntry[];
  result: JobResult | null;
  created_at: string;
  updated_at: string;
}

export interface CacheStats {
  entries: number;
  hits: number;
  misses: number;
  ttl_seconds: number;
}

export interface MetricsResponse {
  library_count: number;
  valid_count: number;
  invalid_count: number;
  output_dir: string;
  cache: CacheStats;
  latest_job: JobSnapshot | null;
}
