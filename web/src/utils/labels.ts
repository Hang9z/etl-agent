export type SemanticTone = "neutral" | "success" | "warning" | "danger" | "info" | "accent";

export interface LabelMeta {
  label: string;
  tone: SemanticTone;
  pulse?: boolean;
  desc?: string;
}

export const STATUS_MAP: Record<string, LabelMeta> = {
  // ExecutionRun statuses
  queued: { label: "待执行", tone: "info" },
  running: { label: "运行中", tone: "info", pulse: true },
  succeeded: { label: "已成功", tone: "success" },
  failed: { label: "已失败", tone: "danger" },
  aborted: { label: "硬中断", tone: "danger" },
  rolled_back: { label: "已回滚", tone: "neutral" },

  // Preparation statuses
  pending_approval: { label: "待审批", tone: "warning" },
  approved: { label: "已批准", tone: "success" },
  rejected: { label: "已驳回", tone: "danger" },
  committed: { label: "已签发", tone: "accent" },
  expired: { label: "已过期", tone: "neutral" },

  // ApprovalSlot decisions
  pending: { label: "待处理", tone: "warning" },

  // DesignSession statuses
  interrupted: { label: "待澄清", tone: "warning" },
  gate_failed: { label: "门禁阻断", tone: "danger" },
  ready_to_freeze: { label: "可冻结", tone: "success" },
  frozen: { label: "已冻结", tone: "accent" },

  // Outbox statuses
  dispatched: { label: "已投递", tone: "success" },

  // Policy & Pipeline statuses
  active: { label: "生效中", tone: "success" },
  archived: { label: "已归档", tone: "neutral" },
  draft: { label: "草稿", tone: "neutral" },
};

export const ROLE_MAP: Record<string, { label: string; short: string; desc: string }> = {
  maker: { label: "数据工程师", short: "Maker", desc: "设计编排、门禁校验、冻结版本与发起 Prepare" },
  data_checker: { label: "数据审批人", short: "Checker 1", desc: "复核 Schema 对齐、质量契约与抽样预览" },
  security_checker: { label: "安全审批人", short: "Checker 2", desc: "复核 PII 脱敏、权限风险与安全策略进化" },
  operator: { label: "系统操作员", short: "Operator", desc: "Commit 签发令牌、执行数据面、轮转凭据与受管回滚" },
  auditor: { label: "审计人员", short: "Auditor", desc: "只读核验 Evidence Ledger、公钥验签与运行报告" },
};

export const RISK_MAP: Record<string, { label: string; tone: SemanticTone; outlined?: boolean }> = {
  P0_CRITICAL: { label: "P0 阻断", tone: "danger", outlined: true },
  P1_HIGH: { label: "P1 高风险", tone: "danger" },
  P2_MEDIUM: { label: "P2 中风险", tone: "warning" },
  P3_LOW: { label: "P3 低风险", tone: "success" },
};

export const SENSITIVITY_MAP: Record<string, { label: string; tone: SemanticTone; plain?: boolean }> = {
  L4_RESTRICTED: { label: "L4 绝密", tone: "danger" },
  L3_CONFIDENTIAL: { label: "L3 机密", tone: "warning" },
  L2_INTERNAL: { label: "L2 内部", tone: "neutral" },
  L1_PUBLIC: { label: "L1 公开", tone: "neutral", plain: true },
};

export const POLICY_DECISION_MAP: Record<string, { label: string; tone: SemanticTone }> = {
  deny: { label: "策略阻断", tone: "danger" },
  require_dual_approval: { label: "强制四眼双审", tone: "warning" },
  require_single_approval: { label: "数据单审放行", tone: "info" },
  allow: { label: "低敏直通", tone: "success" },
};

export const POLICY_RULE_MAP: Record<string, string> = {
  PDP_INTEGRITY_OR_GATE_FAILED: "制品完整性或静态门禁未通过",
  PDP_MISSING_ROLLBACK_PLAN: "生产环境缺少可执行回滚方案",
  PDP_PROD_DUAL_CONTROL: "生产环境双控治理要求",
  PDP_HIGH_SENSITIVITY_PII: "包含 L3/L4 高敏 PII 字段",
  PDP_PRIVILEGED_INTENT: "高危特权操作意图",
  PDP_STAGING_DATA_CHECK: "预发环境数据复核要求",
  PDP_DEV_LOW_RISK_ALLOW: "开发环境低敏直通规则",
};

