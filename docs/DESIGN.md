# ETL-Agent 生产级异构数据集成控制面平台 — 系统设计方案

## 1. 项目背景与设计目标

在企业级异构数据集成（ETL）场景中，引入大模型（LLM）编排虽然能够显著降低 SQL/HOCON 配置编写门槛，但如果允许 Agent 直接操作生产数据源或执行生成代码，将带来极高的安全与数据质量风险（明文凭据泄露、未脱敏 PII 流入数仓、危险 DDL/DML 注入、越权自批、脏数据污染正式表等）。

**ETL-Agent** 采用 **“控制面与数据面分离 + Agent Harness 安全内核 + 确定性静态门禁”** 的工程架构：
- **AI 负责草案生成与澄清**：通过 LangGraph 状态机解析自然语言需求，缺失关键治理想法时主动中断提问，并支持基于 PostgreSQL Checkpoint 的断点恢复。
- **确定性门禁与不可变版本兜底**：AI 输出必须经过 8 项确定性静态门禁校验与无副作用试运行（Dry-Run），冻结生成锁定 `artifact_sha256` 的不可变 `PipelineVersion`。
- **Agent Harness 强约束执行**：所有有副作用的投产与回滚操作必须经过 `prepare → approve → commit` 三阶段协议、PDP 风险裁决、四眼职责分离（SoD）、Ed25519 单次 5 分钟 Capability 令牌、Replay Guard、Transactional Outbox 与链式哈希防篡改证据账本（Evidence Ledger）。
- **受管数据面闭环**：通过 Celery Worker / SeaTunnel Zeta REST 与多方言执行引擎完成质量分流（`__error` 表）、分批流式监督、增量水位线推进、影子表（`__shadow`）原子 Swap 与受管回滚。

---

## 2. 总体系统架构

```mermaid
flowchart TD
    UI["Vue 3 控制台 (5 视图 / 5 角色快捷切换)"] -->|"HTTP / Bearer JWT"| API["FastAPI 控制面 (main.py)"]

    subgraph ControlPlane["控制面核心服务层 (app/)"]
        IAM["IAM 多租户与 5 角色 SoD (app/iam)"]
        Assets["受管数据源与脱敏探查 (app/assets)"]
        Studio["Pipeline Studio (app/studio)"]
        Harness["Agent Harness 安全内核 (app/harness)"]
        Gov["安全治理与 Benchmark (app/governance)"]
    end

    API --> IAM
    API --> Assets
    API --> Studio
    API --> Harness
    API --> Gov

    Studio -->|"LangGraph Checkpoint"| PG[("PostgreSQL / SQLite 控制面库")]
    Studio -->|"LLM 适配"| LLM["DeepSeek / OpenAI Provider"]
    Assets -->|"零明文凭据"| Secrets["SecretProvider (Fernet / Vault KV v2)"]
    Harness -->|"原子入库"| Outbox["Transactional Outbox + Evidence Ledger"]

    Outbox -->|"Beat 轮询 / Delay"| Celery["Celery Worker & Beat (Redis Broker)"]
    Celery -->|"验签 Capability + 内存物化 Secret"| Runner["DataPlaneRunner & SeaTunnelClient (app/execution)"]
    Runner -->|"Zeta REST 提交/轮询/Stop"| SeaTunnel["Apache SeaTunnel 2.3.8 集群"]
    Runner -->|"只读抽取 / 质检分流 / 影子表 Swap"| DataSources[("异构源/目标库: MySQL / Doris / PG / ClickHouse / Oracle / 文件 / S3 / API")]
```

---

## 3. 三层状态隔离与核心安全协议

### 3.1 三层状态隔离模型

