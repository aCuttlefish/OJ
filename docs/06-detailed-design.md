# 06 软件详细设计说明书

> 本文档说明数据库 E-R 设计、各微服务模块分层、核心执行流程图与前端交互设计。  
> 外部接口 JSON 细节与消息格式以 [03 接口与消息契约](03-api-contract.md) 为准。

---

## 1. 数据库详细设计（OpenGauss 5.0）

在 `opengauss/opengauss:5.0.0` 上，默认 A 模式会将空串转成 NULL，且镜像拒绝 `accept_empty_str`。首次启动时由镜像创建业务用户，再由 [bootstrap_opengauss.sh](../deploy/sql/bootstrap_opengauss.sh) 在 `postgres` 库中创建兼容模式为 PG 的业务库。脚本读取共享 SQL，跳过这一条不兼容的会话设置，照原样执行建表、索引和预置数据语句。[zz_grant_permissions.sh](../deploy/sql/zz_grant_permissions.sh) 随后向业务账号授权。已有数据卷不会再次初始化或自动切换兼容模式。

两个 Go 服务采用 `database/sql` 配合 `github.com/lib/pq`，容器使用 `GS_HOST_AUTH_METHOD=md5` 与 `password_encryption_type=1`。业务库名由 `OPENGAUSS_DB` 指定。应用从环境读取连接参数。预置用户的密码占位符由网关启动时替换。

### 1.1 实体关系图（E-R Diagram）

![OpenGauss 5.0 核心数据库 E-R 关系图](images/diagrams/er_diagram.png)

### 1.2 数据字典

#### （1）`users` 用户表
| 字段名 | 类型与长度 | 约束与默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| `id` | `BIGSERIAL` | `PRIMARY KEY` | 自增用户 ID |
| `username` | `VARCHAR(64)` | `UNIQUE NOT NULL` | 登录用户名（注册接口按 3–64 字节检查） |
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
   - `internal/repo`：OpenGauss `users` 表访问（`lib/pq`）与预置账号 `SeedUsers` 初始化。
   - `internal/middleware`（严格按以下链条顺序挂载）：
     1. `RequestID`：生成或透传 `X-Request-Id`；
     2. `Metrics`：记录 `http_requests_total` 与 `http_request_duration_seconds`（使用 `c.FullPath()` 路由模板）；
     3. `HeaderSanitizer`：**在所有路由**（含免鉴权路由）前强制剥离外部 `X-User-Id`、`X-Username`、`X-User-Role`、`X-Internal-Token`；
     4. `BlockInternal`：拦截 `/internal/*` 返回 `40301`；
     5. `JWTAuth`：按 `Method + Path` 精准匹配白名单，其余路由校验 Bearer JWT 并将 `Sub/Username/Role` 注入 `X-User-*` 头；
     6. `RateLimiter`：针对 `POST /api/v1/submissions` 与 `POST /api/v1/ai/diagnose` 执行 Redis **Lua + ZSET 原子滑动窗口限流**（60 秒窗口，避免固定窗口边界突增）；Redis 故障时降级为本地内存滑动窗口限流。
   - `internal/proxy`：Nacos 服务发现（`SelectInstances` 轮询）+ `gobreaker.TwoStepCircuitBreaker` + `httputil.ReverseProxy`（`MaxIdleConns: 200`、`MaxIdleConnsPerHost: 100`；对 `ai-agent` 设 `FlushInterval: -1`、`DisableCompression: true`、`ResponseHeaderTimeout: 60s`）。

![gateway-auth 请求处理与熔断代理流程](images/diagrams/gateway_middleware.png)

**熔断状态机**

网关为 `problem-submission` 和 `ai-agent` 分别创建 `TwoStepCircuitBreaker`，各自统计失败。下图以 AI 代理为例。无健康实例、连接错误或收到 5xx 响应计为失败。连续失败 3 次后断路，15 秒后最多允许 1 个半开探测。收到低于 500 的响应头就反馈成功，4xx 也不触发服务故障计数。这样不会为了确认恢复而等待长流结束。代价是之后发生的流中断无法通过响应头判断，需另看客户端和服务指标。

