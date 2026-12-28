# 06 软件详细设计说明书

> 本文档说明数据库 E-R 设计、各微服务模块分层、核心执行流程图与前端交互设计。  
> 外部接口 JSON 细节与消息格式以 [03 接口与消息契约](03-api-contract.md) 为准。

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
   - `internal/repo`：OpenGauss `users` 表访问（`openGauss-connector-go-pq` / `lib/pq`）与预置账号 `SeedUsers` 初始化。
   - `internal/middleware`（严格按以下链条顺序挂载）：
     1. `RequestID`：生成或透传 `X-Request-Id`；
     2. `Metrics`：记录 `http_requests_total` 与 `http_request_duration_seconds`（使用 `c.FullPath()` 路由模板）；
     3. `HeaderSanitizer`：**在所有路由**（含免鉴权路由）前强制剥离外部 `X-User-Id`、`X-Username`、`X-User-Role`、`X-Internal-Token`；
     4. `BlockInternal`：拦截 `/internal/*` 返回 `40301`；
     5. `JWTAuth`：按 `Method + Path` 精准匹配白名单，其余路由校验 Bearer JWT 并将 `Sub/Username/Role` 注入 `X-User-*` 头；
     6. `RateLimiter`：针对 `POST /api/v1/submissions` 与 `POST /api/v1/ai/diagnose` 执行 Redis **Lua + ZSET 原子滑动窗口限流**（60 秒窗口，避免固定窗口边界突增）；Redis 故障时降级为本地内存滑动窗口限流。
   - `internal/proxy`：Nacos 服务发现（`SelectInstances` 轮询）+ `TwoStepCircuitBreaker` + `httputil.ReverseProxy`（`MaxIdleConns: 200`、`MaxIdleConnsPerHost: 100`；对 `ai-agent` 设 `FlushInterval: -1`、`DisableCompression: true`、`ResponseHeaderTimeout: 60s`）。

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
   - `api` 校验网关注入的用户 ID 和管理员角色。提交详情即使命中缓存也要核验归属。内部路由另验 `X-Internal-Token`。公开题目和内部用例使用独立的查询与返回类型。新增管理员接口 `GET /api/v1/problems/:id/admin` 与 `PUT /api/v1/problems/:id`（请求体上限 8 MiB）。
   - `service` 先查 Redis，再按需查库。题目详情（300s）、列表分页（60s）、终态提交（120s）均叠加 `[0, 20%)` TTL 随机抖动防雪崩；不存在的题目写入 `__NOT_FOUND__` 空值占位符（30s+抖动）防穿透；回源使用零依赖 Go 泛型 Singleflight 合并防击穿。列表键带版本号 `oj:problems:list:v{ver}`，新增或编辑题目时仅原子 `INCR oj:problems:list:ver` 实现逻辑失效并删除 `oj:problem:{id}`；关键词搜索直查 DB 并转义 `LIKE` 通配符。判题完成删除对应提交缓存。`CACHE_ENABLED=false` 时跳过查询缓存。
   - 请求带 `Idempotency-Key` 时，独立使用 `SET oj:idem:{user_id}:{key} <随机值> NX EX 30`。冲突返回 `40901`。入库失败时仅释放本请求持有的锁。Redis 中断时普通读请求回源，有幂等键的提交返回 `50001`，避免重复入库。
   - `repo` 在入库前读取题目限制和用例数；`problems(difficulty, id)` 建复合索引支持服务端分页。回写时 SQL 仅允许修改 `PENDING` 或 `JUDGING` 记录。`JUDGING` 只写状态与更新时间，终态未提供用例总数或传零时保留原总数。重复回写终态返回 `updated=false`。后台 `RunStaleSweeper` 每 1 分钟扫描超过 5 分钟仍处于 `PENDING/JUDGING` 的滞留记录，补偿置为 `SE` 并清理缓存。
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
    JUDGING --> MLE : "超出 memory_limit_mb / OOM 信号"
    JUDGING --> RE : "非0退出码 / 运行异常"
    JUDGING --> WA : "输出与期望不一致"
    JUDGING --> AC : "全部隐藏用例通过"
    JUDGING --> SE : "沙箱异常或超时补偿 (>5min)"
