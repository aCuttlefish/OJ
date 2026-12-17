# 06 软件详细设计说明书

> 本文档直接对应课程大作业第 7 页（4）“基于所设计软件体系结构的软件详细设计”与第 9 页（2）“设计文档——功能设计”。  
> 外部接口 JSON 细节与消息格式以 [03 冻结接口与消息契约](03-api-contract.md) 为准。

---

## 1. 数据库详细设计（OpenGauss 5.0）

在 `opengauss/opengauss:5.0.0` 上，默认 A 模式会将空串转成 NULL，且镜像拒绝 `accept_empty_str`。首次启动时由镜像创建业务用户，再由 [bootstrap_opengauss.sh](../deploy/sql/bootstrap_opengauss.sh) 在 `postgres` 库中创建兼容模式为 PG 的业务库。脚本读取共享 SQL，跳过这一条不兼容的会话设置，照原样执行建表、索引和预置数据语句。[zz_grant_permissions.sh](../deploy/sql/zz_grant_permissions.sh) 随后向业务账号授权。已有数据卷不会再次初始化或自动切换兼容模式。

两个 Go 服务采用 `database/sql` 配合 `github.com/lib/pq`，容器使用 `GS_HOST_AUTH_METHOD=md5` 与 `password_encryption_type=1`。业务库名由 `OPENGAUSS_DB` 指定。应用从环境读取连接参数。预置用户的密码占位符由网关启动时替换。

### 1.1 实体关系图（E-R Diagram）

```mermaid
erDiagram
    USERS ||--o{ SUBMISSIONS : "submits"
    PROBLEMS ||--o{ SUBMISSIONS : "has"

    USERS {
        BIGSERIAL id PK
        VARCHAR_64 username UK
        VARCHAR_255 password_hash
        VARCHAR_16 role
        TIMESTAMPTZ created_at
    }

    PROBLEMS {
        BIGSERIAL id PK
        VARCHAR_128 title
        VARCHAR_16 difficulty
        TEXT description
        TEXT input_desc
        TEXT output_desc
        TEXT sample_cases_json
        TEXT test_cases_json
        INT time_limit_ms
        INT memory_limit_mb
        TIMESTAMPTZ created_at
    }

    SUBMISSIONS {
        BIGSERIAL id PK
        BIGINT user_id FK
        BIGINT problem_id FK
        VARCHAR_16 language
        TEXT code
        VARCHAR_16 status
        INT time_ms
        INT memory_kb
        INT passed_cases
        INT total_cases
        TEXT error_output
        TEXT failed_case_json
        TIMESTAMPTZ created_at
        TIMESTAMPTZ updated_at
    }
```

### 1.2 数据字典

#### （1）`users` 用户表
| 字段名 | 类型与长度 | 约束与默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `BIGSERIAL` | `PRIMARY KEY` | 自增用户 ID |
| `username` | `VARCHAR(64)` | `UNIQUE NOT NULL` | 登录用户名（3~64 字符） |
| `password_hash` | `VARCHAR(255)` | `NOT NULL` | `bcrypt($2a$10$)` 哈希；初始化行填 `__SEED_ON_BOOT__` 由网关启动替换 |
| `role` | `VARCHAR(16)` | `NOT NULL DEFAULT 'user'` | 角色：`user` 或 `admin` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT CURRENT_TIMESTAMP` | 注册时间 |

#### （2）`problems` 题库表
| 字段名 | 类型与长度 | 约束与默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `BIGSERIAL` | `PRIMARY KEY` | 自增题目 ID |
| `title` | `VARCHAR(128)` | `NOT NULL` | 题目标题 |
| `difficulty` | `VARCHAR(16)` | `NOT NULL` | 难度：`Easy` / `Medium` / `Hard` |
| `description` | `TEXT` | `NOT NULL` | 题目描述 |
| `input_desc` | `TEXT` | `NOT NULL` | 输入格式说明 |
| `output_desc` | `TEXT` | `NOT NULL` | 输出格式说明 |
| `sample_cases_json` | `TEXT` | `NOT NULL` | 公开样例 JSON 数组（见 1.3） |
| `test_cases_json` | `TEXT` | `NOT NULL` | 隐藏判题用例 JSON 数组（禁止返回公开详情接口） |
| `time_limit_ms` | `INT` | `NOT NULL DEFAULT 2000` | 单用例时间上限（毫秒） |
| `memory_limit_mb` | `INT` | `NOT NULL DEFAULT 256` | 单用例内存上限（MB） |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT CURRENT_TIMESTAMP` | 创建时间 |

