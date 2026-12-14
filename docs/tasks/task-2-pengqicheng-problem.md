# 任务书 2：题库提交服务与 OpenGauss 底座（彭启诚）

> **致 AI Harness**：在开始写任何代码前，请先读完仓库根目录 `AGENTS.md` 和 `docs/03-api-contract.md`。本任务书中的所有表结构、Redis Key、RabbitMQ 参数和 JSON 字段均已冻结，必须严格遵守。

---

## 1. 基本信息与工作边界

- **负责人**：彭启诚
- **Git 分支**：`feat/problem-pqc`
- **允许修改的目录**：
  - `services/problem-submission/`
  - `deploy/sql/`（维护建表与预置题目）
  - `deploy/docker-compose.infra.yml`（按实际容器调试情况微调参数）
- **禁止修改的文件**：`docs/03-api-contract.md`、其他三人的 `services/*` 目录。

---

## 2. 需要实现的模块与功能

### 2.1 `deploy/docker-compose.infra.yml` 与 OpenGauss 连通性验证（最高优先级）

1. 先本地拉起 `opengauss`、`redis`、`rabbitmq`、`nacos`，验证 `init_opengauss.sql`（含 `SET behavior_compat_options = 'accept_empty_str';` 与原生 `ON DUPLICATE KEY UPDATE NOTHING`）和 `zz_grant_permissions.sh` 是否在容器首次初始化时自动建表、导入 2 个哨兵账号与 5 道题，且 `oj_user` 拥有完整的表和序列读写权限。
2. 验证 Go 程序从宿主机/容器连接 OpenGauss 5.0 的实际驱动兼容性（**重要选型建议**：OpenGauss 5.0 原生默认使用自研 `sha256` 认证，且内核基于 PG 9.2，stock `jackc/pgx/v5` 的 Extended Query 与 `pg_type` 探测易出现兼容问题。首选官方 `database/sql` + `gitcode.com/opengauss/openGauss-connector-go-pq` 或 `github.com/HuaweiCloudDeveloper/gaussdb-go`；若使用标准 `lib/pq`，须依赖底座 Compose 已锁定的 `GS_HOST_AUTH_METHOD=md5` 与 `password_encryption_type = 1`；若执意使用 `pgx/v5`，必须强制设置 `DefaultQueryExecMode = pgx.QueryExecModeSimpleProtocol`），一旦确定最终可靠的 Go 驱动依赖包名和连接参数，第一时间把 `go.mod` 经验同步给负责 `gateway-auth` 的陈宏伟。
3. 核对两类预置账号信息与 `gateway-auth` 启动初始化机制衔接顺畅：
   - `admin` / `Admin@2026`
   - `student1` / `Student@2026`
   *(说明：`init_opengauss.sql` 中使用哨兵值 `__SEED_ON_BOOT__`，避免假哈希坑；陈宏伟的 `gateway-auth` 首次连库时会自动替换为标准 bcrypt 哈希)*

### 2.2 `services/problem-submission`（Go 1.22 + Gin，容器内监听 `SERVICE_PORT=8081`）

1. **配置读取、基础中间件与治理**：
   - 监听端口固定读取 `SERVICE_PORT`（默认 `8081`）；OpenGauss 读取 `OPENGAUSS_HOST/PORT/DB/USER/PASSWORD`，Redis 读取 `REDIS_HOST/PORT/PASSWORD/DB`，RabbitMQ 读取 `RABBITMQ_HOST/PORT/USER/PASSWORD/VHOST`。
   - 从请求头读取 `X-User-Id`、`X-Username`、`X-User-Role`、`X-Request-Id`（所有需用户鉴权的 `/api/v1/*` 路由必须校验 `X-User-Id` 为正整数，缺失或非法返回 HTTP `401` + `code: 40101`）；所有接口返回统一信封 `{ "code": 0, "message": "ok", "data": ..., "request_id": "..." }`。
   - 支持 `DISCOVERY_MODE=nacos|static`：在 `nacos` 模式下把 `NACOS_NAMESPACE` 的 `"public"` 规范化为 `""`，优先使用 `REGISTER_IP`（若非空）注册 `problem-submission`（设置 `LogDir: "/tmp/nacos/log"`、`CacheDir: "/tmp/nacos/cache"`、`NotLoadCacheAtStart: true`）并优雅注销；启动连库/MQ/Nacos 均需内置重试。
   - 对 `/internal/v1/*` 路由添加独立鉴权中间件：校验 `X-Internal-Token == INTERNAL_API_TOKEN`，否则返回 HTTP `403` + `code: 40301`。
   - 暴露 `GET /health`（扁平 JSON，检查 OpenGauss、Redis、RabbitMQ 连通性：仅 Redis 断开返回 `200` `degraded`，OpenGauss 或 RabbitMQ 断开返回 `503` `down`）和 `GET /metrics`（Prometheus 格式：`http_requests_total{method, path, status}`、`http_request_duration_seconds{method, path}`）。

