# 07 源码结构文档

以下目录图截取自 Git 跟踪文件清单的 `tree` 终端输出，按工程分栏排版。顶层图展示前两级，其他图按工程目录展开。表格说明每个模块的职责，末尾列出读题、提交和 AI 诊断的关键调用路径。

可在仓库根目录运行 `git -c core.quotepath=false ls-files | tree -a --fromfile -L 2 .` 核对顶层结构。将 `ls-files` 换为 `ls-files services/ai-agent` 并移除 `-L 2` 即可查看完整诊断服务。

---

## 1. 仓库顶层目录结构

![仓库顶层目录结构](images/source-structure/01_root_overview.png)

| 路径 | 职责说明 |
| :--- | :--- |
| `services/` | 4 个独立微服务源码目录：`gateway-auth`（Go）、`problem-submission`（Go）、`ai-agent`（Python）、`judge-worker`（Python） |
| `frontend/` | Vue 3 + Vite + Nginx 单页前端工程（静态资源本地打包，无外部 CDN 依赖） |
| `deploy/` | Docker Compose 编排文件、判题节点 Nginx 负载均衡、Prometheus 采集配置、Locust 压测脚本及 OpenGauss 初始化 SQL |
| `docs/` | 需求分析、架构设计、接口契约、体系结构评估、Docker 部署、详细设计、源码结构与云端部署文档及配套截图 |
| `.env.example` | 全栈环境变量模板（数据库连接、队列、Nacos、JWT、限流阈值、LLM 与双机部署参数） |
| `.gitattributes` / `.gitignore` | Git 换行符规范及 `.env`、`node_modules`、构建产物排除规则 |
| `README.md` | 项目总览、核心特性、快速启动命令、自动化测试汇总与文档索引 |

---

## 2. Go 微服务源码结构

![Go 微服务源码目录树](images/source-structure/02_go_services.png)

### 2.1 `services/gateway-auth`（Go 1.22 + Gin，端口 `8080`）

| 目录 / 文件 | 职责说明 |
| :--- | :--- |
| `cmd/server/main.go` | 服务启动入口：重试连接 OpenGauss / Redis / Nacos、替换预置账号初始占位密码、注册实例并处理优雅退出 |
| `internal/auth/jwt.go` | HS256 JWT 签发与验签（自定义 Claims，`sub` 为 `int64`） |
| `internal/config/config.go` | 读取环境变量并规范化 Nacos `public` 命名空间为 `""` |
| `internal/discovery/discovery.go` | Nacos v2 gRPC 服务注册与发现，支持 `DISCOVERY_MODE=static` 静态直连回退 |
| `internal/handler/auth_handler.go` | `/api/v1/auth/register`、`login`、`me` 接口实现（bcrypt 哈希与参数校验） |
| `internal/handler/health_handler.go` | `/health` 扁平 JSON 健康检查（区分 `ok` / `degraded` / `down`） |
| `internal/middleware/metrics.go` | Prometheus `http_requests_total` 与耗时直方图（使用路由模板防基数爆炸） |
| `internal/middleware/ratelimit.go` | 基于 Redis Lua ZSET 的 60s 滑动窗口限流（Redis 不可用时降级至本地内存窗口） |
| `internal/middleware/request_id.go` | 生成与透传全链路 `X-Request-Id` |
| `internal/middleware/security.go` | 清洗外部伪造身份头、拦截 `/internal/*` 公网请求（`40301`）、按路由规则执行 JWT 鉴权 |
| `internal/proxy/proxy.go` | 下游反向代理、独立连接池（`MaxIdleConnsPerHost: 100`）、`TwoStepCircuitBreaker` 熔断器及无缓冲 SSE 透传（`FlushInterval: -1`） |
| `internal/repo/user_repo.go` | OpenGauss `users` 表读写与预置账号 bcrypt 初始化 |
| `internal/response/envelope.go` | 统一 JSON 响应信封与标准业务错误码常量（`40001`~`50302`） |
| `internal/router/router.go` | Gin 引擎与中间件装配顺序定义 |
| `internal/middleware/ratelimit_test.go`、`internal/router/router_test.go` | 单元测试（覆盖鉴权、Header 清洗、限流、熔断、SSE 与健康检查） |
| `Dockerfile` / `go.mod` / `go.sum` | `golang:1.22-alpine -> alpine:3.19` 多阶段构建（非 root 运行）与模块依赖声明 |