#### （3）`submissions` 提交记录表
| 字段名 | 类型与长度 | 约束与默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `BIGSERIAL` | `PRIMARY KEY` | 自增提交 ID |
| `user_id` | `BIGINT` | `NOT NULL REFERENCES users(id)` | 提交用户 ID（建索引 `idx_submissions_user`） |
| `problem_id` | `BIGINT` | `NOT NULL REFERENCES problems(id)` | 题目 ID（建索引 `idx_submissions_problem`） |
| `language` | `VARCHAR(16)` | `NOT NULL` | 语言：`python` 或 `cpp` |
| `code` | `TEXT` | `NOT NULL` | 提交源码（上限 `JUDGE_MAX_CODE_BYTES`） |
| `status` | `VARCHAR(16)` | `NOT NULL DEFAULT 'PENDING'` | 判题状态（建索引 `idx_submissions_status`） |
| `time_ms` | `INT` | `NOT NULL DEFAULT 0` | 最大单个用例运行耗时（毫秒） |
| `memory_kb` | `INT` | `NOT NULL DEFAULT 0` | 最大单个用例内存峰值（KB） |
| `passed_cases` | `INT` | `NOT NULL DEFAULT 0` | 通过测试用例数 |
| `total_cases` | `INT` | `NOT NULL DEFAULT 0` | 题目总测试用例数 |
| `error_output` | `TEXT` | `NOT NULL DEFAULT ''` | 编译报错 / 运行异常信息（截断至 1KB） |
| `failed_case_json` | `TEXT` | `NOT NULL DEFAULT ''` | 首个失败用例 JSON。PG 模式保留空串，读取空串时对外返回 `failed_case: null` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT CURRENT_TIMESTAMP` | 提交时间 |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT CURRENT_TIMESTAMP` | 状态最近更新时间 |

### 1.3 JSON 字段内部结构规范
- **`sample_cases_json` / `test_cases_json`**：`[{"input": "<stdin>", "output": "<expected_stdout>"}]`
- **`failed_case_json`**：`{"case_index": 1, "input": "...", "expected": "...", "actual": "..."}`（`case_index` 为 1-based，各字符串最长截断 500 字符；空字符串 `''` 在查询响应中映射为 `null`）

---

## 2. 四个微服务内部模块分层与核心机制

### 2.1 `gateway-auth`（Go 1.22 / Gin）

1. **内部模块分层**：
   - `internal/config`：环境变量解析、`NACOS_NAMESPACE` 规范化、监听 `SERVICE_PORT`。
   - `internal/repo`：OpenGauss `users` 表访问（`openGauss-connector-go-pq` / `lib/pq`）与启动哨兵账号 `SeedUsers` 初始化。
   - `internal/middleware`（严格按以下链条顺序挂载）：
     1. `RequestID`：生成或透传 `X-Request-Id`；
     2. `Metrics`：记录 `http_requests_total` 与 `http_request_duration_seconds`（使用 `c.FullPath()` 路由模板）；
     3. `HeaderSanitizer`：**在所有路由**（含免鉴权路由）前强制剥离外部 `X-User-Id`、`X-Username`、`X-User-Role`、`X-Internal-Token`；
     4. `BlockInternal`：拦截 `/internal/*` 返回 `40301`；
     5. `JWTAuth`：按 `Method + Path` 精准匹配白名单，其余路由校验 Bearer JWT 并将 `Sub/Username/Role` 注入 `X-User-*` 头；
     6. `RateLimiter`：针对 `POST /api/v1/submissions` 与 `POST /api/v1/ai/diagnose` 执行 Redis 60 秒计数窗口限流（Redis 故障时优雅降级放行）。
   - `internal/proxy`：Nacos 服务发现（`SelectInstances` 轮询）+ `TwoStepCircuitBreaker` + `httputil.ReverseProxy`（对 `ai-agent` 设 `FlushInterval: -1`、`DisableCompression: true`、`ResponseHeaderTimeout: 60s`）。

