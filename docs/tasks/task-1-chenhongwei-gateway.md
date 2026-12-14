# 任务书 1：API 网关与极简前端（陈宏伟）

> **致 AI Harness**：在开始写任何代码前，请先读完仓库根目录 `AGENTS.md` 和 `docs/03-api-contract.md`。本任务书中的所有端口、Header、错误码和路由均已冻结，必须严格遵守。

---

## 1. 基本信息与工作边界

- **负责人**：陈宏伟（兼组长 / PR 合入把关）
- **Git 分支**：`feat/gateway-chw`
- **允许修改的目录**：
  - `services/gateway-auth/`
  - `frontend/`
  - `docs/01-requirements.md`、`docs/02-architecture.md`（按最终实际实现微调图表或文字）
- **禁止修改的文件**：`docs/03-api-contract.md`、`deploy/sql/*`、其他三人的 `services/*` 目录。

---

## 2. 需要实现的模块与功能

### 2.1 `services/gateway-auth`（Go 1.22 + Gin，端口 `8080`）

1. **统一响应与链路 ID 中间件**：
   - 自动读取或生成 UUID 作为 `X-Request-Id`，所有本地响应必须返回标准 JSON 信封 `{ "code": 0, "message": "ok", "data": ..., "request_id": "..." }`。
   - 记录请求耗时并暴露 `GET /metrics`（Prometheus 格式：`http_requests_total`、`http_request_duration_seconds`）和 `GET /health`。
2. **用户认证模块**（直连 OpenGauss `users` 表）：
   - `POST /api/v1/auth/register`：校验用户名长度、使用 `bcrypt` 加密密码写入 OpenGauss，默认 `role = "user"`；用户名冲突返回 `40901`。
   - `POST /api/v1/auth/login`：校验密码，签发 `HS256` JWT（Claims 必须包含 `sub`、`username`、`role`、`exp`，有效期 24 小时，密钥读 `JWT_SECRET`）。
   - `GET /api/v1/auth/me`：需 JWT，返回当前用户信息。
3. **JWT 鉴权与内部路径隔离中间件**：
   - 对 `/api/v1/auth/register`、`/api/v1/auth/login`、`GET /api/v1/problems`、`GET /api/v1/problems/:id`、`/health`、`/metrics` 放行；其余 `/api/v1/*` 必须校验 `Authorization: Bearer <token>`，失败返回 HTTP `401` + `code: 40101`。
   - 校验通过后，覆盖并注入下游请求头：`X-User-Id`、`X-Username`、`X-User-Role`、`X-Request-Id`。
   - **安全隔离**：任何从外部打向 `/internal/*` 的请求直接拒绝，返回 HTTP `403` + `code: 40301`。
4. **限流中间件（基于 Redis 计数/令牌桶）**：
   - 对 `POST /api/v1/submissions` 与 `POST /api/v1/ai/diagnose` 按 `user_id` 限流（例如每分钟 20 次提交、每分钟 10 次 AI 诊断，Redis Key 用 `oj:ratelimit:{user_id}:{route_key}`），超限返回 HTTP `429` + `code: 42901`；若 Redis 暂时不可达可优雅降级为本地内存限流或放行并记日志。
5. **Nacos 服务发现 + 动态反向代理 + 熔断器**：
   - 支持 `DISCOVERY_MODE=nacos|static`：
     - `nacos` 模式：将 `gateway-auth` 注册到 Nacos，并订阅 `problem-submission` 与 `ai-agent` 的健康实例列表，轮询负载均衡；
     - `static` 模式：直接使用 `PROBLEM_SERVICE_URL`、`AI_AGENT_SERVICE_URL`。
   - **路由规则**：
     - `/api/v1/problems*`、`/api/v1/submissions*` -> `problem-submission`
     - `/api/v1/ai/*` -> `ai-agent`
   - **熔断器（使用 `github.com/sony/gobreaker`）**：
     - 分别为 `problem-submission` 和 `ai-agent` 维护熔断器；当 `ai-agent` 连续失败 3 次（或不可达/超时）触发熔断打开（Open），后续请求直接快速返回 HTTP `503` + `code: 50301` 友好降级 JSON，不阻塞主干。

### 2.2 `frontend`（Vue 3 + Vite + Nginx，精简 3 页面）