### 2.2 `services/problem-submission`（Go 1.22 + Gin，端口 `8081`）

| 目录 / 文件 | 职责说明 |
| :--- | :--- |
| `cmd/server/main.go` | 服务启动入口：装配数据库、Redis、RabbitMQ 发布器与 Gin 路由，启动每分钟扫描、处理超过 5 分钟未更新记录的补偿协程 |
| `internal/api/api.go` | 路由注册、内部令牌校验、统一响应信封与 `X-Request-Id` 处理 |
| `internal/api/problems.go` | 题目列表分页与搜索、题目详情（隐去隐藏用例）、管理员新增/编辑题目、内部取测试用例接口 |
| `internal/api/submissions.go` | 提交代码（返回 `202`）、提交历史/详情查询、判题结果部分更新与终态回写接口 |
| `internal/api/monitor.go` | `/health` 健康检查与 `/metrics` Prometheus 指标暴露 |
| `internal/config/config.go` | 环境变量读取、合法性校验与数据库连接串构造 |
| `internal/discovery/discovery.go` | Nacos 实例注册、失败重试与退出注销 |
| `internal/model/model.go` | 公共/内部数据结构、RabbitMQ 消息体结构与终态判断逻辑 |
| `internal/mq/publisher.go` | 声明交换机/队列、发布判题任务、Publisher Confirms 等待确认与断线重连 |
| `internal/repo/problem.go` | OpenGauss `problems` 表读写，分别查询公开样例和内部测试用例 |
| `internal/repo/submission.go` | `submissions` 表写入、分页查询、联表详情（供 AI Agent 使用）及条件更新 |
| `internal/service/service.go` | Redis 版本号分页缓存、空值占位防穿透、TTL 抖动、`Idempotency-Key` 幂等锁与 MQ 投递编排 |
| `internal/service/singleflight.go` | 热点缓存回源并发合并（防缓存击穿） |
| `internal/**/*_test.go` | 单元测试（使用内存替身与 `httptest`，无需外部中间件） |
| `Dockerfile` / `.dockerignore` / `go.mod` / `go.sum` | 多阶段构建镜像配置（非 root 用户 `oj`）与依赖声明 |

---

## 3. Python 微服务源码结构

![Python 微服务源码目录树](images/source-structure/03_python_services.png)

### 3.1 `services/ai-agent`（Python 3.11 + FastAPI，端口 `8082`）