2. **熔断状态机（`TwoStepCircuitBreaker`）**：

```mermaid
stateDiagram-v2
    [*] --> Closed
    Closed --> Open : "连续传输失败/0实例/>=500响应 >= 3次\n(4xx不计入失败)"
    Open --> HalfOpen : "冷却窗口到期 (15s)"
    Open --> Open : "快速失败返回 HTTP 503 (code=50301)"
    HalfOpen --> Closed : "探测请求收到 <500 响应头 (done(true))"
    HalfOpen --> Open : "探测请求异常或 >=500 (done(false))"
```

### 2.2 `problem-submission`（Go 1.22 / Gin）

1. **内部模块分层**：
   - `api` 校验网关注入的用户 ID 和管理员角色。提交详情即使命中缓存也要核验归属。内部路由另验 `X-Internal-Token`。公开题目和内部用例使用独立的查询与返回类型。
   - `service` 先查 Redis，再按需查库。题目列表、题目详情、终态提交分别缓存 60、300、120 秒。新增题目删除列表缓存，判题完成删除对应提交缓存，下一次查询从数据库读出完整记录。`CACHE_ENABLED=false` 时跳过查询缓存。
   - 请求带 `Idempotency-Key` 时，独立使用 `SET oj:idem:{user_id}:{key} <随机值> NX EX 30`。冲突返回 `40901`。入库失败时仅释放本请求持有的锁。Redis 中断时普通读请求回源，有幂等键的提交返回 `50001`，避免重复入库。
   - `repo` 在入库前读取题目限制和用例数。回写时 SQL 仅允许修改 `PENDING` 或 `JUDGING` 记录。`JUDGING` 只写状态与更新时间，终态未提供用例总数或传零时保留原总数。重复回写终态返回 `updated=false`。
   - `mq` 启动和重连时声明持久化交换机、队列与绑定。每条持久化消息开启 mandatory 和发布确认，收到确认且未被退回才返回 202。失败时只把仍为 `PENDING` 的记录标为 `SE`。数据库与消息队列各自提交，进程在两者之间退出仍可能留下待判记录。
   - `discovery` 支持 Nacos 临时实例注册、启动重试及退出注销。静态模式跳过注册。`/health` 同时检查数据库、Redis 和消息通道，`/metrics` 按路由模板聚合请求数与耗时。

2. **提交记录状态机**：

```mermaid
stateDiagram-v2
    [*] --> PENDING : "POST /submissions 写库并投递 MQ"
    PENDING --> SE : "MQ 投递失败"
    PENDING --> JUDGING : "judge-worker 消费任务开始"
    JUDGING --> CE : "C++ g++ 编译失败"
    JUDGING --> TLE : "超过 time_limit_ms / SIGXCPU"
    JUDGING --> RE : "非0退出码 / 运行异常"
    JUDGING --> WA : "输出与期望不一致"
    JUDGING --> AC : "全部隐藏用例通过"
    JUDGING --> SE : "沙箱异常或内部错误"
```

### 2.3 `ai-agent`（Python 3.11 / FastAPI）