```

### 2.3 `ai-agent`（Python 3.11 / FastAPI）

#### 2.3.1 模块定位与职责

`ai-agent` 是系统中的跨微服务编排者。它不保存业务数据、不直连数据库、不消费消息队列，只依赖 Redis（可降级）、Nacos（服务发现）、`problem-submission`（提交上下文）与 `judge-worker`（沙箱试运行）。主要职责如下：

1. 接收 `POST /api/v1/ai/diagnose`，完成身份与提交归属校验；
2. 以 Function Calling 方式驱动大模型调用 `get_submission_context`、`run_dry_judge` 两个工具；
3. 用 SSE 把工具调用过程与诊断结论流式推送给前端；
4. 提供 `LLM_MOCK_MODE=true` 的确定性离线模式、Redis 结果缓存与 `50302` 规则降级；
5. 提供 `/health`、`/metrics` 与 Nacos 注册、心跳和注销能力。

#### 2.3.2 内部分层

| 层 | 模块 | 说明 |
| :--- | :--- | :--- |
| 接口层 | `main.py` | 路由、依赖组装、生命周期管理、SSE 响应构造 |
| 业务编排 | `service.py`、`agent.py` | 缓存 Key、错误映射、Mock/真实 LLM 两条执行路径 |
| 工具与客户端 | `tools.py`、`clients.py`、`llm.py` | 工具执行器、下游 HTTP 客户端、LLM 流式客户端 |
| 基础设施适配 | `nacos.py`、`resolver.py`、`cache.py` | 服务注册/发现、Redis 缓存 |
| 公共组件 | `envelope.py`、`errors.py`、`observability.py`、`sse.py` | 响应信封、全局异常处理、指标与日志、事件编码 |

依赖全部在 `create_app()` 中注入（`problem_transport` / `judge_transport` / `cache` / `llm_backend`），因此单测可以在不访问真实网络的情况下替换下游服务与模型。

#### 2.3.3 关键数据结构

```python
@dataclass(frozen=True)
class Settings:                    # 全部来自环境变量
    service_port: int              # 固定读取 SERVICE_PORT
    discovery_mode: str            # nacos | static
    llm_mock_mode: bool
    llm_timeout_seconds: float      # 默认 25
    max_tool_rounds: int            # 默认 4
    ...

class DiagnoseRequest(BaseModel):
    submission_id: int = Field(..., gt=0)
    user_question: Optional[str] = None  # 缺省/null 归一化为 ""
    stream: bool = True
    mode: Literal["fix", "hint"] = "fix"  # 完整修复 | 启发提示
    history: list[ChatTurn] = []          # 最多接收 10 条、保留最后 6 条非空对话

@dataclass
class AgentResult:
    analysis: str
    suggested_code: str
    tool_trace: list[dict]
    mock: bool
    degraded: bool
    mode: str = "fix"
    usage: TokenUsage = ...               # prompt_tokens / completion_tokens / total_tokens