![gateway-auth 熔断器状态转换](images/diagrams/circuit_breaker.png)

### 2.2 `problem-submission`（Go 1.22 / Gin）

1. **内部模块分层**：
   - `api` 校验网关注入的用户 ID 和管理员角色。提交详情即使命中缓存也要核验归属。内部路由另验 `X-Internal-Token`。公开题目和内部用例使用独立的查询与返回类型。新增管理员接口 `GET /api/v1/problems/:id/admin` 与 `PUT /api/v1/problems/:id`（请求体上限 8 MiB）。
   - `service` 先查 Redis，再按需查库。题目详情（300s）、列表分页（60s）、终态提交（120s）均叠加 `[0, 20%)` TTL 随机抖动防雪崩；不存在的题目写入 `__NOT_FOUND__` 空值占位符（30s+抖动）防穿透；回源使用零依赖 Go 泛型 Singleflight 合并防击穿。列表键带版本号 `oj:problems:list:v{ver}`，新增或编辑题目时仅原子 `INCR oj:problems:list:ver` 实现逻辑失效并删除 `oj:problem:{id}`；关键词搜索直查 DB 并转义 `LIKE` 通配符。判题完成删除对应提交缓存。`CACHE_ENABLED=false` 时跳过查询缓存。
   - 请求带 `Idempotency-Key` 时，独立使用 `SET oj:idem:{user_id}:{key} <随机值> NX EX 30`。冲突返回 `40901`。入库失败时仅释放本请求持有的锁。Redis 中断时普通读请求回源，有幂等键的提交返回 `50001`，避免重复入库。
   - `repo` 在入库前读取题目限制和用例数；`problems(difficulty, id)` 建复合索引支持服务端分页。回写时 SQL 仅允许修改 `PENDING` 或 `JUDGING` 记录。`JUDGING` 只写状态与更新时间，终态未提供用例总数或传零时保留原总数。重复回写终态返回 `updated=false`。后台 `RunStaleSweeper` 每 1 分钟扫描超过 5 分钟仍处于 `PENDING/JUDGING` 的滞留记录，补偿置为 `SE` 并清理缓存。
   - `mq` 启动和重连时声明持久化交换机、队列与绑定。每条持久化消息开启 mandatory 和发布确认，收到确认且未被退回才返回 202。失败时只把仍为 `PENDING` 的记录标为 `SE`。数据库与消息队列各自提交，进程在两者之间退出仍可能留下待判记录。
   - `discovery` 支持 Nacos 临时实例注册、启动重试及退出注销。静态模式跳过注册。`/health` 同时检查数据库、Redis 和消息通道，`/metrics` 按路由模板聚合请求数与耗时。

![Redis 热点缓存与异常防护机制](images/diagrams/cache_protection.png)

2. **提交记录状态机**：

![提交记录状态流转](images/diagrams/submission_state.png)

[本地 Go 测试记录](evidence/local-20261228/perf/results/go-tests.log)中，网关 11 个、题库与提交服务 45 个顶层测试均通过，子测试不重复计数。另对受理接口做了 3 轮各 50 用户的并发测试，均获得 50 个不同的提交编号，只有第 2 轮受理 P99 低于 100 ms。实验条件和逐轮数据见[评估报告第 5 节](04-evaluation-plan.md)。

### 2.3 `ai-agent`（Python 3.11 / FastAPI）

#### 2.3.1 模块定位与职责

`ai-agent` 将一次正式提交转换为诊断或优化建议。该服务有独立的 FastAPI 进程和镜像，接口边界见[体系结构设计](02-architecture.md)。它通过 HTTP 读取提交上下文和请求沙箱试跑，使用 Redis 缓存诊断结果，不直连 openGauss，也不消费 RabbitMQ。推理可选外部模型或本地 Mock。