1. **内部模块分层**：
   - `app/api`：全局异常处理器（将 `RequestValidationError` 转 HTTP `400` `40001`）、`POST /api/v1/ai/diagnose` 前置鉴权守卫。
   - `app/services/tools.py`：封装 `get_submission_context`（强制校验 `args["submission_id"] == req_submission_id` 直接返回前置校验过的内存中上下文，彻底杜绝 Prompt 注入 IDOR）与 `run_dry_judge`（调用 `judge-worker` `dry-run`）。
   - `app/services/orchestrator.py`：双模编排（`LLM_MOCK_MODE` 确定性闭环 / `AsyncOpenAI` 多轮 Tool Calling `max_rounds=4` + 超时规则降级 `50302`）与 SSE 事件格式化器。
   - `app/infra`：Redis 终态缓存、Nacos HTTP v1 注册与 5s 后台心跳保活线程。

2. **AI Debug Agent 编排流程**：

```mermaid
flowchart TD
    Req["POST /api/v1/ai/diagnose"] --> Auth["校验 X-User-Id 为正整数<br/>(失败 -> HTTP 401 40101)"]
    Auth --> Fetch["调用 /internal/v1/submissions/{id}/detail"]
    Fetch --> Exist{"提交是否存在且属于当前用户/admin?"}
    Exist -- "不存在" --> E404["返回 HTTP 404 JSON (40401)"]
    Exist -- "越权" --> E403["返回 HTTP 403 JSON (40301)"]
    Exist -- "通过" --> IsTerm{"是否终态且命中 Redis 缓存?"}
    IsTerm -- "是" --> Replay["开启 SSE 流 / 返回 JSON<br/>回放缓存 token + done(cached=true)"]
    IsTerm -- "否" --> StreamStart["若 stream=true 立即返回 SSE 响应头<br/>(未在初始Prompt塞代码全文)"]
    StreamStart --> Mode{"LLM_MOCK_MODE?"}
    Mode -- "true" --> MockLoop["发 tool_call/result(上下文) -> 调 dry-run -> 流式输出"]
    Mode -- "false" --> LLMLoop["多轮 Tool Calling (<=4轮)<br/>仅在工具调用验证后流式输出"]
    LLMLoop -- "超时/限流" --> Degrade["发规则诊断摘要 token + event:error(50302)"]
    LLMLoop -- "成功" --> SaveCache["若终态则写入 oj:ai:cache:{sha256} + done"]
    MockLoop --> SaveCache
```

### 2.4 `judge-worker`（Python 3.11 / FastAPI + RabbitMQ Consumer）

1. **内部模块分层**：
   - `app/worker/consumer.py`：RabbitMQ Consumer（`prefetch_count=1` + Manual Ack），收到任务后通过共享 `Semaphore(JUDGE_CONCURRENCY)` 调度判题，防止并发 `g++` 编译撑爆 512MB 容器。
   - `app/sandbox/runner.py`：
     - 独立 `/tmp/oj_judge_<uuid>` 工作目录，`finally` 清理；
     - 编译阶段（C++）与执行阶段（Python/C++）均使用极简干净环境变量 `{"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": workdir, "TMPDIR": workdir}`，**绝不继承宿主/容器环境变量**；
     - 执行阶段使用 Linux 原生 `prlimit --cpu=... --as=... --fsize=1048576`（严禁多线程下使用 `preexec_fn`），`stdout`/`stderr` 重定向到临时文件后读取前 64KB，并通过 `os.wait4`（或 `/usr/bin/time -f "%M"`）读取单次精确 `memory_kb`。
   - `app/sandbox/comparator.py`：逐行 `rstrip()` 去尾部空白对比，首个失败即停并截断构造 1-based `failed_case`。

2. **判题沙箱执行算法流程**：