2. **公开题库与提交接口（经网关转发）**：
   - 支持环境变量 `CACHE_ENABLED=true|false`（默认 `true`）。当 `CACHE_ENABLED=false` 时，题库与提交结果查询跳过 Redis 缓存读写直连 OpenGauss（用于架构评估实验一），但 **`Idempotency-Key` 幂等锁依然生效**。
   - `GET /api/v1/problems`：优先读取 Redis `oj:problems:list`（TTL `60s`），未命中查 OpenGauss 并回填缓存。**禁止返回 `test_cases_json`**。
   - `GET /api/v1/problems/:id`：优先读取 Redis `oj:problem:{id}`（TTL `300s`），解析 `sample_cases_json` 为 `samples` 数组返回；**禁止返回隐藏测试用例**。不存在返回 `40401`。
   - `POST /api/v1/problems`：校验 `X-User-Role == "admin"`（否则 `40301`），写入 OpenGauss 后**主动删除 Redis 缓存 `oj:problems:list`**。
   - `POST /api/v1/submissions`：
     - 校验 `language` 必须为 `"python"` 或 `"cpp"`，代码非空且不超过 `JUDGE_MAX_CODE_BYTES`（默认 64KB），题目存在。
     - **幂等性保护**：若请求头携带 `Idempotency-Key`，先执行 Redis `SET NX`（Key: `oj:idem:{user_id}:{key}`，TTL `30s`），若已存在则直接返回 HTTP `409` + `code: 40901`。
     - 向 OpenGauss `submissions` 表插入记录（初始 `status = 'PENDING'`，`total_cases` 为题目隐藏用例总数）。
     - 向 RabbitMQ `oj.judge.exchange`（Routing Key `judge.task`）发布持久化消息（启动时须同时执行 `ExchangeDeclare`、`QueueDeclare` 和 `QueueBind`，参数严格对齐 `docs/03-api-contract.md` 第 7 节：`type="direct"`, `durable=true`, `auto_delete=false`, `arguments=nil`），若发布失败则把记录更新为 `SE` 并返回 `50001`。
     - 成功则立即返回 HTTP `202` + `{ "submission_id": ..., "status": "PENDING" }`。
   - `GET /api/v1/submissions`：支持按可选参数 `problem_id`、`page`、`page_size` 分页查询当前用户（`X-User-Id`）的提交历史（按 `id DESC` 倒序排列），返回结构严格对齐 `docs/03-api-contract.md` 第 5.2 节（含 `problem_title`）。
   - `GET /api/v1/submissions/:id`：**权限校验**：必须校验 `submission.user_id == X-User-Id || X-User-Role == "admin"`，否则返回 `40301`。优先读 Redis `oj:submission:{id}`（仅缓存终态）；未命中查 OpenGauss。若状态为 `AC/WA/TLE/RE/CE/SE`，回填缓存（TTL `120s`）。

3. **内部接口（供 `judge-worker` 与 `ai-agent` 调用）**：
   - `GET /internal/v1/problems/:id/testcases`：返回题目时限、内存限制和完整隐藏 `test_cases` 数组。
   - `GET /internal/v1/submissions/:id/detail`：返回扁平结构完整提交信息（含 `problem_title`、`problem_description`、`input_desc`、`output_desc`、`samples`、`time_limit_ms`、`memory_limit_mb`、`failed_case`），对齐 `docs/03-api-contract.md` 第 6.1 节。
   - `PUT /internal/v1/submissions/:id/status`：
     - **部分更新与零值规则（关键）**：**仅 `status` 字段为必填**，其余字段一律允许省略或传零值（**严禁**对 `time_ms`、`passed_cases`、`total_cases` 等字段加 Go Gin `binding:"required"`，否则 `JUDGING` 与 `CE` 回写必报 400）；当 `"status": "JUDGING"` 时，仅更新 `status = 'JUDGING'` 和 `updated_at`，**绝不能把 `total_cases` 等已有字段覆盖成 `0`**；
     - 当进入终态时，更新结果字段（若 `SE` 未传/`total_cases == 0` 保留数据库已有 `total_cases`），并**回查 OpenGauss 完整 `GET /api/v1/submissions/:id` `data` 对象（含 `user_id`、`code`、`created_at` 等）写入 Redis `oj:submission:{id}`**（或直接删除该缓存 Key）。

