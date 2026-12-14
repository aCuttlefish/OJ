# 任务书 1：API 网关与极简前端（陈宏伟）

> **致 AI Harness**：在开始写任何代码前，请先读完仓库根目录 `AGENTS.md`、`docs/03-api-contract.md` 以及只读参考 `deploy/sql/init_opengauss.sql`（了解 `users` 表结构）。本任务书中的所有端口、Header、错误码和路由均已冻结，必须严格遵守。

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

### 2.1 `services/gateway-auth`（Go 1.22 + Gin，容器内监听 `SERVICE_PORT=8080`）

1. **配置读取与启动依赖重试**：
   - 监听端口固定读取 `SERVICE_PORT`（默认 `8080`）；OpenGauss 连接读取 `OPENGAUSS_HOST/PORT/DB/USER/PASSWORD`，Redis 读取 `REDIS_HOST/PORT/PASSWORD/DB`。
   - 启动时对 OpenGauss、Redis、Nacos 必须内置重试等待逻辑，防止 Compose 并行拉起时因底座尚未就绪而直接退出或漏注册。
2. **统一响应与链路 ID 中间件**：
   - 自动读取或生成 UUID 作为 `X-Request-Id`，所有本地响应必须返回标准 JSON 信封 `{ "code": 0, "message": "ok", "data": ..., "request_id": "..." }`。
   - 暴露 `GET /health`（扁平 JSON，Redis 断开返回 `200` `degraded`，OpenGauss 断开返回 `503` `down`）和 `GET /metrics`（Prometheus 格式：`http_requests_total{method, path, status}`、`http_request_duration_seconds{method, path}`）。
3. **用户认证模块 & 启动默认账号初始化**（直连 OpenGauss `users` 表；注意 OpenGauss 写入自增主键须使用 `INSERT INTO users (...) VALUES (...) RETURNING id`，不要用 `LastInsertId()`）：
   - **启动幂等 Seeder**：服务连上 OpenGauss 后，检查 `users` 表中 `password_hash = '__SEED_ON_BOOT__'` 的预置行，自动用标准 `bcrypt`（`cost=10`）写入真实哈希：`admin -> Admin@2026`、`student1 -> Student@2026`。
   - `POST /api/v1/auth/register`：校验 `username` 长度 `3~64` 字符、`password` 长度 `6~72` 字节（注意 `bcrypt` 上限为 72 字节，超长返回 `40001` 而非 `50001`），使用 `bcrypt` 加密密码写入 OpenGauss，默认 `role = "user"`；用户名冲突返回 `40901`。
   - `POST /api/v1/auth/login`：校验密码（用户名或密码错误返回 HTTP `401` + `code: 40101`），签发 `HS256` JWT（使用自定义 Go Struct Claims：`Sub int64`、`Username string`、`Role string`、`Exp int64`，密钥读 `JWT_SECRET`，有效期读 `JWT_EXPIRE_HOURS` 默认 `24`）。
   - `GET /api/v1/auth/me`：需 JWT，返回当前用户信息。
4. **JWT 鉴权、Header 清洗与内部路径隔离中间件**：
   - **全路由 Header 清洗**：在进入下游代理前（包括免鉴权路由），必须先剥离客户端可能伪造的 `X-User-Id`、`X-Username`、`X-User-Role`、`X-Internal-Token`！
   - **严格按 `Method + Path` 匹配放行**：仅放行 `POST /api/v1/auth/register`、`POST /api/v1/auth/login`、`GET /api/v1/problems`、`GET /api/v1/problems/:id`、`GET /health`、`GET /metrics`（切勿误放行 `POST /api/v1/problems`）。其余 `/api/v1/*` 必须校验 `Authorization: Bearer <token>`，失败返回 HTTP `401` + `code: 40101`。
   - 校验通过后注入：`X-User-Id`、`X-Username`、`X-User-Role`、`X-Request-Id`。
   - **安全隔离**：任何从外部打向 `/internal/*` 的请求直接拒绝，返回 HTTP `403` + `code: 40301`。