```mermaid
flowchart TD
    Task["收到 MQ 任务 / dry-run 请求"] --> Sem["获取 Semaphore(JUDGE_CONCURRENCY)"]
    Sem --> Dir["创建唯一临时目录 /tmp/oj_judge_*"]
    Dir --> Lang{"语言 == cpp?"}
    Lang -- "是" --> Compile["g++ -O2 编译 (干净env, 不套内存RLIMIT_AS)"]
    Compile --> CompileOK{"编译成功?"}
    CompileOK -- "否" --> RetCE["返回 CE + 截断编译 stderr"]
    CompileOK -- "是" --> LoopCases["逐个运行测试用例 (1..N)"]
    Lang -- "否" --> LoopCases
    LoopCases --> Run["prlimit --cpu=ceil(ms/1000)+1 --as=max(mb,256)MB --fsize=1MB<br/>干净env + 文件重定向 + os.wait4 / wall-clock监控"]
    Run --> CheckSig{"超时或 SIGXCPU/SIGKILL (>=time_limit_ms)?"}
    CheckSig -- "是" --> StopTLE["记录当前 1-based failed_case -> 返回 TLE"]
    CheckSig -- "否" --> CheckExit{"退出码 != 0?"}
    CheckExit -- "是" --> StopRE["记录 failed_case + stderr -> 返回 RE"]
    CheckExit -- "否" --> Compare{"逐行 rstrip 比对一致?"}
    Compare -- "否" --> StopWA["记录 failed_case -> 返回 WA"]
    Compare -- "是" --> Next{"还有下一组用例?"}
    Next -- "是" --> LoopCases
    Next -- "否" --> RetAC["返回 AC (汇总最大 time_ms / memory_kb)"]
    RetCE --> Clean["finally 清理临时目录 & 释放 Semaphore"]
    StopTLE --> Clean
    StopRE --> Clean
    StopWA --> Clean
    RetAC --> Clean
```

---

## 3. 前端功能与交互详细设计（`frontend`，Vue 3 + Vite）

### 3.1 页面结构与路由
| 路由路径 | 页面组件 | 核心功能 | 认证要求 |
| :--- | :--- | :--- | :--- |
| `/` | `ProblemListView.vue` | 题目列表展示、顶部登录/注册模态框（含 `student1` / `admin` 快捷填充） | 浏览免鉴权 |
| `/problems/:id` | `ProblemDetailView.vue` | 左侧题面与样例；右侧代码编辑器、`Idempotency-Key` 提交、提交结果轮询卡片 | 提交与轮询需 JWT |
| 侧边栏组件 | `AiDiagnoseDrawer.vue` | 非 `AC` 后触发诊断；流式展示 `tool_call` / `tool_result` 步骤与诊断结论 | 需 JWT |

### 3.2 状态轮询与 SSE 增量解析交互逻辑
1. **判题结果轮询生命周期**：
   - 提交返回 `202` 拿到 `submission_id` 后，启动 `setInterval(..., 1000)` 轮询 `GET /api/v1/submissions/:id`；
   - 一旦收到终态（`status` 属于 `AC`/`WA`/`TLE`/`RE`/`CE`/`SE`）或组件触发 `onUnmounted` 卸载时，立即执行 `clearInterval` 销毁定时器，避免页面切换后产生无效请求泄漏。
2. **SSE `fetch` 流式解析容错**：
   - 调用 `POST /api/v1/ai/diagnose` 时先检查 `resp.ok` 与 `Content-Type`：若为 `application/json`（如网关熔断 `50301` 或 `401/403/429`），直接按信封提示错误卡片，不进入流解析；
   - 若为 `text/event-stream`，通过 `resp.body.getReader()` + `TextDecoder` 按 `\n\n` 切分事件块：
     - `tool_call` / `tool_result`：追加或更新步骤折叠卡片（若命中缓存无此类事件，直接跳过步骤区展示正文）；
     - `token`：增量拼接至 Markdown/文本预览区；
     - `error`：在正文下方高亮显示 `50302` 规则降级提示条；
     - `done`：结束加载态并标注是否命中缓存/Mock 模式。
