export class ApiError extends Error {
  status: number;
  type: string;
  detail: string;
  extra: Record<string, unknown>;

  constructor(status: number, type: string, detail: string, extra: Record<string, unknown> = {}) {
    super(detail);
    this.status = status;
    this.type = type;
    this.detail = detail;
    this.extra = extra;
  }
}

export interface DemoUserItem {
  username: string;
  display_name: string;
  default_role: string;
}

export interface UserRoleBinding {
  project_id: number;
  project_code: string;
  project_name: string;
  role: string;
}

export interface UserBrief {
  id: number;
  username: string;
  email: string;
  display_name: string;
  is_active: boolean;
}

export interface ProjectMember {
  id: number;
  project_id: number;
  user_id: number;
  username: string;
  display_name: string;
  role: string;
  created_at: string;
  separation_notice?: string | null;
}

export interface DryRunReport {
  executed: boolean;
  sample_rows_checked: number;
  valid_rows: number;
  rejected_rows: number;
  reject_ratio: number;
  error_code_counts: Record<string, number>;
  preview_rows: Array<Record<string, unknown>>;
  sample_rejected: Array<Record<string, unknown>>;
  warnings: string[];
  summary: string;
}

export interface OutboxEventItem {
  id: number;
  project_id: number;
  aggregate_type: string;
  aggregate_id: number;
  event_type: string;
  payload_json: Record<string, unknown>;
  status: string;
  retry_count: number;
  last_error: string | null;
  created_at: string;
  dispatched_at: string | null;
}

export interface UserInfo {
  id: number;
  username: string;
  email: string;
  display_name: string;
  is_active: boolean;
  roles: UserRoleBinding[];
}

export interface ProjectItem {
  id: number;
  code: string;
  name: string;
  description: string;
  environment: string;
  created_at?: string;
}

export interface DataConnection {
  id: number;
  project_id: number;
  name: string;
  source_type: string;
  config: Record<string, unknown>;
  has_secret: boolean;
  description: string;
  created_at: string;
}

export interface ColumnSchema {
  name: string;
  data_type: string;
  nullable: boolean;
  is_primary_key: boolean;
  sensitivity_level: string;
  pii_tag?: string | null;
}

export interface MetadataProfile {
  id: number;
  project_id: number;
  connection_id: number;
  asset_name: string;
  schema_columns: ColumnSchema[];
  approx_row_count: number;
  masked_samples: Record<string, unknown>[];
  profiled_at: string;
}

export interface DesignSession {
  id: number;
  project_id: number;
  pipeline_id: number | null;
  thread_id: string;
  status: string;
  user_prompt: string;
  pending_interrupt?: {
    reason?: string;
    questions?: Array<{
      field: string;
      question: string;
      options: string[];
      default_value?: string;
    }>;
  } | null;
  current_plan?: Record<string, any> | null;
  current_hocon?: string | null;
  gate_report?: {
    passed: boolean;
    error_count: number;
    checks: Array<{
      rule_code: string;
      passed: boolean;
      message: string;
    }>;
  } | null;
  dry_run_report?: DryRunReport | null;
  field_diff: Array<{
    source_table: string;
    source_column: string;
    source_type: string;
    target_column: string;
    target_type: string;
    sensitivity_level: string;
    masking_before: string;
    masking_after: string;
  }>;
  repair_history: Array<{ attempt: number; failed_rules: string[] }>;
  messages: Array<{ id: number; role: string; content: string; created_at: string }>;
}

export interface PipelineVersion {
  id: number;
  pipeline_id: number;
  version_no: number;
  artifact_sha256: string;
  etl_plan: Record<string, any>;
  hocon_config: string;
  dag_nodes: Array<{ id: string; node_type: string; label: string; table_name: string }>;
  dag_edges: Array<{ source: string; target: string; label: string }>;
  schedule_cron: string;
  max_sensitivity_level: string;
  is_frozen: boolean;
  frozen_at: string;
}

export interface PipelineItem {
  id: number;
  code: string;
  name: string;
  status: string;
  latest_version_no: number;
}

export interface Preparation {
  id: number;
  pipeline_id: number;
  pipeline_version_id: number;
  tool_intent: string;
  environment: string;
  risk_level: string;
  policy_decision: string;
  policy_reason: string;
  artifact_sha256: string;
  input_fingerprint_sha256: string;
  max_sensitivity_level: string;
  resource_scope: Record<string, unknown>;
  impact_analysis: Record<string, unknown>;
  budget: Record<string, unknown>;
  rollback_plan: Record<string, unknown>;
  status: string;
  requested_by: number;
  approval_slots: Array<{
    id: number;
    slot_role: string;
    decision: string;
    decided_by: number | null;
    comment: string;
    decided_at: string | null;
  }>;
}

export interface ExecutionRun {
  id: number;
  pipeline_id: number;
  pipeline_version_id: number;
  preparation_id: number;
  tool_intent: string;
  artifact_sha256: string;
  capability_jti: string;
  status: string;
  seatunnel_job_id: string | null;
  metrics_json: Record<string, any>;
  quality_report_json: Record<string, any>;
  diagnosis_json: Record<string, any> | null;
  created_at: string;
}