5. **限流中间件（基于 Redis 60 秒计数窗口）**：
   - 对 `POST /api/v1/submissions` 与 `POST /api/v1/ai/diagnose` 按 `user_id` 限流，上限分别读取环境变量 `RATE_LIMIT_SUBMIT_PER_MIN`（默认 `20`）和 `RATE_LIMIT_AI_PER_MIN`（默认 `10`），Redis Key 用 `oj:ratelimit:{user_id}:{route_key}`，超限返回 HTTP `429` + `code: 42901`；若 Redis 暂时不可达可优雅降级为本地限流或放行并记日志。
6. **Nacos 服务发现 + 动态反向代理 + 熔断器**：
   - 支持 `DISCOVERY_MODE=nacos|static`：
     - `nacos` 模式：把 `NACOS_NAMESPACE` 中的 `"public"` 规范化为 `""`，优先使用 `REGISTER_IP`（若非空）注册 `gateway-auth`（配置 `LogDir: "/tmp/nacos/log"`、`CacheDir: "/tmp/nacos/cache"`、`NotLoadCacheAtStart: true`），订阅 `problem-submission` 与 `ai-agent` 健康实例列表并轮询均衡；
     - `static` 模式：直接使用 `PROBLEM_SERVICE_URL`、`AI_AGENT_SERVICE_URL`。
   - **路由规则**：`/api/v1/problems*`、`/api/v1/submissions*` -> `problem-submission`；`/api/v1/ai/*` -> `ai-agent`。
   - **超时与熔断（使用 `github.com/sony/gobreaker`）**：
     - 对 `problem-submission` 设置 HTTP 请求超时 `5s`；
     - 对 `ai-agent` 的 SSE 代理设置 `Transport.ResponseHeaderTimeout = 60s`、`DisableCompression = true` 并删除下游请求的 `Accept-Encoding` 头，**禁止设置整个请求的 total `Timeout`**（避免长流式输出被强行掐断）；
     - 分别维护熔断器，通过 `ReverseProxy` 的 `ErrorHandler` 与 `ModifyResponse` 把传输异常和 **`>= 500` 状态码**报告给 `gobreaker`（**严禁把 `4xx` 算作熔断失败**；注意 `nacos-sdk-go/v2` 的 `SelectInstances` 在 0 实例时会返回 `error`，需同样计入熔断失败计数）；当传输报错、0 实例错误或 `gobreaker.ErrOpenState` 触发时，**全部统一返回 HTTP `503` + JSON `{"code": 50301, ...}`**（绝不能让默认 `ErrorHandler` 吐出空 `502`），半开恢复窗口建议 `15s`。对于长连接的 SSE `ai-agent` 代理，建议使用 `gobreaker.TwoStepCircuitBreaker`（`done, err := cb.Allow()`），在 `ModifyResponse` 收到响应头或 `ErrorHandler` 报错时立刻调用 `done(status < 500)`，避免 Half-Open 期间锁死其他并发请求。

### 2.2 `frontend`（Vue 3 + Vite + Nginx，精简 3 页面）

> 界面克制极简、干净清晰即可，重点把“架构演示链路”直观展示出来：
1. **登录/注册弹窗或页**（提供一键填入预置账号 `student1` / `Student@2026` 和 `admin` / `Admin@2026` 的快捷按钮，方便答辩现场快速登录）。
2. **页面 1：题目列表页**：调用 `GET /api/v1/problems`，展示 ID、标题、难度、时间/内存限制。
3. **页面 2：做题与提交状态页**：
   - 左侧展示题干、输入输出说明、样例；
   - 右侧提供语言选择（`python` / `cpp`）、代码编辑框、提交按钮（自动携带随机 `Idempotency-Key`）；
   - 提交后自动每秒轮询 `GET /api/v1/submissions/:id`，展示 `PENDING -> JUDGING -> AC/WA/TLE/RE/CE`，以及耗时、通过用例数和失败用例详情（`failed_case` 为 `null` 时隐藏）。
4. **页面 3 / 侧边栏：AI Debug Agent 流式诊断面板**：
   - 在提交非 `AC` 状态后出现“AI Debug 诊断”按钮；
   - 使用 `fetch` 读取 `POST /api/v1/ai/diagnose`：先检查 `!resp.ok` 或非 `text/event-stream` 响应头（例如网关熔断返回 `503` JSON `50301` 或 `401/403/404/429` JSON 错误），直接渲染对应错误或熔断降级提示卡片；若正常建立 `text/event-stream`，**分别渲染 `tool_call` / `tool_result` 工具调用步骤卡片**和逐字流式输出的 `token` 正文（同时兼容命中缓存时可能只有 `token` + `done` 而无 `tool_call` 事件的流，以及遇到 `event: error` 时展示 `50302` 降级提示）。
