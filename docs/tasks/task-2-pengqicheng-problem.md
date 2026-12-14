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

### 2.1 `deploy/docker-compose.infra.yml` 与 OpenGauss 连通性验证（第 1 优先级）

1. 先本地拉起 `opengauss`、`redis`、`rabbitmq`、`nacos`，验证 `init_opengauss.sql` 是否在容器首次初始化时自动建表并导入 `users`（2 个账号）和 `problems`（5 道题）。
2. 验证 Go 程序从宿主机/容器连接 OpenGauss 5.0 的实际驱动兼容性（重点排查 OpenGauss 的 `sha256` 认证方式），一旦确定最终可靠的 Go 驱动依赖包名和连接参数，第一时间把 `go.mod` 经验同步给负责 `gateway-auth` 的陈宏伟。
3. 确保在 `.env.example` 中的预置测试用户密码与 `init_opengauss.sql` 中的 `bcrypt` 哈希完全匹配：
   - `admin` / `Admin@2026`
   - `student1` / `Student@2026`
   *(提示：仓库初始化 SQL 中的 bcrypt 占位哈希需要你在首次联调底座时用标准 bcrypt 工具生成真实有效的 `$2a$10$...` 哈希并替换验证，确保登录直接能过)*

### 2.2 `services/problem-submission`（Go 1.22 + Gin，端口 `8081`）

1. **基础中间件与治理**：
   - 从请求头读取 `X-User-Id`、`X-Username`、`X-User-Role`、`X-Request-Id`；所有接口返回统一信封 `{ "code": 0, "message": "ok", "data": ..., "request_id": "..." }`。
   - 支持 `DISCOVERY_MODE=nacos|static`：在 `nacos` 模式下将 `problem-submission` 注册到 Nacos 并优雅注销。
   - 对 `/internal/v1/*` 路由添加独立鉴权中间件：校验 `X-Internal-Token == INTERNAL_API_TOKEN`，否则返回 HTTP `403` + `code: 40301`。
   - 暴露 `GET /health`（检查 OpenGauss、Redis、RabbitMQ 连通性）和 `GET /metrics`（Prometheus 格式）。

2. **公开题库与提交接口（经网关转发）**：
   - `GET /api/v1/problems`：优先读取 Redis `oj:problems:list`（TTL `60s`），未命中查 OpenGauss 并回填缓存。**禁止返回 `test_cases_json`**。
   - `GET /api/v1/problems/:id`：优先读取 Redis `oj:problem:{id}`（TTL `300s`），解析 `sample_cases_json` 为 `samples` 数组返回；**禁止返回隐藏测试用例**。不存在返回 `40401`。
   - `POST /api/v1/problems`：校验 `X-User-Role == "admin"`（否则 `40301`），写入 OpenGauss 后**主动删除 Redis 缓存 `oj:problems:list`**。
   - `POST /api/v1/submissions`：
     - 校验 `language` 必须为 `"python"` 或 `"cpp"`，代码非空且不超过 `JUDGE_MAX_CODE_BYTES`（默认 64KB），题目存在。
     - **幂等性保护**：若请求头携带 `Idempotency-Key`，先执行 Redis `SET NX`（Key: `oj:idem:{user_id}:{key}`，TTL `30s`），若已存在则直接返回 HTTP `409` + `code: 40901`。
     - 向 OpenGauss `submissions` 表插入记录（初始 `status = 'PENDING'`，`total_cases` 为题目隐藏用例总数）。
     - 向 RabbitMQ `oj.judge.exchange`（Routing Key `judge.task`）发布持久化消息（JSON 格式严格对齐 `docs/03-api-contract.md` 第 7 节），若发布失败则把记录更新为 `SE` 并返回 `50001`。
     - 成功则立即返回 HTTP `202` + `{ "submission_id": ..., "status": "PENDING" }`。
   - `GET /api/v1/submissions`：支持按 `problem_id`、`page`、`page_size` 分页查询当前用户（`X-User-Id`）的提交历史。
   - `GET /api/v1/submissions/:id`：优先读 Redis `oj:submission:{id}`（仅缓存终态）；未命中查 OpenGauss。若状态为 `AC/WA/TLE/RE/CE/SE`，回填缓存（TTL `120s`）。