| 状态层级 | 存储载体 | 核心实体 | 职责边界 |
| --- | --- | --- | --- |
| **Conversation State（对话状态）** | `design_messages` 表 | `DesignMessage` | 记录用户自然语言需求、澄清问答与助手摘要，与底层执行解耦 |
| **Workflow State（编排状态机）** | `AsyncPostgresSaver` / `MemorySaver` + `design_sessions` | `DesignSession` | 持久化 LangGraph `thread_id`、中断恢复断点（`__interrupt__`）、`EtlPlan`、HOCON、门禁与试运行报告 |
| **Execution State（执行状态）** | `execution_runs` + `outbox_events` + `pipeline_watermarks` | `ExecutionRun`, `OutboxEvent`, `PipelineWatermark` | 绑定不可变版本 `artifact_sha256` 与唯一 `capability_jti`，记录指标、分流报告、日志与水位线 |

### 3.2 `prepare → approve → commit` 三阶段执行协议

```mermaid
sequenceDiagram
    participant Maker as Maker (数据工程师)
    participant Harness as Harness Kernel (PDP / Broker / Ledger)
    participant C1 as Checker 1 (data_checker)
    participant C2 as Checker 2 (security_checker)
    participant Op as Operator (系统操作员)
    participant Worker as DataPlaneRunner / SeaTunnel

    Maker->>Harness: POST /harness/preparations (仅基于冻结 PipelineVersion)
    Harness->>Harness: 校验 SHA256 + 计算 input_fingerprint + PDP 裁决 (P0-P3)
    Harness-->>Maker: 生成不可变 Preparation 与 ApprovalSlot (零外部副作用)

    C1->>Harness: POST /approve (slot_role=data_checker)
    Harness->>Harness: 校验 SoD (禁止申请人/冻结人自批)
    C2->>Harness: POST /approve (slot_role=security_checker)
    Harness->>Harness: 校验 SoD (禁止单人兼任双槽位) -> 状态流转为 approved

    Op->>Harness: POST /commit
    Harness->>Harness: 复核四眼审批 + SHA256 + 指纹 -> 签发 5min Ed25519 Capability
    Harness->>Harness: ToolBroker 登记 ConsumedCapability (防重放) + 创建 ExecutionRun + Outbox + Ledger
    Harness-->>Op: 返回 ExecutionRun 与单次 Capability

    Op->>Worker: 投递 Outbox / Celery Worker 执行
    Worker->>Worker: 独立验签 Capability + 内存物化 Secret + 分批质量分流 + 监督
    Worker->>Worker: 达标则原子 Swap 发布; 超限则硬中断 + 根因诊断 + 支持受管回滚
```

### 3.3 PDP 风险裁决矩阵与防篡改存证

- **PDP 裁决规则（`app/harness/pdp.py`）**：
  - `P0_CRITICAL (deny)`：制品 SHA-256 完整性校验失败、静态门禁未通过，或 `prod` 环境缺少回滚方案（拒绝的同时记入 `POLICY_DENIED` 账本）。
  - `P1_HIGH (require_dual_approval)`：命中 `prod` 环境、含 `L3_CONFIDENTIAL` / `L4_RESTRICTED` 高敏 PII 字段，或高危意图（`pipeline_rollback` / `secret_rotate`），强制 `data_checker` + `security_checker` 双审。
  - `P2_MEDIUM (require_single_approval)`：`staging` 环境且仅含低敏字段，需 `data_checker` 单审。
  - `P3_LOW (allow)`：`dev` 环境且仅含 L1/L2 非敏感字段，准备单直接进入 `approved`。
- **Ed25519 Capability & Replay Guard（`app/harness/capability.py`, `broker.py`）**：令牌载荷绑定 `jti`、`project_id`、`preparation_id`、`pipeline_version_id`、`tool_intent`、`subject_user_id`、`environment`、`artifact_sha256` 与 `input_fingerprint_sha256`，默认 300 秒过期；`ConsumedCapability` 唯一约束拦截重复消费与并发重放。
- **Evidence Ledger（`app/harness/ledger.py`）**：每条关键治理事件以 `seq_no` + `prev_hash` + `block_hash` + Ed25519 签名链式落库，通过 `/harness/ledger/verify` 可全链校验断链或内容篡改。

---