```

#### 2.3.4 核心接口与编排流程

`POST /api/v1/ai/diagnose` 严格按以下执行顺序处理请求：

| 序号 | 步骤 | 失败时 |
| :--- | :--- | :--- |
| 1 | FastAPI 请求体校验（`DiagnoseRequest`） | 全局异常处理器返回 HTTP 400 + `40001`，不使用默认 422 |
| 2 | 校验请求头 `X-User-Id` 为正整数 | HTTP 401 + `40101` |
| 3 | **在查缓存与创建流之前**调用内部详情接口拉取上下文 | 不存在：404 + `40401`；下游异常：500 + `50001` |
| 4 | 校验 `detail.user_id == user_id || X-User-Role == "admin"` | HTTP 403 + `40301` |
| 5 | 仅终态（`AC/WA/TLE/MLE/RE/CE/SE`）且非追问（`history` 为空）读取 `oj:ai:cache:{sha256}` | 命中后跳过 LLM 与沙箱；未命中并发合并（Singleflight）防重复计费 |
| 6 | `stream=true` 立即返回 `StreamingResponse`；否则消费完整事件流后返回 JSON | LLM 失败按 2.3.7 降级 |

第 3、4 步必须发生在开流之前：SSE 一旦发送响应头，HTTP 状态码已经确定，无法再用标准 403/404 信封拒绝越权请求。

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

#### 2.3.5 Function Calling 工具契约

| 工具 | 入参 | 下游 | 返回要点 |
| :--- | :--- | :--- | :--- |
| `get_submission_context` | `submission_id: int` | 复用前置 `GET /internal/v1/submissions/{id}/detail` 的结果 | 题目描述、输入输出格式、样例、限制、代码、状态、报错与失败用例 |
| `run_dry_judge` | `language`、`code`、`stdin`、`expected_output?`、`time_limit_ms?`、`memory_limit_mb?` | `POST /internal/v1/judge/dry-run` | 真实 `status`、`stdout`、`stderr`、`time_ms`、`memory_kb` |

- `get_submission_context` 强制检查 `int(args["submission_id"]) == req.submission_id`；不匹配时拒绝调用，防止 Prompt 注入诱导读取其他提交。校验通过后直接返回前置阶段已取得的上下文，并将学生源码包裹在 `<untrusted_student_code>` 标签内隔离，不重复访问下游。
- `run_dry_judge` 在 `expected_output` 为空或缺省时不发送该字段；时间和内存限制缺省时沿用题目配置并钳制到合法范围；单次诊断受 `AI_MAX_DRY_RUN_CALLS` 限制（默认 `2`，`hint` 模式为 `1`）。
- 工具执行失败会以 `{"error": ...}` 回填给模型，并通过 `tool_result` 说明原因，不会让整个 SSE 流直接崩溃。

#### 2.3.6 SSE 事件设计

响应头固定包含 `Content-Type: text/event-stream`、`Cache-Control: no-cache` 与 `X-Accel-Buffering: no`。

| 事件 | `data` 结构 | 说明 |
| :--- | :--- | :--- |
| `tool_call` | `{"tool": "...", "args": {...}}` | 工具调用参数；超长代码仅展示截断内容 |
| `tool_result` | `{"tool": "...", "summary": "..."}` | 工具执行摘要，包含判题状态与耗时 |
| `token` | `{"content": "..."}` | 模型或 Mock 诊断文本分片 |
| `done` | `{"cached": false, "mock": false, "mode": "fix", "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}` | 正常结束；流式末包通过 `stream_options={"include_usage": true}` 采集用量 |
| `error` | `{"code": 50302, "message": "...", "degraded": true}` | LLM 降级结束事件 |

#### 2.3.7 降级设计（50302）

| 场景 | 触发条件 | 行为 |
| :--- | :--- | :--- |
| 流式降级 | LLM 超时、限流、鉴权失败或连接失败 | 先输出至少一条基于 `failed_case` / `error_output` 的规则化 `token`，再发送 `error` 并关闭流 |
| 非流式降级 | 同上 | HTTP 200 + `code: 50302` + `degraded: true` |
| 降级不缓存 | 任意降级结果 | 不写 Redis，避免残缺结论被缓存 3600 秒 |
| 提交服务不可用 | 前置上下文读取失败 | 在开流前返回 HTTP 500 + `50001` |

当 `LLM_MOCK_MODE=false` 但未配置 `LLM_API_KEY` 时，使用 `UnavailableBackend` 直接进入同一降级路径，不发送外网请求。

#### 2.3.8 缓存设计

- Key：`oj:ai:cache:{sha256(f"{runtime_mode}:{diagnose_mode}:{model}:{problem_id}:{language}:{status}:{code.strip()}:{(user_question or '').strip()}:{fail_sig}:{err_sig}")}`；
- Value：`{"analysis", "suggested_code", "tool_trace", "mock", "mode", "usage"}`，供流式与非流式响应共用；
- TTL：`3600s`，只对终态且非多轮追问的提交读写，并发未命中经 Singleflight 合并（超时仍忙则降级，不重复调用 LLM），任何降级结果均不写入；
- 命中时：流式只输出 `token` + `done{cached:true}`，非流式返回 `cached:true`，不再调用 LLM 或沙箱；
- Redis 故障时 fail-open，按未命中继续诊断。

#### 2.3.9 服务治理与可观测性

- **服务发现模式**：`DISCOVERY_MODE=nacos|static`。Nacos 模式通过 HTTP v1 注册，空 namespace 不发送 `namespaceId`；每 5 秒心跳，`code==20404` 或非 200 时立即重新注册；发现下游时过滤 `healthy && enabled`，并对多个 `judge-worker` 实例轮询。
- **内部鉴权与链路追踪**：下游请求统一携带 `X-Internal-Token`，透传 `X-Request-Id`，响应也回写该 ID。
- **健康检查**：`/health` 返回扁平 JSON；Redis 不可达时仍返回 HTTP 200 + `degraded`。
- **指标**：除基础 HTTP 指标外，暴露 `ai_diagnose_requests_total`、`ai_cache_hits_total`、`ai_llm_request_duration_seconds`、`ai_llm_degraded_total`、`ai_tool_calls_total` 与 `ai_llm_tokens_total{type="prompt"|"completion"}`。

#### 2.3.10 测试设计

当前 58 个 `pytest` 用例覆盖：

| 测试文件 | 覆盖点 |
| :--- | :--- |
| `test_diagnose_mock.py` | Mock 模式两次工具调用、完整 SSE、样例回退与 `expected_output` 省略 |
| `test_diagnose_validation.py` | 400/401/403/404/500 错误映射、越权不开流且不调沙箱、管理员例外 |
| `test_cache.py` | 缓存 Key 公式、终态读写、非终态跳过、命中后跳过 LLM |
| `test_llm_agent.py` | 多轮 Tool Calling、初始 Prompt 不含代码、最大轮次、流式/非流式降级 |
| `test_tools.py` | `submission_id` 一致性校验、语言/代码校验、题目限制沿用、可选期望输出 |
| `test_health_metrics.py` | `/health` 降级语义、必需指标与路由模板标签 |
| `test_nacos_discovery.py` | 注册/心跳字段、`public` 规范化、重注册、健康过滤与轮询 |

#### 2.3.11 配置项

| 变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `SERVICE_PORT` | `8082` | 进程监听端口 |
| `DISCOVERY_MODE` | 代码默认 `static` | `nacos` / `static`；Compose 模板使用 `nacos` |
| `PROBLEM_SERVICE_URL` / `JUDGE_SERVICE_URL` | 见 `.env.example` | static 模式下游地址 |
| `INTERNAL_API_TOKEN` | — | 内部接口令牌 |
| `REDIS_HOST/PORT/PASSWORD/DB` | — | 诊断缓存连接参数 |
| `LLM_BASE_URL/API_KEY/MODEL/TIMEOUT_SECONDS/MOCK_MODE` | 见 `.env.example` | OpenAI 兼容模型配置 |
| `AI_MAX_TOOL_ROUNDS`（可选） | `4` | 工具调用最大轮次（Compose 已透传） |
| `AI_MAX_DRY_RUN_CALLS`（可选） | `2` | 单次诊断沙箱试运行上限（`hint` 模式为 `1`，Compose 已透传） |
| `LLM_MAX_TOKENS`（可选） | `2048` | 单轮生成最大 Token 数（Compose 已透传） |

#### 2.3.12 扩展点

- 新增工具：在 `tools.py` 的 `TOOL_SCHEMAS` 增加定义，并在 `ToolExecutor.execute` 添加执行分支；业务编排和 SSE 协议无需改变。
- 更换模型供应商：支持通过 Nacos 配置中心 `ai-agent-llm.json` 在运行期动态新增或切换 OpenAI 兼容模型（`api_key_env` 引用环境变量名，5 秒轮询热更新，无需重启容器），同时前端可通过 `GET /api/v1/ai/models` 拉取模型列表并在请求体传 `provider` 按次切换。
- 流式返回结构化修复代码：当前 `suggested_code` 只出现在非流式响应；若要加入 `done` 事件，需同步升级接口契约与前端解析逻辑。

### 2.4 `judge-worker`（Python 3.11 / FastAPI + RabbitMQ Consumer）

1. **内部模块分层**：
   - `app/worker/consumer.py`：RabbitMQ Consumer（`prefetch_count=1` + Manual Ack），收到任务后通过共享 `Semaphore(JUDGE_CONCURRENCY)` 调度判题，防止并发 `g++` 编译撑爆 512MB 容器。
   - `app/sandbox/runner.py`：
     - 独立 `/tmp/oj_judge_<uuid>` 工作目录，`finally` 清理；
     - 编译阶段（C++）与执行阶段（Python/C++）均使用极简干净环境变量 `{"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": workdir, "TMPDIR": workdir}`，**绝不继承宿主/容器环境变量**；
     - 编译阶段（C++）施加 `prlimit --cpu --as=448MB --fsize=16MB`，执行阶段（Python/C++）使用 Linux 原生 `prlimit --cpu=... --as=... --fsize=1048576`（Python 虚拟内存下限 `192/+64MB`，C++ 下限 `64/+32MB`，上限 `448MB`；严禁多线程下使用 `preexec_fn`）；`stdout` 读取最多 `1MB` 用于完整答案比对，展示字段仍截断至 `64KB`，并通过 `os.wait4` 读取单次精确 `memory_kb`，结合 `ru_maxrss` 与 `MemoryError`/`std::bad_alloc` 判定 `MLE`。
   - `app/sandbox/comparator.py`：逐行 `rstrip()` 去尾部空白对比，首个失败即停并截断构造 1-based `failed_case`。

2. **判题沙箱执行算法流程**：

```mermaid
flowchart TD
    Task["收到 MQ 任务 / dry-run 请求"] --> Sem["获取 Semaphore(JUDGE_CONCURRENCY)"]
    Sem --> Dir["创建唯一临时目录 /tmp/oj_judge_*"]
    Dir --> Lang{"语言 == cpp?"}
    Lang -- "是" --> Compile["g++ -O2 编译 (干净env, prlimit --as=448MB --fsize=16MB)"]
    Compile --> CompileOK{"编译成功?"}
    CompileOK -- "否" --> RetCE["返回 CE + 截断编译 stderr"]
    CompileOK -- "是" --> LoopCases["逐个运行测试用例 (1..N)"]
    Lang -- "否" --> LoopCases
    LoopCases --> Run["prlimit --cpu=ceil(ms/1000)+1 --as=按语言余量(上限448MB) --fsize=1MB<br/>干净env + 文件重定向 + os.wait4 / wall-clock监控"]
    Run --> CheckSig{"超时或 SIGXCPU/SIGKILL (>=time_limit_ms)?"}
    CheckSig -- "是" --> StopTLE["记录当前 1-based failed_case -> 返回 TLE"]
    CheckSig -- "否" --> CheckMLE{"ru_maxrss 超限 / MemoryError / bad_alloc?"}
    CheckMLE -- "是" --> StopMLE["记录 failed_case -> 返回 MLE"]
    CheckMLE -- "否" --> CheckExit{"退出码 != 0?"}
    CheckExit -- "是" --> StopRE["记录 failed_case + stderr -> 返回 RE"]
    CheckExit -- "否" --> Compare{"逐行 rstrip 比对一致 (<=1MB 全量比对)?"}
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
| 侧边栏组件 | `AiDiagnoseDrawer.vue` | 非 `AC` 后触发诊断；支持「完整修复 / 启发提示」切换、多轮追问、`tool_call`/`tool_result` 步骤与 Token/耗时统计 | 需 JWT |

### 3.2 状态轮询与 SSE 增量解析交互逻辑
1. **判题结果轮询生命周期**：
   - 提交返回 `202` 拿到 `submission_id` 后，启动 `setInterval(..., 1000)` 轮询 `GET /api/v1/submissions/:id`；
   - 一旦收到终态（`status` 属于 `AC`/`WA`/`TLE`/`MLE`/`RE`/`CE`/`SE`）或组件触发 `onUnmounted` 卸载时，立即执行 `clearInterval` 销毁定时器，避免页面切换后产生无效请求泄漏。
2. **SSE `fetch` 流式解析容错**：
   - 调用 `POST /api/v1/ai/diagnose` 时先检查 `resp.ok` 与 `Content-Type`：若为 `application/json`（如网关熔断 `50301` 或 `401/403/429`），直接按信封提示错误卡片，不进入流解析；
   - 若为 `text/event-stream`，通过 `resp.body.getReader()` + `TextDecoder` 按 `\n\n` 切分事件块：
     - `tool_call` / `tool_result`：追加或更新步骤折叠卡片（若命中缓存无此类事件，直接跳过步骤区展示正文）；
     - `token`：增量拼接至 Markdown/文本预览区；
     - `error`：在正文下方高亮显示 `50302` 规则降级提示条；
     - `done`：结束加载态，标注模式、是否命中缓存/Mock 及输入输出 Token 用量（`hint` 模式隐藏「应用代码到编辑器」按钮）。