1. 接收 `POST /api/v1/ai/diagnose`，完成身份与提交归属校验；
2. 通过 Function Calling 提供 `get_submission_context`，并按需要执行 `run_dry_judge`。
3. 用 SSE 把工具调用过程与诊断结论流式推送给前端；
4. 提供 `LLM_MOCK_MODE=true` 的确定性模拟模式、结果缓存与规则降级。模拟模式不访问云端大模型，联调时仍需提交服务与真实沙箱。
5. 提供 `/health`、`/metrics` 与 Nacos 注册、心跳和注销能力。

#### 2.3.2 内部分层

| 层 | 模块 | 说明 |
| :--- | :--- | :--- |
| 接口层 | `main.py` | 路由、依赖组装、生命周期管理、SSE 响应构造 |
| 业务编排 | `service.py`、`agent.py`、`llm_config.py` | 缓存 Key、错误映射、Nacos 动态模型配置热更新（5s 轮询）、Mock/LLM 执行路径 |
| 工具与客户端 | `tools.py`、`clients.py`、`llm.py` | 工具执行器、下游 HTTP 客户端、LLM 流式客户端 |
| 基础设施适配 | `nacos.py`、`resolver.py`、`cache.py` | 服务注册/发现、Redis 缓存 |
| 公共组件 | `envelope.py`、`errors.py`、`observability.py`、`sse.py` | 响应信封、全局异常处理、指标与日志、事件编码 |

依赖全部在 `create_app()` 中注入（`problem_transport` / `judge_transport` / `cache` / `llm_backend`），因此单测可以在不访问真实网络的情况下替换下游服务与模型。

#### 2.3.3 关键数据结构

下例仅展示与诊断流程相关的字段，完整定义见 `app/config.py`、`app/schemas.py` 和 `app/agent.py`。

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
    provider: Optional[str] = None        # 未指定时采用默认提供方
    history: list[ChatTurn] = Field(default_factory=list, max_length=10)  # 保留最近 6 条非空消息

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

`POST /api/v1/ai/diagnose` 按下表处理请求。

| 序号 | 步骤 | 结果或异常处理 |
| :--- | :--- | :--- |
| 1 | FastAPI 校验 `DiagnoseRequest` | 参数错误统一返回 HTTP 400 和 `40001` |
| 2 | 校验 `X-User-Id` 为正整数，解析请求指定或默认的模型提供方 | 无效身份返回 401，未知提供方返回 400 |
| 3 | 调用内部详情接口取得上下文 | 提交不存在返回 404 和 `40401`，详情服务异常返回 500 和 `50001` |
| 4 | 确认提交属于当前用户，或当前用户是管理员 | 权限不足返回 HTTP 403 和 `40301` |
| 5 | 缓存启用、提交已到终态且历史为空时查缓存，并在未命中时尝试同进程请求合并 | 命中后跳过模型与沙箱，跟随请求可能等待首个请求结束 |
| 6 | 需要新诊断时，流式请求创建 SSE 响应并运行 Agent，非流式请求汇总事件后返回 JSON | 模型异常按第 2.3.7 节降级 |

开流后 HTTP 状态码已经确定，因此提交详情读取、归属校验必须在开流前完成。即使命中缓存，也要先确认请求人有权查看该次提交。

![AI Debug Agent 工具调用与诊断编排流程](images/diagrams/ai_agent_flow.png)

#### 2.3.5 Function Calling 工具契约

| 工具 | 入参 | 下游 | 返回要点 |
| :--- | :--- | :--- | :--- |
| `get_submission_context` | `submission_id: int` | 复用前置 `GET /internal/v1/submissions/{id}/detail` 的结果 | 题目描述、输入输出格式、样例、限制、代码、状态、报错与失败用例 |
| `run_dry_judge` | `language`、`code`、`stdin`、`expected_output?`、`time_limit_ms?`、`memory_limit_mb?` | `POST /internal/v1/judge/dry-run` | 真实 `status`、`stdout`、`stderr`、`time_ms`、`memory_kb` |