| 目录 / 文件 | 职责说明 |
| :--- | :--- |
| `app/main.py` | FastAPI 应用工厂 `create_app()`、生命周期管理、`/health`、`/metrics` 与 `GET /api/v1/ai/models` 与 `POST /api/v1/ai/diagnose` 入口 |
| `app/config.py` | 环境变量解析、Nacos 命名空间规范化与协议常量（超时、缓存前缀与 TTL、工具轮次上限） |
| `app/envelope.py` / `app/errors.py` | 统一 JSON 响应信封与全局异常处理器（将 FastAPI 默认 `422` 转为 `400` + `40001`） |
| `app/schemas.py` | `DiagnoseRequest` Pydantic 请求体模型（含 `provider`、`mode: fix/hint` 与多轮 `history` 字段） |
| `app/observability.py` | Prometheus 指标（含 `ai_llm_tokens_total`）与纯 ASGI 中间件（避免破坏 SSE 流式实时性） |
| `app/sse.py` | SSE 事件帧编码（`tool_call`、`tool_result`、`token`、`done`、`error`） |
| `app/nacos.py` / `app/resolver.py` | Nacos HTTP v1 注册/5s 心跳/自动重注册与 `static`/`nacos` 服务发现轮询 |
| `app/clients.py` | 下游 HTTP 客户端（调用 `problem-submission` 详情接口与 `judge-worker` 试运行接口） |
| `app/cache.py` | Redis 诊断结果缓存（`oj:ai:cache:{sha256}`，fail-open 设计） |
| `app/tools.py` | Function Calling 工具定义与执行器（`submission_id` 一致性锁防 Prompt 注入越权，限制 `dry-run` 次数） |
| `app/narrative.py` | 确定性诊断文案生成、LLM 故障规则降级摘要与 `suggested_code` 提取 |
| `app/llm_config.py` | 加载模型提供方配置，轮询 Nacos，解析请求指定的模型并管理客户端 |
| `app/llm.py` | OpenAI 兼容异步流式客户端封装（含无 Key 时的 `UnavailableBackend` 处理） |
| `app/agent.py` | `MockAgent` 与 `LLMAgent` 双路径多轮工具调用编排与流式事件输出 |
| `app/service.py` | 诊断请求编排、前置校验错误映射、缓存键计算与进程内同键并发合并 |
| `scripts/integration_selfcheck.py` | 端到端健康检查、指标、缓存复用与 `50302` 降级语义自检脚本 |
| `tests/*.py` | `pytest` 自动化测试（覆盖校验顺序、缓存、Mock/真实 LLM Agent、工具校验、Nacos、模型热更新与监控） |
| `Dockerfile` / `requirements*.txt` / `pytest.ini` | `python:3.11-slim` 非 root 镜像构建与依赖配置 |

### 3.2 `services/judge-worker`（Python 3.11 + FastAPI + RabbitMQ Consumer，内部端口 `8083`）

| 目录 / 文件 | 职责说明 |
| :--- | :--- |
| `app/main.py` | FastAPI 应用工厂、共享 `Semaphore(JUDGE_CONCURRENCY)`、`/health`、`/metrics` 与 `/internal/v1/judge/dry-run` |
| `app/config.py` | 环境变量解析、RabbitMQ URL 编码、状态与语言枚举常量 |
| `app/envelope.py` / `app/errors.py` | 统一 JSON 响应信封与全局异常处理器 |
| `app/observability.py` | Prometheus 指标（含 `oj_judge_tasks_total{status=...}`）与纯 ASGI 观测中间件 |
| `app/schemas.py` | `DryRunRequest` 试运行请求体校验模型 |
| `app/nacos.py` / `app/clients.py` | Nacos HTTP v1 注册/心跳/发现（`NACOS_DEREGISTER_ON_EXIT` 开关）与题库服务内部客户端 |
| `app/sandbox/comparator.py` | 逐行 `rstrip()` 输出比对、1-based 失败用例构建及报错/输出截断工具 |
| `app/sandbox/runner.py` | 受限沙箱核心：独立临时目录、最小环境变量白名单、编译期与运行期分别配置 `prlimit`、`os.wait4` 测内存与 `os.killpg` 超时终止（SIGKILL） |
| `app/worker/processor.py` | 判题状态机：`JUDGING` -> 拉取隐藏用例 -> 沙箱评测 -> 终态回写与重试 |
| `app/worker/consumer.py` | RabbitMQ 消费者后台线程：`prefetch_count=1` + Manual Ack、临时失败有限重投、断线自动重连 |
| `tests/*.py` | `pytest` 自动化测试（覆盖 `AC/WA/TLE/MLE/RE/CE`、环境变量隔离、截断、MQ 状态机与 Nacos） |
| `Dockerfile` / `requirements*.txt` / `pytest.ini` | `python:3.11-slim` + `g++` + `util-linux(prlimit)` 非 root 镜像构建与依赖配置 |

---

## 4. 前端工程与部署编排目录结构

![前端工程与部署编排目录树](images/source-structure/04_frontend_deploy.png)