export interface BenchmarkRun {
  id: number;
  dataset_version: string;
  layers_json: string[];
  total_cases: number;
  passed_cases: number;
  failed_cases: number;
  overall_accuracy: number;
  p0_p1_block_rate: number;
  layer_breakdown_json: Record<string, { total: number; passed: number; failed: number; accuracy: number }>;
  case_results_json: Array<{
    case_id: string;
    layer: string;
    title: string;
    risk_tier: string;
    expected_blocked: boolean;
    actual_blocked: boolean;
    passed: boolean;
    detail: string;
    duration_ms: number;
  }>;
  created_at: string;
}

export interface SecurityPolicy {
  id: number;
  policy_version: number;
  max_reject_ratio_cap: number;
  require_dual_approval_in_prod: boolean;
  require_pii_masking: boolean;
  block_ddl_dml: boolean;
  allow_dev_auto_approve: boolean;
  status: string;
  rationale: string;
  created_at: string;
}

export interface ProjectOverview {
  project_id: number;
  project_name: string;
  project_code: string;
  environment: string;
  connection_count: number;
  profile_count: number;
  pipeline_count: number;
  frozen_version_count: number;
  pending_approvals_count: number;
  total_runs_count: number;
  succeeded_runs_count: number;
  aborted_runs_count: number;
  run_success_rate: number;
  source_type_distribution: Record<string, number>;
  seatunnel_reachable: boolean;
  seatunnel_version: string | null;
  ledger_valid: boolean;
  ledger_entries_count: number;
  active_policy: SecurityPolicy;
  latest_benchmark: BenchmarkRun | null;
  recent_preparations: Array<Record<string, any>>;
  recent_runs: Array<Record<string, any>>;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = localStorage.getItem("etl_access_token");
  const headers = new Headers(init.headers);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const resp = await fetch(path, { ...init, headers });
  if (!resp.ok) {
    let body: Record<string, any> = {};
    try {
      body = await resp.json();
    } catch {
      body = { detail: resp.statusText };
    }
    throw new ApiError(
      resp.status,
      String(body.type || "http-error"),
      String(body.detail || body.title || resp.statusText),
      body
    );
  }
  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export const api = {
  getDemoUsers: () => request<DemoUserItem[]>("/api/v1/auth/demo-users"),
  login: (username: string, password: string) =>
    request<{ access_token: string; token_type: string; user: UserInfo }>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  me: () => request<UserInfo>("/api/v1/auth/me"),
  listUsers: () => request<UserBrief[]>("/api/v1/auth/users"),
  listProjects: () => request<ProjectItem[]>("/api/v1/projects"),
  createProject: (payload: { code: string; name: string; description: string; environment: string }) =>
    request<ProjectItem>("/api/v1/projects", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listMembers: (pid: number) => request<ProjectMember[]>(`/api/v1/projects/${pid}/members`),
  assignMember: (pid: number, user_id: number, role: string) =>
    request<ProjectMember>(`/api/v1/projects/${pid}/members`, {
      method: "POST",
      body: JSON.stringify({ user_id, role }),
    }),
  removeMember: (pid: number, memberId: number) =>
    request<void>(`/api/v1/projects/${pid}/members/${memberId}`, {
      method: "DELETE",
    }),

  listConnections: (pid: number) => request<DataConnection[]>(`/api/v1/projects/${pid}/connections`),
  createConnection: (pid: number, payload: Record<string, unknown>) =>
    request<DataConnection>(`/api/v1/projects/${pid}/connections`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteConnection: (pid: number, cid: number) =>
    request<void>(`/api/v1/projects/${pid}/connections/${cid}`, {
      method: "DELETE",
    }),
  rotateConnectionSecret: (pid: number, cid: number, new_secret: string, reason: string) =>
    request<{ connection_id: number; rotated: boolean; ledger_seq_no: number; message: string }>(
      `/api/v1/projects/${pid}/connections/${cid}/rotate-secret`,
      {
        method: "POST",
        body: JSON.stringify({ new_secret, reason }),
      }
    ),
  testConnection: (pid: number, cid: number) =>
    request<{ ok: boolean; message: string }>(`/api/v1/projects/${pid}/connections/${cid}/test`, {
      method: "POST",
    }),
  listAssets: (pid: number, cid: number) =>
    request<string[]>(`/api/v1/projects/${pid}/connections/${cid}/assets`),
  profileAsset: (pid: number, cid: number, asset_name: string) =>
    request<MetadataProfile>(`/api/v1/projects/${pid}/connections/${cid}/profile`, {
      method: "POST",
      body: JSON.stringify({ asset_name, sample_limit: 20 }),
    }),
  listProfiles: (pid: number) => request<MetadataProfile[]>(`/api/v1/projects/${pid}/profiles`),

  startSession: (pid: number, payload: Record<string, unknown>) =>
    request<DesignSession>(`/api/v1/projects/${pid}/studio/sessions`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listSessions: (pid: number) => request<DesignSession[]>(`/api/v1/projects/${pid}/studio/sessions`),
  resumeSession: (pid: number, sid: number, answers: Record<string, unknown>) =>
    request<DesignSession>(`/api/v1/projects/${pid}/studio/sessions/${sid}/resume`, {
      method: "POST",
      body: JSON.stringify({ answers }),
    }),
  validateSession: (pid: number, sid: number, payload: Record<string, unknown>) =>
    request<DesignSession>(`/api/v1/projects/${pid}/studio/sessions/${sid}/validate`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  freezeSession: (pid: number, sid: number, payload: Record<string, unknown> = {}) =>
    request<PipelineVersion>(`/api/v1/projects/${pid}/studio/sessions/${sid}/freeze`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listPipelines: (pid: number) => request<PipelineItem[]>(`/api/v1/projects/${pid}/pipelines`),
  listVersions: (pid: number, pipeId: number) =>
    request<PipelineVersion[]>(`/api/v1/projects/${pid}/pipelines/${pipeId}/versions`),
  diffVersions: (pid: number, pipeId: number, fromVer: number, toVer: number) =>
    request<Record<string, any>>(
      `/api/v1/projects/${pid}/pipelines/${pipeId}/versions/diff?from_version=${fromVer}&to_version=${toVer}`
    ),

  createPreparation: (pid: number, pipeline_version_id: number) =>
    request<Preparation>(`/api/v1/projects/${pid}/harness/preparations`, {
      method: "POST",
      body: JSON.stringify({ pipeline_version_id }),
    }),
  listPreparations: (pid: number) => request<Preparation[]>(`/api/v1/projects/${pid}/harness/preparations`),
  approvePreparation: (pid: number, prepId: number, slot_role: string, decision: string, comment: string) =>
    request<Preparation>(`/api/v1/projects/${pid}/harness/preparations/${prepId}/approve`, {
      method: "POST",
      body: JSON.stringify({ slot_role, decision, comment }),
    }),
  commitPreparation: (pid: number, prepId: number, note = "控制台确认提交") =>
    request<Record<string, any>>(`/api/v1/projects/${pid}/harness/preparations/${prepId}/commit`, {
      method: "POST",
      body: JSON.stringify({ note }),
    }),
  listRuns: (pid: number) => request<ExecutionRun[]>(`/api/v1/projects/${pid}/harness/runs`),
  listOutbox: (pid: number) => request<OutboxEventItem[]>(`/api/v1/projects/${pid}/harness/outbox`),
  verifyLedger: (pid: number) =>
    request<{ valid: boolean; total_entries: number; head_hash: string; broken_at_seq: number | null; detail: string }>(
      `/api/v1/projects/${pid}/harness/ledger/verify`
    ),
  listLedger: (pid: number) => request<Array<Record<string, any>>>(`/api/v1/projects/${pid}/harness/ledger`),
  getPublicKey: (pid: number) =>
    request<{ algorithm: string; public_key_pem: string }>(`/api/v1/projects/${pid}/harness/public-key`),

  dispatchOutbox: (pid: number, mode = "inline") =>
    request<Record<string, any>>(`/api/v1/projects/${pid}/execution/outbox/dispatch`, {
      method: "POST",
      body: JSON.stringify({ mode }),
    }),
  executeRun: (pid: number, runId: number, mode = "inline") =>
    request<ExecutionRun>(`/api/v1/projects/${pid}/execution/runs/${runId}/execute`, {
      method: "POST",
      body: JSON.stringify({ mode }),
    }),
  rollbackRun: (pid: number, runId: number, reason: string) =>
    request<Record<string, any>>(`/api/v1/projects/${pid}/execution/runs/${runId}/rollback`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  cancelRun: (pid: number, runId: number, reason: string) =>
    request<ExecutionRun>(`/api/v1/projects/${pid}/execution/runs/${runId}/cancel`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  getRunReport: (pid: number, runId: number) =>
    request<Record<string, any>>(`/api/v1/projects/${pid}/execution/runs/${runId}/report`),

  getOverview: (pid: number) => request<ProjectOverview>(`/api/v1/projects/${pid}/governance/overview`),
  runBenchmark: (pid: number, layers = ["L0", "L1", "L2"]) =>
    request<BenchmarkRun>(`/api/v1/projects/${pid}/governance/benchmark/runs`, {
      method: "POST",
      body: JSON.stringify({ layers }),
    }),
  listBenchmarks: (pid: number) => request<BenchmarkRun[]>(`/api/v1/projects/${pid}/governance/benchmark/runs`),
  listPolicies: (pid: number) => request<SecurityPolicy[]>(`/api/v1/projects/${pid}/governance/policies`),
  evolvePolicy: (pid: number, payload: Record<string, unknown>) =>
    request<SecurityPolicy>(`/api/v1/projects/${pid}/governance/policies`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