- `get_submission_context` 强制检查 `int(args["submission_id"]) == req.submission_id`；不匹配时拒绝调用，防止 Prompt 注入诱导读取其他提交。校验通过后直接返回前置阶段已取得的上下文，并将学生源码包裹在 `<untrusted_student_code>` 标签内隔离，不重复访问下游。
- `run_dry_judge` 在 `expected_output` 为空或缺省时不发送该字段；此时试跑通过只能说明程序在该输入上成功运行。工具对缺省时间和内存沿用题目配置，并分别限制在 100–10000 ms 和 16–1024 MiB；真实模型可选择不试跑。单次诊断受 `AI_MAX_DRY_RUN_CALLS` 限制（默认 `2`，`hint` 模式为 `1`）。
- 工具执行失败会以 `{"error": "code 不能为空"}` 回填给模型，并通过 `tool_result` 说明原因，不会让整个 SSE 流直接崩溃。

#### 2.3.6 SSE 事件设计

响应头固定包含 `Content-Type: text/event-stream`、`Cache-Control: no-cache` 与 `X-Accel-Buffering: no`。

| 事件 | `data` 结构 | 说明 |
| :--- | :--- | :--- |
| `tool_call` | `{"tool":"get_submission_context","args":{"submission_id":1002}}` | 工具调用参数；超长代码仅展示截断内容 |
| `tool_result` | `{"tool":"get_submission_context","summary":"获取到第1题提交，状态为 WA，耗时 34ms"}` | 工具执行摘要，包含判题状态与耗时 |
| `token` | `{"content": "..."}` | 模型或 Mock 诊断文本分片 |
| `done` | `{"cached": false, "mock": false, "mode": "fix", "provider": "deepseek", "model": "deepseek-chat", "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}` | 正常结束；流式末包通过 `stream_options={"include_usage": true}` 采集用量 |
| `error` | `{"code": 50302, "message": "...", "degraded": true}` | LLM 降级结束事件 |

#### 2.3.7 降级设计（50302）

| 场景 | 触发条件 | 行为 |
| :--- | :--- | :--- |
| 流式降级 | LLM 超时、限流、鉴权失败或连接失败 | 先输出至少一条基于 `failed_case` / `error_output` 的规则化 `token`，再发送 `error` 并关闭流 |
| 非流式降级 | 同上 | HTTP 200 + `code: 50302` + `degraded: true` |
| 降级不缓存 | 任意降级结果 | 不写 Redis，避免残缺结论被缓存 3600 秒 |
| 提交服务不可用 | 前置上下文读取失败 | 在开流前返回 HTTP 500 + `50001` |

当有效配置为真实模式而所选提供方缺少模型密钥时，`UnavailableBackend` 直接进入降级路径。模型客户端默认超时 25 秒，诊断可能执行多轮模型请求。提交详情与试跑客户端分别配置 5 秒和 20 秒超时。各项超时不能相加当作固定的诊断时长保证。

[本地故障注入](evidence/local-20261228/ai/README.md)中，模型替身返回 401、429 或保持静默时，流式与非流式接口均返回规则分析，未写入缓存。默认 25 秒客户端超时下，静默样本约 25.01 秒后才收到首个规则文本事件。应将用户等待首条建议的时间与收到 HTTP 响应头的时间分开统计。

#### 2.3.8 缓存设计

- Key：`oj:ai:cache:{sha256(f"{runtime_mode}:{diagnose_mode}:{model}:{problem_id}:{language}:{status}:{code.strip()}:{(user_question or '').strip()}:{fail_sig}:{err_sig}")}`；
- 流式与非流式响应共用同一份缓存，保存 `analysis`、`suggested_code`、`tool_trace`、`mock`、`mode` 和 `usage`。
- 缓存有效期为 3600 秒，仅在启用缓存、提交已到终态且没有历史消息时读写。只写入正常完成且分析非空的结果。Redis 读写失败时继续诊断。
- 首次请求可填充缓存。例如同一学生重新打开同一份错误提交，再次用相同模式、模型和问题发起诊断时，可以复用结果。修改代码、失败信息、提问或模式会影响缓存键。带历史消息的追问绕过缓存。
- 同一进程内，同键并发未命中时由一个请求负责推理，其他请求等待该结果。跟随请求超时或首个请求失败时会再查缓存、尝试接管。两轮后仍未取得结果且未接管时，诊断服务按 `50302` 降级。等待发生在开流前，可能先触及网关的响应头超时。不同进程之间没有共享这把锁。
- Redis 命中或复用并发结果时，流式返回 `token` 和 `done{cached:true}`，非流式返回 `cached:true`。本次没有新的模型开销，`usage` 仍可能包含原诊断用量。由跟随请求取得共享结果时，`cached:true` 也不能单独证明发生了 Redis 命中。