3. **内部接口（供 `judge-worker` 与 `ai-agent` 调用）**：
   - `GET /internal/v1/problems/:id/testcases`：返回题目时限、内存限制和完整隐藏 `test_cases` 数组。
   - `GET /internal/v1/submissions/:id/detail`：返回完整提交信息及关联的 `problem_title`、`problem_description`、`input_desc`、`output_desc`，供 AI Agent 一次性拿全上下文。
   - `PUT /internal/v1/submissions/:id/status`：接收判题机上报的 `JUDGING` 或终态结果（`status`、`time_ms`、`memory_kb`、`passed_cases`、`total_cases`、`error_output`、`failed_case`），更新 OpenGauss 的 `submissions` 表和 `updated_at`；若进入终态，同步更新/写入 Redis `oj:submission:{id}`。

---

## 3. 关键工程避坑提醒（务必落实）

1. **RabbitMQ 断线自动重连与 Confirm**：
   - 开发和演示期间 RabbitMQ 容器可能会重启，Go 服务启动时要有重试等待逻辑（不能一连不上就 panic 退出），并确保队列和交换机按 `durable: true` 声明。
2. **缓存穿透与一致性**：
   - 新增/更新题目时清理 `oj:problems:list` 和 `oj:problem:{id}`；只有到达终态的提交才写入 `oj:submission:{id}`，**绝不能把 `PENDING` 或 `JUDGING` 写进缓存**，否则前端轮询会一直看到旧状态。
3. **JSON 字段类型**：
   - `init_opengauss.sql` 中 `sample_cases_json`、`test_cases_json`、`failed_case_json` 均定义为 `TEXT`，在 Go 中用 `json.Unmarshal` / `json.Marshal` 转换，避免各驱动对 `JSONB` 类型处理的差异。

---

## 4. 必须交付的产物与自测清单

### 4.1 目录内必交文件
- `services/problem-submission/Dockerfile`（多阶段构建，镜像体积 < 40MB）
- `services/problem-submission/SOURCE_STRUCTURE.md`
- `services/problem-submission/DEFENSE_QA.md`
- 更新并验证可无报错执行的 `deploy/sql/init_opengauss.sql`

### 4.2 自动化验收命令（AI 必须运行并汇报输出）
1. `cd services/problem-submission && go test ./...`：覆盖幂等防重提交、`test_cases` 隐藏字段防泄露、`/internal/v1/*` 令牌校验、状态更新后终态缓存逻辑。
2. 容器启动验证：`docker compose -f deploy/docker-compose.infra.yml --env-file .env up -d` 后，用 `gsql` 或测试脚本验证 OpenGauss 中 5 道题和 2 个用户均已成功初始化，且 `student1` 密码验证通过。
3. `docker build -t oj-problem-submission:test ./services/problem-submission`。

---

## 5. 拆解执行清单（按先后顺序勾选）

- [ ] **Step 1 基础设施底座先行（优先交接）**：启动 `docker-compose.infra.yml`，验证 `init_opengauss.sql` 建表与 5 道题导入；验证 Go 连接 OpenGauss 的驱动兼容性，并把 `admin` / `student1` 真实 bcrypt 哈希更新进 SQL 后同步给陈宏伟。
- [ ] **Step 2 公开题库与缓存**：实现 `problem-submission` 的 `/health`、`/metrics`、Nacos 注册，以及题目列表/详情查询与 Redis 缓存（确保绝不返回隐藏测试用例）。
- [ ] **Step 3 幂等提交与 MQ 投递**：实现 `POST /api/v1/submissions` 的 `Idempotency-Key` 防重、写库 `PENDING` 及 RabbitMQ `oj.judge.exchange` 持久化投递与查询接口。
- [ ] **Step 4 内部接口与终态缓存**：实现供判题机和 AI Agent 调用的 3 个 `/internal/v1/*` 接口（含 `X-Internal-Token` 校验），并在结果回写至终态时写入 Redis 缓存。
- [ ] **Step 5 单测与交付文档**：跑通 `go test ./...` 与 Docker 镜像构建，生成 `SOURCE_STRUCTURE.md` 与 `DEFENSE_QA.md` 并提 PR 合入 `main`。
- [ ] **Step 6 虚拟机与文档交付**：完成《数据库设计与核心功能详细设计文档》，并在全员联调通过后组装交付 **VMware 虚拟机**（登录密码统一设为 **`123456`**，内含 IDE、源码、预构建 Docker 镜像缓存与云端部署文档）。