---

## 3. 关键工程避坑提醒（务必落实）

1. **RabbitMQ 断线自动重连与参数一致**：
   - 开发和演示期间 RabbitMQ 容器可能会重启，Go 服务启动时要有重试等待逻辑（不能一连不上就 panic 退出），并确保队列和交换机按 `durable: true, auto_delete: false, arguments: nil` 声明，避免和 Python 端产生 `406 PRECONDITION_FAILED`。
2. **缓存穿透与一致性**：
   - 管理员新增题目时清理 `oj:problems:list`；只有到达终态的提交才写入 `oj:submission:{id}`，**绝不能把 `PENDING` 或 `JUDGING` 写进缓存**。
3. **`failed_case_json` 空字符串处理**：
   - 数据库中 `failed_case_json` 默认存 `''`。Go 查询反序列化时务必先判断 `if row.FailedCaseJSON != ""` 再执行 `json.Unmarshal`，否则遇到 `AC` 记录会直接报 `unexpected end of JSON input`；无失败用例时 API 固定返回 `"failed_case": null`。

---

## 4. 必须交付的产物与自测清单

### 4.1 目录内必交文件
- `services/problem-submission/Dockerfile`（多阶段构建，基于 `alpine:3.19`，镜像体积 < 40MB）
- `services/problem-submission/SOURCE_STRUCTURE.md`
- `services/problem-submission/DEFENSE_QA.md`
- 经实际容器启动验证无报错的 `deploy/sql/init_opengauss.sql`

### 4.2 自动化验收命令（AI 必须运行并汇报输出）
1. `cd services/problem-submission && go test ./...`：覆盖幂等防重提交、`test_cases` 隐藏字段防泄露、`/internal/v1/*` 令牌校验、他人提交越权返回 `40301`、`JUDGING` 状态部分更新保留 `total_cases`、空 `failed_case_json` 返回 `null` 以及 `CACHE_ENABLED=false` 旁路逻辑。
2. 容器启动验证：`docker compose -f deploy/docker-compose.infra.yml --env-file .env up -d` 后，用 `gsql` 验证 `oj_user` 能正常读写 `problems` / `submissions` 及序列，5 道题和 2 个用户均已成功初始化。
3. `docker build -t oj-problem-submission:test ./services/problem-submission`。

---

## 5. 拆解执行清单（按先后顺序勾选）

- [ ] **Step 1 基础设施底座先行（优先交接）**：启动 `docker-compose.infra.yml`，验证 `init_opengauss.sql` 建表、5 道题导入与 `oj_user` 权限；验证 Go 连接 OpenGauss 的驱动兼容性并把可用驱动包与参数同步给陈宏伟。
- [ ] **Step 2 公开题库与缓存**：实现 `problem-submission` 的 `/health`、`/metrics`、Nacos 注册，以及题目列表/详情查询与 `CACHE_ENABLED` 控制的 Redis 缓存（确保绝不返回隐藏测试用例）。
- [ ] **Step 3 幂等提交与 MQ 投递**：实现 `POST /api/v1/submissions` 的 `Idempotency-Key` 防重、写库 `PENDING` 及 RabbitMQ `oj.judge.exchange` 持久化投递与查询/越权校验接口。
- [ ] **Step 4 内部接口与终态缓存**：实现供判题机和 AI Agent 调用的 3 个 `/internal/v1/*` 接口（含 `X-Internal-Token` 校验、`JUDGING` 部分更新、终态写缓存）。
- [ ] **Step 5 单测与交付文档**：跑通 `go test ./...` 与 Docker 镜像构建，生成 `SOURCE_STRUCTURE.md` 与 `DEFENSE_QA.md` 并提 PR 合入 `main`。
- [ ] **Step 6 虚拟机与文档交付**：完善 `docs/06-detailed-design.md` 中的数据库与题库模块详细设计章节，并在全员联调通过后组装交付 **VMware 虚拟机**（登录密码统一设为 **`123456`**，内含 IDE、源码、预构建 Docker 镜像缓存、`LLM_MOCK_MODE=true` 离线验证及云端部署文档）。