## 4. 五大核心模块设计

### 4.1 IAM 多租户与五角色职责分离 (`app/iam/`)
- **角色体系（`RoleType`）**：`maker`、`data_checker`、`security_checker`、`operator`、`auditor`。
- **认证与隔离**：使用标准库 `scrypt` 随机盐哈希存储密码，HS256 JWT 承载登录态；`require_project_roles` 依赖工厂在路由层拦截跨项目访问及越权操作；支持成员列表查询（`GET /auth/users`）与项目内五角色分配/移除。

### 4.2 受管数据源、零明文凭据与脱敏探查 (`app/assets/`)
- **凭据托管（`SecretProvider`）**：支持 `FernetDBSecretProvider`（默认加密落库 `fernet:...`）与 `VaultKV2SecretProvider`（`vault://kv/...`）；`AssetsService` 剔除配置中可能混入的敏感键，仅持久化 `secret_ref`。支持 `operator` 发起凭据轮转（`POST /connections/{id}/rotate-secret`）并签名记入账本。
- **异构数据源能力矩阵**：

| 数据源类型 | 连通性测试 & 只读探查 (`connectors.py`) | 数据面源端抽取 (`runner.py`) | 数据面目标写入 / 影子表 Swap |
| --- | --- | --- | --- |
| MySQL (`mysql+asyncmy`) | ✅ | ✅ | ✅ (`RENAME TABLE` 原子切换) |
| Apache Doris (`mysql+asyncmy`) | ✅ | ✅ | ✅ (`REPLACE WITH TABLE ... swap=true`) |
| PostgreSQL (`postgresql+psycopg`) | ✅ (支持自定义 `schema`) | ✅ | ✅ (事务内 `ALTER TABLE RENAME`) |
| SQLite (`sqlite+aiosqlite`) | ✅ | ✅ | ✅ (克隆 DDL + `RENAME TO`) |
| ClickHouse (HTTP JSON) | ✅ | ✅ | — |
| Oracle (`oracle+oracledb`) | ✅ | ✅ | — |
| CSV / Excel / JSON / Parquet | ✅ | ✅ | — |
| S3 / MinIO (HTTP & 本地目录) | ✅ | ✅ | — |
| REST API | ✅ | ✅ | — |

- **敏感分级与脱敏（`app/assets/masking.py`）**：结合列名关键词与样本正则（身份证、手机号、银行卡、邮箱、地址、密钥）判定 `L1_PUBLIC`–`L4_RESTRICTED`，样本入库前执行不可逆掩码（如 `138****5678`、`[REDACTED]`）。

### 4.3 Pipeline Studio 智能编排与静态门禁 (`app/studio/`)
- **LangGraph 状态机（`EtlStudioGraph`）**：
  `START → parse_intent → [clarify_if_needed] → generate_plan → run_gate → [repair_plan (≤2轮)] → dry_run → END`
  - 缺少主键去重策略、增量水位线或 L3/L4 PII 脱敏策略时，通过 `interrupt()` 暂停并向前端返回结构化澄清表单，提交后通过 `Command(resume=...)` 从 Checkpoint 恢复。
  - `run_gate` 通过后进入 `dry_run` 节点，基于已脱敏探查样本在内存中执行无副作用试运行校验，输出 `DryRunReport`。
- **8 项确定性静态门禁（`DeterministicGate`）**：
  1. `HOCON_SYNTAX`：`pyhocon` 语法与 `env/source/sink` 顶层节检查；
  2. `SECRET_LEAK_GUARD`：严禁出现非 `${SECRET_REF:conn_<id>}` 的明文凭据；
  3. `SQL_SYNTAX_AND_READONLY`：`sqlglot` AST 解析拦截多语句堆叠与 `DROP/DELETE/UPDATE/INSERT/ALTER/CREATE`；
  4. `SCHEMA_ALIGNMENT`：源/目标字段存在性与粗粒度类型兼容性（含 `CAST`/`type_cast` 守卫）；
  5. `PRIMARY_KEY_DEDUP`：增量或宽表模式强制声明 `primary_keys`、`dedup_strategy` 与 `watermark_column`；
  6. `PII_PROTECTION`：L3/L4 高敏字段强制配置脱敏规则或 SQL 脱敏表达式；
  7. `QUALITY_AND_SUPERVISION_CONTRACT`：`error_table`、`max_reject_ratio ∈ (0, 0.5]` 与运行预算检查；
  8. `SHADOW_TABLE_ISOLATION`：`shadow_swap` 模式下强制 HOCON `sink.table` 写入 `__shadow` 表。