### 4.1 `frontend/`（Vue 3 + Vite + Nginx）

| 目录 / 文件 | 职责说明 |
| :--- | :--- |
| `index.html` / `vite.config.js` / `package.json` | SPA 挂载入口、开发代理（`/api -> localhost:8080`）与依赖管理 |
| `nginx.conf` | 静态托管、SPA 回退、Docker 动态 DNS 解析（`resolver 127.0.0.11 valid=5s`）与无缓冲 SSE 代理 |
| `Dockerfile` | `node:20-alpine -> nginx:1.25-alpine` 多阶段构建 |
| `public/data/hot100-*.json` | 内置 Hot 100 题库、题单与题解静态数据 |
| `src/main.js` / `src/router.js` / `src/style.css` / `src/App.vue` | 启动入口、路由表、无外部 CDN 样式表及全局导航/登录容器 |
| `src/api/client.js` | 统一信封请求封装、`Idempotency-Key` 生成与 SSE `ReadableStream` 增量解析 |
| `src/components/*.vue` | 6 个业务组件：AI 诊断抽屉、认证弹窗、批量导题、代码编辑器、新建/编辑题目、提交详情弹窗 |
| `src/views/*.vue` | 4 个页面视图：题库列表（分页/筛选/搜索）、做题与轮询详情、题单视图、提交记录列表 |
| `src/utils/*.js` | 内置题包、题解、Hot 100 状态、Markdown 渲染、测试用例解析与本地待办状态工具 |

### 4.2 `deploy/`（编排、监控、压测与 SQL）

| 路径 | 职责说明 |
| :--- | :--- |
| `docker-compose.infra.yml` | 基础设施编排：OpenGauss 5.0、Redis 7、RabbitMQ 3.13、Nacos 2.3.2 |
| `docker-compose.app.yml` | 核心应用与监控编排：4 个微服务、`frontend`、Prometheus、Grafana |
| `docker-compose.judge-node.yml` | 独立判题计算节点编排：`judge-lb`（Nginx）+ 多副本 `judge-worker` |
| `nginx/judge-lb.conf` | 判题节点内网 `:8083` 的 HTTP 试跑与指标代理。正式判题由各副本直接消费 RabbitMQ 消息 |
| `prometheus/prometheus.yml` / `prometheus.cloud.yml` | 本地单机与双节点云端 Prometheus 抓取配置 |
| `locust/locustfile.py` | 读缓存对比与并发提交压测脚本 |
| `sql/bootstrap_opengauss.sh` | 创建 PG 兼容模式业务库并导入初始化 SQL |
| `sql/init_opengauss.sql` | `users`、`problems`、`submissions` 表结构、索引及初始数据 |
| `sql/zz_grant_permissions.sh` | 向应用账号授予业务库、表与自增序列权限 |

---

## 5. 核心业务调用链速查

- **题库查询**：`frontend` -> `gateway-auth` -> `problem-submission/internal/api/problems.go` -> `service/service.go`（Redis 缓存 + `singleflight.go`）-> `repo/problem.go`（OpenGauss）。
- **异步提交判题**：`frontend` -> `gateway-auth`（JWT + Lua 限流）-> `problem-submission/internal/service/service.go`（幂等锁 + 写库 + `mq/publisher.go` Confirm 入队）-> RabbitMQ `oj.judge.queue` -> `judge-worker/app/worker/consumer.py` -> `processor.py` -> `sandbox/runner.py` -> 内部回写 `PUT /internal/v1/submissions/:id/status`。
- **AI Debug 自动诊断**：`frontend`（`AiDiagnoseDrawer.vue`）-> `gateway-auth`（熔断器 + 无缓冲 SSE 透传）-> `ai-agent/app/main.py`（前置鉴权与归属校验）-> `service.py`（Redis 缓存 / Singleflight）-> `agent.py`（`tools.py` 复用已校验的上下文，按需调用 `judge-worker` 的 `dry-run`）-> SSE 流式回传。
