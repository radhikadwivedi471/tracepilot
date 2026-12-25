export type FailureCategory =
  | "dependency"
  | "cuda_oom"
  | "tensor_shape_mismatch"
  | "config_env"
  | "test_assertion"
  | "linux_permission_path"
  | "unknown";

export type SourceType = "code" | "runbook";
export type SandboxStatus = "passed" | "failed" | "skipped" | "error";
export type DiagnosisStatus = "diagnosed" | "healthy";
export type CommandRunStatus = "passed" | "failed";
export type DiagnosisStage =
  | "cloning"
  | "indexing"
  | "retrieving"
  | "analyzing"
  | "verifying"
  | "reporting";

export interface StageEvent {
  type: "stage";
  stage: DiagnosisStage;
  message: string;
  elapsed_ms: number;
}

export type StageTimings = Partial<Record<DiagnosisStage, number>>;

export interface TestCommandResult {
  status: CommandRunStatus;
  command: string;
  exit_code: number;
  duration_seconds: number;
  output_summary: string;
  stdout: string;
  stderr: string;
}

export interface StackFrame {
  file: string;
  line: number | null;
  function: string | null;
  code: string | null;
}

export interface ParsedLog {
  raw_chars: number;
  sanitized_chars: number;
  was_truncated: boolean;
  secrets_redacted: number;
  exit_code: number | null;
  exceptions: string[];
  stack_frames: StackFrame[];
  error_lines: string[];
  referenced_files: string[];
  stderr_tail: string;
  cuda_oom_details: string[];
  shape_mismatch_details: string[];
  missing_modules: string[];
  missing_env_vars: string[];
  category_hints: FailureCategory[];
}

export interface TokenUsage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  calls: number;
}

export interface AffectedFile {
  path: string;
  reason: string;
  symbols: string[];
  lines: number[];
}

export interface SandboxResult {
  status: SandboxStatus;
  ran: boolean;
  patch_applied: boolean | null;
  exit_code: number | null;
  container_exit_code: number | null;
  timed_out: boolean;
  duration_seconds: number;
  reason: string | null;
  command: string | null;
  image: string | null;
  stdout: string;
  stderr: string;
}

export interface RetrievedReference {
  source_type: SourceType;
  path: string;
  start_line: number;
  end_line: number;
  symbol: string;
  kind: string;
  rrf_score: number;
  dense_rank: number | null;
  bm25_rank: number | null;
}

export interface DiagnosisRequest {
  raw_log?: string;
  stderr?: string;
  repo_path: string;
  github_url?: string;
  github_ref?: string;
  test_command?: string;
  verify_command?: string;
  verify_in_sandbox: boolean;
  repository?: string;
  pr_number?: number;
  issue_number?: number;
  post_comment?: boolean;
}

export interface DiagnosisResponse {
  request_id: string;
  created_at: string;
  status: DiagnosisStatus;
  healthy: boolean;
  repository: string | null;
  command_result: TestCommandResult | null;
  category: FailureCategory;
  category_confidence: number;
  root_cause_confidence: number;
  summary: string;
  root_cause: string;
  explanation: string;
  affected_files: AffectedFile[];
  patch: string | null;
  remediation_steps: string[];
  verification: SandboxResult | null;
  report_markdown: string | null;
  comment_url: string | null;
  comment_posted: boolean;
  references: RetrievedReference[];
  parsed_log: ParsedLog;
  usage: TokenUsage;
  model: string | null;
  latency_ms: number;
  warnings: string[];
}

export interface HealthResponse {
  status: "ok";
  app: string;
  version: string;
  llm_configured: boolean;
  github_configured: boolean;
  sandbox_enabled: boolean;
  auth_enabled: boolean;
}

export interface IndexRequest {
  repo_path: string;
  github_url?: string;
  github_ref?: string;
  include_runbooks: boolean;
}

export interface IndexResponse {
  repo_id: string;
  files_indexed: number;
  code_chunks: number;
  runbook_chunks: number;
  removed_chunks: number;
  duration_seconds: number;
}

export interface ErrorResponse {
  detail: string;
  code: string;
  request_id: string | null;
}

export interface HistoryRecord {
  id: string;
  createdAt: string;
  repository: string;
  category: FailureCategory;
  status: DiagnosisStatus;
  summary: string;
  confidence: number;
  latencyMs: number;
  response: DiagnosisResponse;
  stageTimings?: StageTimings;
}