#### 2.3.9 服务治理与可观测性

- **服务发现模式**：`DISCOVERY_MODE=nacos|static`。Nacos 模式通过 HTTP v1 注册，空 namespace 不发送 `namespaceId`；每 5 秒心跳，`code==20404` 或非 200 时立即重新注册；发现下游时过滤 `healthy && enabled`，对多个可用服务地址轮询。云端多个判题副本共用一个注册入口，试运行请求由 `judge-lb` 转发。
- **内部鉴权与链路追踪**：下游请求统一携带 `X-Internal-Token`，透传 `X-Request-Id`，响应也回写该 ID。
- **健康检查**：`/health` 返回扁平 JSON；Redis 不可达时仍返回 HTTP 200 + `degraded`。
- **指标**：除基础 HTTP 指标外，暴露 `ai_diagnose_requests_total`、`ai_cache_hits_total`、`ai_llm_request_duration_seconds`、`ai_llm_degraded_total`、`ai_tool_calls_total` 与 `ai_llm_tokens_total{type="prompt"|"completion"}`。

#### 2.3.10 测试设计

下表列出 `services/ai-agent/tests/` 的测试设计。[本地 pytest 记录](evidence/local-20261228/ai/recorded/ai-agent-cases.log)中 61 项全部通过。另在[单进程并发实验](evidence/local-20261228/ai/recorded/reuse.json)中，同一用户的 10 次同键请求均读取提交详情，仅 1 次调用模型替身。缓存已有结果后，其他学生请求仍被拒绝，原用户修改提问则触发新的模型调用。

| 测试文件 | 覆盖点 |
| :--- | :--- |
| `test_diagnose_mock.py` | Mock 模式两次工具调用、完整 SSE、样例回退与 `expected_output` 省略 |
| `test_diagnose_validation.py` | 400/401/403/404/500 错误映射、越权不开流且不调沙箱、管理员例外 |
| `test_cache.py` | 缓存 Key 公式、终态读写、非终态跳过、命中后跳过 LLM |
| `test_llm_agent.py` | 多轮 Tool Calling、初始 Prompt 不含代码、最大轮次、流式/非流式降级 |
| `test_tools.py` | `submission_id` 一致性校验、语言/代码校验、题目限制沿用、可选期望输出 |
| `test_health_metrics.py` | `/health` 降级语义、必需指标与路由模板标签 |
| `test_nacos_discovery.py` | 注册/心跳字段、`public` 规范化、重注册、健康过滤与轮询 |
| `test_dynamic_llm_config.py` | Nacos `ai-agent-llm.json` 轮询热更新、`api_key_env` 解析、异常配置回退与 `GET /api/v1/ai/models` |

在[单服务换版实验](evidence/local-20261228/s9/README.md)中，临时版本仅改动 `app/narrative.py` 中的 Mock 诊断标题，先替换诊断进程，再恢复原版。[演练版响应](evidence/local-20261228/s9/results/B.json)中，`analysis` 出现版本标记，`tool_trace` 记录了读取上下文和沙箱试跑均成功。三阶段的 `mock=true`、`cached=false`、`degraded=false`，响应字段与类型保持一致。该验证针对进程级换版，未改变模型配置或触发镜像发布。

#### 2.3.11 配置项