export const GATE_RULE_MAP: Record<string, { title: string; summary: string }> = {
  HOCON_SYNTAX: { title: "HOCON 语法与顶层节", summary: "检查 env / source / sink 结构完整性" },
  SECRET_LEAK_GUARD: { title: "零明文凭据防泄露", summary: "禁止出现明文密码或密钥，必须使用占位符" },
  SQL_SYNTAX_AND_READONLY: { title: "SQL 语法与只读拦截", summary: "拦截 DROP / DELETE / UPDATE / ALTER 等写操作" },
  SCHEMA_ALIGNMENT: { title: "Schema 与类型对齐", summary: "校验源/目标字段存在性与数据类型兼容性" },
  PRIMARY_KEY_DEDUP: { title: "主键去重与增量水位线", summary: "校验 primary_keys、去重策略与 watermark 字段" },
  PII_PROTECTION: { title: "高敏 PII 脱敏防护", summary: "强制 L3/L4 敏感字段配置脱敏或匿名规则" },
  QUALITY_AND_SUPERVISION_CONTRACT: { title: "质量契约与监督预算", summary: "校验异常分流表、拒收率上限与资源预算" },
  SHADOW_TABLE_ISOLATION: { title: "影子表写入隔离", summary: "强制 Sink 写入影子表，禁止直写正式表" },
};

export const ROOT_CAUSE_MAP: Record<string, string> = {
  DATA_QUALITY_BREACH: "数据质量契约超限阻断",
  RESOURCE_BUDGET_BREACH: "运行时资源监督预算超限",
  ENGINE_RUNTIME_ERROR: "数据面引擎执行异常",
};

export const EVENT_TYPE_MAP: Record<string, { label: string; tone: SemanticTone }> = {
  PREPARATION_CREATED: { label: "创建准备单", tone: "info" },
  APPROVAL_RECORDED: { label: "记录审批裁决", tone: "accent" },
  EXECUTION_COMMITTED: { label: "Commit 签发令牌", tone: "accent" },
  EXECUTION_SUCCEEDED: { label: "数据面执行成功", tone: "success" },
  EXECUTION_ABORTED: { label: "监督触发硬中断", tone: "danger" },
  EXECUTION_FAILED: { label: "数据面执行失败", tone: "danger" },
  EXECUTION_CANCELLED: { label: "操作员中止任务", tone: "warning" },
  EXECUTION_ROLLED_BACK: { label: "执行受管回滚", tone: "neutral" },
  POLICY_DENIED: { label: "PDP 策略拦截", tone: "danger" },
  SECURITY_POLICY_EVOLVED: { label: "安全策略升级", tone: "warning" },
  BENCHMARK_RUN_COMPLETED: { label: "完成分层 Benchmark", tone: "info" },
  SECRET_ROTATED: { label: "数据源凭据轮转", tone: "warning" },
  "execution.dispatch": { label: "投递执行调度事件", tone: "info" },
};

export const SOURCE_TYPE_META: Record<
  string,
  { label: string; group: "database" | "file" | "api"; desc: string }
> = {
  mysql: { label: "MySQL", group: "database", desc: "关系型事务库" },
  doris: { label: "Apache Doris", group: "database", desc: "MPP 分析数仓" },
  postgresql: { label: "PostgreSQL", group: "database", desc: "企业级关系库" },
  clickhouse: { label: "ClickHouse", group: "database", desc: "列式 OLAP 引擎" },
  oracle: { label: "Oracle", group: "database", desc: "核心企业数据库" },
  sqlite: { label: "SQLite", group: "database", desc: "轻量本地库" },
  csv: { label: "CSV File", group: "file", desc: "结构化文本表" },
  excel: { label: "Excel (.xlsx)", group: "file", desc: "电子表格文件" },
  json: { label: "JSON File", group: "file", desc: "半结构化 JSON" },
  parquet: { label: "Parquet", group: "file", desc: "列存数据文件" },
  s3: { label: "S3 / MinIO", group: "file", desc: "对象存储桶" },
  rest_api: { label: "REST API", group: "api", desc: "HTTP 接口数据源" },
};

export function getStatusMeta(status: string): LabelMeta {
  return STATUS_MAP[status] || { label: status, tone: "neutral" };
}

export function getRoleMeta(role: string) {
  return ROLE_MAP[role] || { label: role, short: role, desc: "" };
}

export function getRiskMeta(risk: string) {
  return RISK_MAP[risk] || { label: risk, tone: "neutral" as SemanticTone, outlined: false };
}

export function getSensitivityMeta(level: string) {
  return SENSITIVITY_MAP[level] || { label: level, tone: "neutral" as SemanticTone, plain: false };
}

export function getEventMeta(eventType: string) {
  return EVENT_TYPE_MAP[eventType] || { label: eventType, tone: "neutral" as SemanticTone };
}