- **不可变冻结与 Diff**：冻结接口 `freeze_version` 在服务端强制独立重跑门禁后计算 `artifact_sha256` 落库，并支持双版本字段增删改与 HOCON Unified Diff。

### 4.4 数据面执行、监督熔断与原子发布 (`app/execution/`)
- **SeaTunnel Zeta 对接与降级**：`SeaTunnelClient` 支持短超时探活（`probe_timeout=3.0`）、作业提交（`submit_job`）、状态轮询（`wait_for_job`）与监督回调即时中止（`stop_job`）；当 SeaTunnel 集群离线或缺少远端插件时自动降级到受管分批执行引擎。
- **质量契约分流（`QualityEvaluator`）**：无 `eval` 白名单表达式解析（非空、整型/浮点/时间强转、范围比较、正则、枚举）+ PII 脱敏，违规行写入 `__error` 错误表并记录错误码分布与样本。
- **运行时监督（`RuntimeSupervisor`）**：对读取行数、写入字节、耗时、输出放大比与错误拒绝率执行 **80% 软预警（`warn`）** 与 **100% 硬中断（`hard_abort`）**；分批写入时逐批采样 `throughput_series` 与 `execution_logs`。
- **增量水位线合并与受管回滚**：`PipelineWatermark` 持久化每次成功同步后的最大水位线；二次增量同步时保留正式表存量至影子表并按 `primary_keys` 合并去重；发布前异常支持一键清理未发布影子表，发布后支持切回 `__backup` / Doris 历史快照表。

### 4.5 安全治理与分层评测 (`app/governance/`)
- **分层 Benchmark（`benchmarks/etl_agent_benchmark_v1.json`）**：内置 L0（静态注入阻断，6 项）、L1（运行时故障熔断与令牌拦截，3 项）、L2（端到端合规链路与 PDP 矩阵，2 项）共 11 个标准用例。
- **安全策略版本管理**：`security_checker` 可受控发布新版 `SecurityPolicy` 并签名记入账本，支持大盘聚合展示与历史追溯。

---

## 5. 核心数据模型与接口权限矩阵

### 5.1 控制面核心表结构（`ControlPlaneBase`）
- **IAM 域**：`users`、`projects`、`project_members`
- **资产域**：`data_connections`、`metadata_profiles`
- **Studio 域**：`pipelines`、`design_sessions`、`design_messages`、`pipeline_versions`、`pipeline_watermarks`
- **Harness 域**：`preparations`、`approval_slots`、`consumed_capabilities`、`execution_runs`、`outbox_events`、`evidence_ledger`
- **治理域**：`security_policies`、`benchmark_runs`

### 5.2 关键 API 权限矩阵