| 变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `SERVICE_PORT` | `8082` | 进程监听端口 |
| `DISCOVERY_MODE` | 代码默认 `static` | `nacos` / `static`；Compose 模板使用 `nacos` |
| `PROBLEM_SERVICE_URL` / `JUDGE_SERVICE_URL` | 见 `.env.example` | static 模式下游地址 |
| `INTERNAL_API_TOKEN` | — | 内部接口令牌 |
| `REDIS_HOST/PORT/PASSWORD/DB` | — | 诊断缓存连接参数 |
| `LLM_DEFAULT_PROVIDER` | `deepseek` | 默认模型提供方，可通过请求或 Nacos 设置切换 |
| `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL` | 见 `.env.example` | DeepSeek 兼容端点的地址、密钥和模型 |
| `QWEN_BASE_URL`、`QWEN_API_KEY`、`QWEN_MODEL` | 见 `.env.example` | 通义千问兼容端点的地址、密钥和模型 |
| `LLM_TIMEOUT_SECONDS`、`LLM_MOCK_MODE` | `25`、`false` | 模型客户端超时秒数、是否使用模拟模式 |
| `AI_MAX_TOOL_ROUNDS`（可选） | `4` | 工具调用最大轮次（Compose 已透传） |
| `AI_MAX_DRY_RUN_CALLS`（可选） | `2` | 单次诊断沙箱试运行上限（`hint` 模式为 `1`，Compose 已透传） |
| `LLM_MAX_TOKENS`（可选） | `2048` | 单轮生成最大 Token 数（Compose 已透传） |

#### 2.3.12 扩展点

- 新增工具：在 `tools.py` 的 `TOOL_SCHEMAS` 增加定义，并在 `ToolExecutor.execute` 添加执行分支；业务编排和 SSE 协议无需改变。
- 更换模型供应商：支持通过 Nacos 配置中心 `ai-agent-llm.json` 在运行期动态新增或切换 OpenAI 兼容模型（`api_key_env` 引用环境变量名，5 秒轮询热更新，无需重启容器），同时前端可通过 `GET /api/v1/ai/models` 拉取模型列表并在请求体传 `provider` 按次切换。
- 流式返回结构化修复代码：当前 `suggested_code` 只出现在非流式响应；若要加入 `done` 事件，需同步升级接口契约与前端解析逻辑。

### 2.4 `judge-worker`（Python 3.11 / FastAPI + RabbitMQ Consumer）

**正式判题与试跑的区别。** `app/worker/consumer.py` 以 `prefetch_count=1` 和手动确认方式消费正式任务。`processor.py` 先回写 `JUDGING`，请求测试用例并调度沙箱，最后回写结果。`app/main.py` 的 HTTP 试跑入口直接运行一次指定输入。两条路径共享单个副本内的信号量 `Semaphore(JUDGE_CONCURRENCY)`，默认并发度为 1。试跑也可能占用正式任务的执行时间。

[本地判题服务测试](evidence/local-20261228/ai/recorded/judge-worker-cases.log)中 94 项均通过，包含 24 项沙箱测试，记录了 1 条 FastAPI 测试客户端弃用提示。测试直接在 Linux 上运行，覆盖 Python 执行、C++ 编译与运行、输出截断和临时目录清理等，容器总额度需在容器部署中另行核验。

**沙箱设计。** [执行器](../services/judge-worker/app/sandbox/runner.py)为每次评测分配独立的 `/tmp/oj_judge_` 前缀临时目录，在 `finally` 中清理。编译和执行子进程只显式设置 `PATH`、`HOME` 和 `TMPDIR`，其中后两项指向工作目录。运行时可能补充 `LC_CTYPE`。这项措施限制环境变量继承，容器内的进程和网络隔离仍有边界。

