# ETL-Agent 生产级数据集成控制面平台

基于 **FastAPI + LangGraph + Agent Harness 安全内核 + Celery + Apache SeaTunnel Zeta + Vue 3** 构建的生产级异构 ETL 控制面与数据面治理平台。

> 📘 **详细设计文档**：[系统架构与详细设计方案 (docs/DESIGN.md)](docs/DESIGN.md)

## 核心架构与五层能力

1. **多租户 IAM 与五角色职责分离 (`app/iam/`)**
   - JWT 认证、`scrypt` 随机盐密码哈希与项目级多租户强隔离。
   - 五类强制分离角色：`maker`（数据工程师）、`data_checker`（数据审批人）、`security_checker`（安全审批人）、`operator`（系统操作员）、`auditor`（审计人员），支持控制台内新建隔离项目与五角色成员职责配置。
2. **受管数据源接入与零明文元数据探查 (`app/assets/`)**
   - 支持 **MySQL、Apache Doris、PostgreSQL、ClickHouse（HTTP）、Oracle、SQLite、CSV / Excel / JSON / Parquet、S3 / MinIO、REST API**。
   - 凭据托管至 `SecretProvider`（Fernet DB 加密或 HashiCorp Vault KV v2），全链路无明文持久化，支持操作员凭据轮转并签名记账。
   - 只读 Schema 探查、近似行数估算、L1–L4 字段敏感分级（手机号/身份证/邮箱/银行卡/密钥）及样本不可逆掩码脱敏。
3. **Pipeline Studio 智能编排与不可变版本 (`app/studio/`)**
   - 基于 **LangGraph** 构建可中断/恢复（`AsyncPostgresSaver` PostgreSQL 持久化 Checkpoint）的 ETL 编排状态机，本地复用 `deepseek-toolkit` 接入 DeepSeek 模型。
   - 编译生成含 `"${SECRET_REF:conn_<id>}"` 占位的 **SeaTunnel 2.3.8 HOCON** 配置。
   - 8 项确定性静态门禁（`pyhocon` 语法、零明文凭据防泄露、`sqlglot` 只读 SQL AST 校验、Schema 对齐、主键去重、L3/L4 PII 脱敏、质量/监督契约、影子表隔离）+ 最多 2 轮有限自动修复 + 内存脱敏样本 **试运行（Dry-Run）** 预览。
   - 冻结生成不可变 `PipelineVersion`（SHA256 摘要锁定）、支持调度 Cron 配置、HOCON 手工修改复检与结构化/着色 Unified Diff。
4. **Agent Harness 安全执行内核 (`app/harness/`)**
   - **PDP**：根据环境、敏感度、制品完整性与回滚方案输出 `P0–P3` 风险裁决。
   - **`prepare → approve → commit`**：Prepare 阶段推导输入指纹与回滚计划（零外部副作用）；Approve 阶段严格拦截申请人/冻结人自批与单人兼任多槽；Commit 阶段在单事务内原子创建 `ExecutionRun`、`OutboxEvent`、`ConsumedCapability` 与证据账本记录。
   - **Ed25519 单次 Capability & Replay Guard**：5 分钟有效期，防重放唯一 `jti`。
   - **Evidence Ledger**：`seq_no` + `prev_hash` + `block_hash` + Ed25519 签名全链防篡改验证。
5. **数据面执行、质量分流、影子表 Swap 与安全治理 (`app/execution/`, `app/governance/`)**
   - 支持 **SeaTunnel Zeta REST** 作业提交/状态轮询/监督中止（及集群离线时自动降级受管分批引擎），配合 Celery Worker & Beat（Redis Broker）轮询投递 Outbox 并内存物化 Secret。
   - `QualityEvaluator` 按 `QualityContract` 将异常行路由至 `__error` 错误表，有效行写入 `__shadow` 影子表；`RuntimeSupervisor` 提供 80% 软预警与 100% 硬中断，采样分批吞吐曲线与运行日志，超限生成可解释中文根因诊断；达标则执行多方言原子 Swap（Doris / MySQL / PostgreSQL / SQLite），并维护 `PipelineWatermark` 实现二次增量合并保留存量，支持发布前清理影子表或发布后切回历史表的受管回滚。
   - 内置 `benchmarks/etl_agent_benchmark_v1.json`（L0/L1/L2 分层评测集，11 项标准用例）与受控安全策略进化管理。

## 界面效果截图

### 1. 五角色快捷登录与总览工作台
| 登录页（五角色快捷入口） | 总览工作台与多租户成员治理 |
| --- | --- |
| ![登录页](docs/screenshots/01_login.png) | ![总览工作台](docs/screenshots/02_overview.png) |

### 2. 数据源脱敏探查与 Pipeline Studio 编排
| 数据源接入与脱敏探查 | Pipeline Studio 编排、DAG 与版本 Diff |
| --- | --- |
| ![数据源管理](docs/screenshots/03_assets.png) | ![Pipeline Studio](docs/screenshots/04_studio.png) |

### 3. 四眼审批、运行诊断与安全治理评测
| 运行中心、质量分流与可解释诊断 | 安全治理、Evidence Ledger 与 Benchmark |
| --- | --- |
| ![审批与运行中心](docs/screenshots/05_operations.png) | ![安全治理与Benchmark](docs/screenshots/06_governance.png) |

## 快速启动

### 1. 环境准备

```powershell
# 安装后端依赖（Python 3.13 + uv）
uv sync

# 初始化环境配置（如需云端服务器或本地 Docker，参见 infra/SERVER_SETUP.md）
Copy-Item conf\.env.example conf\.env
```

### 2. 初始化演示数据与启动后端 / Celery

```powershell
# 初始化五角色账号与默认项目（默认密码 Demo@123456）
uv run python -m scripts.seed_demo

# 启动 FastAPI 控制面（默认端口 8000）
uv run python main.py

# 启动 Celery Worker & Beat（Linux/生产环境或单测调度）
uv run celery -A app.execution.celery_app worker -B -l info
```

### 3. 启动 Vue 3 前端控制台 (`web/`)

```powershell
Set-Location web
npm install
npm run dev
```

访问 `http://localhost:5173`，可使用五角色快捷登录卡片体验端到端流程（`maker_alice`、`data_checker_bob`、`sec_checker_carol`、`operator_dave`、`auditor_eve`）。

## 自动化测试与代码检查

```powershell
uv run ruff check app scripts tests main.py
uv run pytest -v
Set-Location web; npm run build
```