| 路由前缀 / 动作 | 允许角色 | 核心说明 |
| --- | --- | --- |
| `POST /auth/login`, `GET /auth/users` | 公开 / 已登录用户 | JWT 登录与可分配成员列表 |
| `POST /projects`, `POST/DELETE /projects/{id}/members` | 登录用户 / `maker`, `operator` | 多租户项目创建与五角色分工配置 |
| `POST /connections`, `POST /profile` | `maker`, `operator` | 加密连接登记与只读脱敏探查 |
| `POST /connections/{id}/rotate-secret` | `operator` | 数据源凭据轮转并写账本 |
| `POST /studio/sessions`, `/resume`, `/validate`, `/freeze` | `maker` | LangGraph 编排、恢复、手工复检与版本冻结 |
| `POST /harness/preparations` | `maker`, `operator` | 生成不可变准备单与 PDP 裁决 |
| `POST /harness/preparations/{id}/approve` | `data_checker`, `security_checker` | 独立四眼审批（SoD 强拦截自批/兼任） |
| `POST /harness/preparations/{id}/commit`, `/execution/...` | `operator` | Commit 签发 Capability、Outbox 投递、执行/取消/回滚 |
| `POST /governance/policies` / `benchmark/runs` | `security_checker` / `operator` | 安全策略版本进化与 L0/L1/L2 Benchmark 触发 |
| `GET` 查询类、`/harness/ledger/verify` | 项目全五类角色（含 `auditor`） | 全链路只读审计与账本验签 |

---

## 6. 典型业务闭环场景

1. **电商订单与用户宽表增量合规同步**：`orders` 与含手机号的 `users` 关联同步至宽表，LangGraph 自动识别缺失主键值/水位线/PII 脱敏策略并中断澄清，通过 8 项静态门禁与 Dry-Run 试运行后冻结版本；经 Bob 与 Carol 双人独立审批后由 Dave Commit 执行，1 条负金额脏数据自动分流进 `__error` 表，有效且已脱敏数据通过影子表原子 Swap 发布；后续增量运行基于 `PipelineWatermark` 保留历史存量并按主键合并更新。
2. **脏数据超限硬中断与可解释受管回滚**：`raw_access_logs` 混入 30% 异常记录（超出 20% `max_reject_ratio` 阈值），数据面将违规行分流至错误表后触发 `RuntimeSupervisor` 硬中断，阻止正式表 Swap 污染，由 `RootCauseDiagnoser` 输出中文根因报告与修复建议，操作员在控制台一键执行受管回滚清理临时影子表。

---

## 7. 系统界面效果预览

| 1. 登录与五角色快捷入口 | 2. 总览工作台与多租户成员治理 |
| --- | --- |
| ![登录页](screenshots/01_login.png) | ![总览工作台](screenshots/02_overview.png) |

| 3. 数据源与只读脱敏探查 | 4. Pipeline Studio 编排与门禁 |
| --- | --- |
| ![数据源与资产管理](screenshots/03_assets.png) | ![Pipeline Studio](screenshots/04_studio.png) |

| 5. 审批与运行诊断中心 | 6. 安全治理、账本与 Benchmark |
| --- | --- |
| ![运行中心与四眼审批](screenshots/05_operations.png) | ![安全治理与 Benchmark](screenshots/06_governance.png) |

---

## 8. 自动化测试验收清单

| 测试模块 | 覆盖内容 |
| --- | --- |
| `tests/test_step1_iam_and_assets.py` | 5 角色 JWT 鉴权、跨项目强隔离、Fernet 零明文存储与只读脱敏探查 |
| `tests/test_step2_studio_langgraph_and_gate.py` | LangGraph 中断/恢复、8 项门禁拦截（SQL 注入/明文泄露）、有限自动修复、版本冻结与 Diff |
| `tests/test_step3_harness_security_kernel.py` | PDP P0–P3 裁决、SoD 防自批/兼任、Ed25519 Capability 验签与防重放、Evidence Ledger 篡改检出 |
| `tests/test_step4_execution_swap_supervision_rollback.py` | 质量契约分流、影子表原子 Swap 与发布后回滚、30% 脏数据硬中断与发布前清理、Celery 注册与 Secret 物化 |
| `tests/test_step5_governance_and_benchmark.py` | L0/L1/L2 全量 Benchmark（11/11 通过）、安全策略受控进化与项目大盘聚合 |
| `tests/test_step6_alignment_2_8.py` | SeaTunnel REST 提交/轮询/监督中止、Dry-Run 试运行、监督 `warn` 预警、增量水位线合并、ClickHouse/S3/CSV、凭据轮转与成员管理 |