> 界面克制极简、干净清晰即可，**不要做复杂后台和花哨动画**，重点把“架构演示链路”直观展示出来：
1. **登录/注册弹窗或页**（提供一键填入预置账号 `student1` / `Student@2026` 和 `admin` / `Admin@2026` 的快捷按钮，方便答辩现场快速登录）。
2. **页面 1：题目列表页**：调用 `GET /api/v1/problems`，展示 ID、标题、难度、时间/内存限制。
3. **页面 2：做题与提交状态页**：
   - 左侧展示题干、输入输出说明、样例；
   - 右侧提供语言选择（`python` / `cpp`）、代码编辑框（可用轻量 `<textarea>` 或 CodeMirror，保持打包轻快）、提交按钮（自动携带随机 `Idempotency-Key`）；
   - 提交后自动每秒轮询 `GET /api/v1/submissions/:id`，用醒目标签展示 `PENDING -> JUDGING -> AC/WA/TLE/RE/CE`，并显示耗时、通过用例数和失败用例详情。
4. **页面 3 / 侧边栏：AI Debug Agent 流式诊断面板**：
   - 在提交非 `AC` 状态后出现“AI Debug 诊断”按钮；
   - 使用 `fetch` 读取 `POST /api/v1/ai/diagnose` 的 SSE 流，**分别渲染 `tool_call` / `tool_result` 工具调用步骤卡片**和逐字流式输出的 `token` 分析正文（这点在答辩和录屏时非常直观！）。
5. **Nginx 配置（`frontend/nginx.conf`）**：
   - 静态托管 `dist/`，将 `/api/` 反向代理到 `http://gateway-auth:8080`，并且针对 `/api/v1/ai/diagnose` 关闭 `proxy_buffering off;`、关闭 `gzip` 并调长 `proxy_read_timeout 120s;`。

---

## 3. 关键工程避坑提醒（务必落实）

1. **Go `httputil.ReverseProxy` 代理 SSE 必须立即 Flush**：
   - 在代理 `ai-agent` 的 `ReverseProxy` 上必须显式设置 `FlushInterval: -1`，否则浏览器收不到实时逐字流，会等 AI 全部生成完才一起弹出。
2. **OpenGauss 驱动兼容**：
   - 连接 OpenGauss `users` 表时，与彭启诚对齐同一款经实测可用的 Go 驱动（建议统一测试 `pgx/v5` 或 `opengauss-connector-go-pq`），不要自己硬猜驱动。
3. **Nacos 优雅下线**：
   - 监听 `SIGINT`/`SIGTERM`，退出前调用 Nacos 注销实例，避免下线后网关把流量打到死实例。

---

## 4. 必须交付的产物与自测清单

### 4.1 目录内必交文件
- `services/gateway-auth/Dockerfile`（多阶段构建，镜像体积 < 40MB，内含 `/health`）
- `services/gateway-auth/SOURCE_STRUCTURE.md`
- `services/gateway-auth/DEFENSE_QA.md`
- `frontend/Dockerfile`（`node:20-alpine` 构建 -> `nginx:1.25-alpine`）
- `frontend/SOURCE_STRUCTURE.md`

### 4.2 自动化验收命令（AI 必须运行并汇报输出）
1. `cd services/gateway-auth && go test ./...`：必须覆盖 JWT 签发验签、`/internal/*` 拦截返回 `40301`、限流触发 `42901`、下游故障触发 `gobreaker` 熔断返回 `50301`。
2. `cd frontend && npm run build`：零报错打包出 `dist/`。
3. Docker 构建验证：`docker build -t oj-gateway-auth:test ./services/gateway-auth` 与 `docker build -t oj-frontend:test ./frontend`。

---

## 5. 拆解执行清单（按先后顺序勾选）

- [ ] **Step 1 仓库与底座对齐**：拉取 `main` 并切出 `feat/gateway-chw`，与彭启诚对齐 OpenGauss 的 Go 驱动依赖包与连接参数。
- [ ] **Step 2 认证与基础中间件**：实现 `gateway-auth` 的 `/health`、`/metrics`、`X-Request-Id`、`users` 表注册/登录与 JWT 签发校验，以及 `/internal/*` 拦截。
- [ ] **Step 3 网关治理能力**：接入 Nacos 服务发现（同时支持 `static` 模式）、Redis 令牌桶限流、`gobreaker` 熔断降级，以及 `FlushInterval: -1` 的 SSE 代理。
- [ ] **Step 4 极简前端与 Nginx**：完成 3 个页面（登录与题库列表、做题与状态轮询、AI Debug 流式面板）和 `nginx.conf` 代理配置。
- [ ] **Step 5 单测与交付文档**：跑通 `go test ./...`、`npm run build` 和 Docker 镜像构建，补齐 `SOURCE_STRUCTURE.md` 与 `DEFENSE_QA.md` 并提 PR。
- [ ] **Step 6 组长收尾交付**：审阅合入全员 PR、主持本地 Compose 全链路联调、整理《需求分析文档》《架构设计文档》与最终 **20 分钟答辩 PPT**（按课程要求发至 `ronbit@163.com`）。