5. **Nginx 配置（`frontend/nginx.conf`）**：
   - SPA 路由回退：`location / { try_files $uri $uri/ /index.html; }`；
   - API 代理：`location /api/ { proxy_pass http://gateway-auth:8080; ... }`（**末尾不能带斜杠**，避免截断 `/api/` 前缀）；
   - SSE 专优配置：对 `location = /api/v1/ai/diagnose` 块内**必须重复写 `proxy_pass http://gateway-auth:8080;`**（Nginx 不会从 `/api/` 块继承），并关闭 `proxy_buffering off;`、`gzip off;`、设置 `proxy_http_version 1.1;`、`proxy_set_header Connection "";` 与 `proxy_read_timeout 120s;`。

---

## 3. 关键工程避坑提醒（务必落实）

1. **Go `httputil.ReverseProxy` 代理 SSE 必须立即 Flush**：
   - 在代理 `ai-agent` 的 `ReverseProxy` 上必须显式设置 `FlushInterval: -1`，否则浏览器收不到实时逐字流。
2. **OpenGauss 驱动兼容**：
   - 连接 OpenGauss `users` 表时，与彭启诚对齐同一款经实测可用的 Go 驱动，不要自己硬猜驱动。
3. **Nacos 优雅下线**：
   - 监听 `SIGINT`/`SIGTERM`，退出前调用 Nacos 注销实例，避免下线后网关把流量打到死实例。

---

## 4. 必须交付的产物与自测清单

### 4.1 目录内必交文件
- `services/gateway-auth/Dockerfile`（多阶段构建，基于 `alpine:3.19`，镜像体积 < 40MB，内含 `/health`）
- `services/gateway-auth/SOURCE_STRUCTURE.md`
- `services/gateway-auth/DEFENSE_QA.md`
- `frontend/Dockerfile`（`node:20-alpine` 构建 -> `nginx:1.25-alpine`）
- `frontend/SOURCE_STRUCTURE.md`

### 4.2 自动化验收命令（AI 必须运行并汇报输出）
1. `cd services/gateway-auth && go test ./...`：必须覆盖 JWT 签发验签、公开路由伪造 Header 清洗、`POST /api/v1/problems` 必须鉴权、`/internal/*` 拦截返回 `40301`、限流触发 `42901`、`gobreaker` 不因 `4xx` 误熔断且下游 `5xx`/断连触发 `50301`。
2. `cd frontend && npm run build`：零报错打包出 `dist/`。
3. Docker 构建验证：`docker build -t oj-gateway-auth:test ./services/gateway-auth` 与 `docker build -t oj-frontend:test ./frontend`。

---

## 5. 拆解执行清单（按先后顺序勾选）

- [ ] **Step 1 仓库与底座对齐**：拉取 `main` 并切出 `feat/gateway-chw`，与彭启诚对齐 OpenGauss 的 Go 驱动依赖包与连接参数。
- [ ] **Step 2 认证与基础中间件**：实现 `gateway-auth` 的 `/health`、`/metrics`、`X-Request-Id`、启动哨兵账号 bcrypt 初始化、注册/登录/JWT 签发校验，以及 Header 清洗与 `/internal/*` 拦截。
- [ ] **Step 3 网关治理能力**：接入 Nacos 服务发现（含 `"public"`->`""` 与 `static` 模式）、Redis 限流、`gobreaker` 熔断降级，以及 `FlushInterval: -1` 的 SSE 代理。
- [ ] **Step 4 极简前端与 Nginx**：完成 3 个页面（登录与题库列表、做题与状态轮询、AI Debug 流式面板）和 `nginx.conf` 代理配置。
- [ ] **Step 5 单测与交付文档**：跑通 `go test ./...`、`npm run build` 和 Docker 镜像构建，补齐 `SOURCE_STRUCTURE.md` 与 `DEFENSE_QA.md` 并提 PR。
- [ ] **Step 6 组长收尾交付**：审阅合入全员 PR、主持本地 Compose 全链路联调、整理《需求分析文档》《架构设计文档》与最终 **20 分钟答辩 PPT**（按课程要求发至 `ronbit@163.com`）。
