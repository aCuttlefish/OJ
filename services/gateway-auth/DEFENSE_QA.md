# `gateway-auth` 现场答辩技术问答准备（陈宏伟）

## 一、核心流程一句话梳理

外部流量经过 Nginx 进入 `gateway-auth`（`:8080`）：先生成 `X-Request-Id` 并记录 Prometheus 指标，再**清洗外部伪造的身份头**、拦截 `/internal/*`，接着按 **`Method + Path` 白名单**做 HS256 JWT 验签并注入可信的 `X-User-Id`/`X-Username`/`X-User-Role`，对提交与诊断接口做 Redis 60 秒窗口限流，最后通过 Nacos 服务发现和 `TwoStepCircuitBreaker` 熔断器将请求反向代理到 `problem-submission` 或 `ai-agent`（SSE 实时透传）。

---

## 二、老师最可能问的 8 个技术问题与答法

### 1. 你们为什么选择 Go 做网关和题库，而用 Python 做 AI Agent 和判题机？
- **答法**：这是一个典型的**异构语言微服务架构**。网关需要处理高并发反向代理、限流、熔断和流式透传，Go 原生 goroutine 与标准库 `httputil.ReverseProxy` 性能高、编译产物单镜像仅 ~25MB，运行时只占二三十 MB 内存，非常适合课程 VMware 虚拟机与 4C8G 云服务器；而 AI Agent 依赖大模型 Tool Calling 生态，判题机依赖系统进程隔离控制，用 Python FastAPI 开发效率最高。各服务之间完全通过标准化 HTTP REST 和 RabbitMQ 通信，互不耦合。

### 2. 网关为什么要把 Nacos 的 `public` 命名空间转成空字符串 `""`？
- **答法**：Nacos 2.x 控制台界面上显示默认命名空间叫 `public`，但它的底层 `namespaceId` 实际是空字符串 `""`。如果直接把 `"public"` 传给 `nacos-sdk-go/v2`，SDK 会去找一个名叫 `public` 的自定义命名空间，导致 Go 服务和 Python 服务互相发现不了。因此我们在 `config.NormalizeNamespace` 里统一把 `"public"` 规范化为 `""`。

### 3. 你们在代理 AI Agent 的 SSE 流式输出时遇到过什么坑？怎么解决的？
- **答法**：两个坑：
  1. Go 的 `httputil.ReverseProxy` 默认会缓冲响应体，导致前端看不到打字机流式效果；我们在代理 `ai-agent` 时显式设置了 `FlushInterval: -1`，并删掉下游请求头里的 `Accept-Encoding`、关闭 `DisableCompression`，避免中间件 gzip 缓冲。
  2. 超时和熔断冲突：常规接口设了 5 秒总请求超时，但 AI 对话流往往持续十几秒，如果设总超时会被掐断；所以我们只对 `ai-agent` 设置 `ResponseHeaderTimeout: 60s`（首字节超时）而不设总请求超时，并使用 `TwoStepCircuitBreaker` 在 `ModifyResponse` 收到响应头时就释放半开探测计数，不阻塞长流。

### 4. 下游某个微服务（如 `problem-submission`）返回 `404` 或 `409` 时，网关会触发熔断吗？
- **答法**：**不会**。`404`（题目不存在）和 `409`（`Idempotency-Key` 重复提交）属于正常的业务校验失败，如果算作熔断失败，用户多点几次提交就把正常服务熔断了。我们在 `ModifyResponse` 里显式判断 `done(resp.StatusCode < 500)`，只有传输层断连、Nacos 无健康实例或下游返回 `>= 500` 时才计入 `gobreaker` 连续失败次数，连续 3 次才打开熔断并返回标准 JSON `50301`。

### 5. 你们的限流和熔断具体怎么防止刷爆判题机和雪崩？
- **答法**：
  - **限流**：在网关层对 `POST /api/v1/submissions` 和 `POST /api/v1/ai/diagnose` 按 `user_id` 做基于 Redis 的 60 秒计数窗口限流（`oj:ratelimit:{user_id}:{route_key}`），超限直接拦在网关返回 `42901`，保护后端 MQ 和大模型配额；万一 Redis 暂时挂了，自动降级为本地内存计数窗口，保证网关本身不报错。
  - **熔断降级**：当 `ai-agent` 宕机或不可达时，网关熔断打开并在 15 秒冷却期内快速失败返回 `50301`，前端展示降级提示，同时主干的看题、代码提交和异步判题链路完全不受影响。

### 6. 怎么防止恶意用户伪造 `X-User-Id` 或绕过网关调内部接口？
- **答法**：两道防线：
  1. 网关在**所有路由**（包括免鉴权的 `GET /api/v1/problems`）进入代理前，先由 `HeaderSanitizer` 中间件无条件删除外部传入的 `X-User-Id`、`X-Username`、`X-User-Role` 和 `X-Internal-Token`，并且免鉴权白名单严格按 `Method + Path` 匹配（防止 `POST /api/v1/problems` 被误放行）；只有 JWT 验签通过后才重新注入可信的 `X-User-*`。
  2. 网关拦截所有 `/internal/*` 路径直接返回 `40301`；同时后端内部接口还要求校验 `X-Internal-Token` 共享密钥，形成纵深防御。

### 7. 注册登录为什么不直接查 `LastInsertId()`，密码怎么存的？
- **答法**：OpenGauss/PostgreSQL 协议的 Go 驱动不支持 MySQL 风格的 `sql.Result.LastInsertId()`，我们在 `user_repo.go` 中使用 `INSERT INTO users (...) VALUES (...) RETURNING id, created_at` 直接拿回自增主键。密码使用 `bcrypt`（cost=10）加盐哈希存储，并在注册接口校验密码长度不超过 72 字节（避免 bcrypt 静默截断）。预置账号在初始化 SQL 中用 `__SEED_ON_BOOT__` 哨兵占位，由 `gateway-auth` 启动时幂等写入真实哈希。

### 8. Go 镜像为什么不直接用 `scratch`，而选 `alpine:3.19`？
- **答法**：`nacos-sdk-go/v2` 在运行时需要向本地 `/tmp/nacos/log` 和 `/tmp/nacos/cache` 目录写入日志与缓存文件，且请求外部或调试需要基础证书。`alpine:3.19` 配合静态编译二进制 `-ldflags="-s -w"` 最终镜像只有二十多 MB，既足够轻量又保证运行稳定、不因为缺少目录或非 root 用户权限问题挂掉。