| 控制层次 | 具体实现 | 结果与边界 |
| :--- | :--- | :--- |
| 编译 | Python 使用 `py_compile`，C++ 使用 `g++`。两者都由 `prlimit` 限制 CPU、448 MiB 虚拟地址空间和 16 MiB 单文件大小。 | 编译失败或超时返回 `CE`。 |
| 运行 | 对单个用例同时限制 CPU、墙钟时间和地址空间。超时终止进程组。 | 设题目内存为 M MiB，Python 取 `max(M+64,192)`，C++ 取 `max(M+32,64)`。只有 M 不超过 448 时才对结果再取 448 的上限。 |
| 容器 | 默认内存限额 512 MiB，进程数限额 128。 | 所有进程共享容器总额度。题目接口允许较高的内存值，不代表当前容器有相应容量。 |
| 判定 | `os.wait4` 获取进程资源统计，结合内存峰值和分配失败信息判定 `MLE`。 | 峰值是实际观测值。分配请求被拒绝时，峰值可能低于题目限额。 |
| 输出 | 运行期单文件上限为 1 MiB。正式答案比对最多读取 1 MiB，展示用 stdout 最多保留 64 KiB，错误摘要最多 1 KiB。 | `comparator.py` 逐行去尾部空白比较。首个失败用例序号从 1 开始，提交接口对输入、预期、实际值各截断到 500 字符。 |

![判题沙箱资源限制与隔离流程](images/diagrams/sandbox_defense.png)

---

## 3. 前端功能与交互详细设计（`frontend`，Vue 3 + Vite）

### 3.1 页面结构与路由
| 路由路径 | 页面组件 | 核心功能 | 认证要求 |
| :--- | :--- | :--- | :--- |
| `/` | `ProblemListView.vue` | 题目列表展示、顶部登录/注册模态框（含 `student1` / `admin` 快捷填充） | 浏览免鉴权 |
| `/problems/:id` | `ProblemDetailView.vue` | 左侧题面与样例；右侧代码编辑器、`Idempotency-Key` 提交、提交结果轮询卡片 | 提交与轮询需 JWT |
| `/lists` | `ProblemListsView.vue` | 查看题单及分类，登录后可按通过状态跟踪练习进度 | 题单可浏览，个人进度需登录 |
| `/submissions` | `SubmissionsView.vue` | 查看个人提交历史，打开源码与结果详情 | 查询记录需 JWT |
| 侧边栏组件 | `AiDiagnoseDrawer.vue` | `AC` 时提供代码优化，其余终态提供诊断。支持「完整修复 / 启发提示」切换、多轮追问、`tool_call`/`tool_result` 步骤与 Token/耗时统计 | 需 JWT |

### 3.2 状态轮询与 SSE 增量解析交互逻辑
1. **判题结果轮询生命周期**：
   - 提交中通过 `submitting` 禁止重复点击。`submitCode` 每次新调用都会生成新的 `Idempotency-Key`，后端防重只覆盖复用同一键的请求。
   - 提交返回 `202` 拿到 `submission_id` 后，启动 `setInterval(..., 1000)` 轮询 `GET /api/v1/submissions/:id`；
   - 一旦收到终态（`status` 属于 `AC`/`WA`/`TLE`/`MLE`/`RE`/`CE`/`SE`）或组件触发 `onUnmounted` 卸载时，立即执行 `clearInterval` 销毁定时器，避免页面切换后产生无效请求泄漏。
2. **SSE `fetch` 流式解析容错**：
   - 调用 `POST /api/v1/ai/diagnose` 时先检查 `resp.ok` 与 `Content-Type`：若为 `application/json`（如网关熔断 `50301` 或 `401/403/429`），直接按信封提示错误卡片，不进入流解析；
   - 若为 `text/event-stream`，通过 `resp.body.getReader()` + `TextDecoder` 按 `\n\n` 切分事件块：
     - `tool_call` / `tool_result`：追加或更新步骤折叠卡片（若命中缓存无此类事件，直接跳过步骤区展示正文）；
     - `token`：增量拼接至 Markdown/文本预览区；
     - `error`：在正文下方高亮显示 `50302` 规则降级提示条；
     - `done`：结束加载态，标注模式、是否命中缓存/Mock 及输入输出 Token 用量（`hint` 模式隐藏「应用代码到编辑器」按钮）。
