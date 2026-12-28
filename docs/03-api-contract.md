# 03 接口与消息契约（API & Message Contract）

> 定义各微服务之间的 REST 接口、SSE 事件流、RabbitMQ 消息体、Redis Key 规范与监控端点。

---

## 1. 服务拓扑与通信基准

| Nacos 服务名 | 实现 | 容器端口 | 默认宿主机映射 | 对外边界 |
| :--- | :--- | :--- | :--- | :--- |
| `gateway-auth` | Go | 8080 | `GATEWAY_PORT`，默认 8080 | API 网关与用户认证，前端 Nginx 将 API 请求转发至此 |
| `problem-submission` | Go | 8081 | `PROBLEM_SERVICE_PORT`，默认 8081 | 题库、提交和内部结果回写 |
| `ai-agent` | Python | 8082 | `AI_AGENT_SERVICE_PORT`，默认 8082 | 模型列表、诊断和 SSE 事件 |
| `judge-worker` | Python | 8083 | worker 仅在容器网络暴露，双机部署由 `judge-lb` 映射 8083 | 试跑、监控，正式任务走 RabbitMQ |

**网络边界。** 单机主编排使用 `oj-net`，独立判题节点使用 `judge-net`。进程读取 `SERVICE_PORT`。宿主机端口映射与公网放行是两项设置。题库和诊断服务依赖网关注入的身份头，部署时须限制直连这些端口的来源。云端访问规划见[双机部署](08-cloud-deployment.md)。

**发现和注册。** `DISCOVERY_MODE` 可选 `nacos` 或 `static`。静态模式直接使用 `PROBLEM_SERVICE_URL`、`AI_AGENT_SERVICE_URL`、`JUDGE_SERVICE_URL`。Nacos 默认组为 `DEFAULT_GROUP`，公共命名空间在接口中传空字符串或省略。服务优先使用配置的 `REGISTER_IP`，以临时实例注册。

- Go 网关通过 Nacos SDK 选择健康实例，轮询可用地址。无可用实例时本次代理失败，计入相应下游的熔断器。SDK 使用 gRPC 端口 9848，日志与缓存目录分别为 `/tmp/nacos/log`、`/tmp/nacos/cache`，启动时不加载旧缓存。
- Python 服务通过 Nacos HTTP v1（8848）注册和查询。心跳发送 `PUT /nacos/v1/ns/instance/beat`，包含分组服务名、IP、端口、集群及权重。失去注册时尝试重注册。双机部署中，判题副本共用 ECS-2 的代理地址，`NACOS_DEREGISTER_ON_EXIT=false` 可避免单个副本退出时注销共享入口。

## 2. 统一响应格式与错误码

业务接口的非流式响应采用下列 JSON 信封。`/health` 和 `/metrics` 另见第 6.3 节。

```json
{ "code": 0, "message": "ok", "data": {}, "request_id": "550e8400-e29b-41d4-a716-446655440000" }
```

| `code` | HTTP 状态 | 含义 | 适用场景 |
| :--- | :--- | :--- | :--- |
| `0` | `200/201/202` | 成功 | 正常响应（含 `dry-run` 执行完毕后的业务判题状态） |
| `40001` | `400` | 参数校验失败 | 缺字段、不支持的语言/模型 `provider`、代码超长 |
| `40101` | `401` | 未认证 / 令牌无效 | 缺 Bearer Token、JWT 无效、登录失败、缺少或非法 `X-User-Id` |
| `40301` | `403` | 权限不足 | 非管理员写题、越权查/诊他人提交、外部访问 `/internal/*`、内部令牌错误 |
| `40401` | `404` | 资源不存在 | 题目或提交记录不存在 |
| `40901` | `409` | 资源冲突 | 用户名重复、命中 `Idempotency-Key` |
| `42901` | `429` | 请求过于频繁 | 触发网关 Redis 60s 滑动窗口限流 |
| `50001` | `500` | 服务内部错误 | 数据库 / MQ 异常 |
| `50301` | `503` | 下游不可用 / 熔断 | 无健康实例、连接错误或熔断器已打开 |
| `50302` | `200`（SSE/JSON） | LLM 超时或降级 | 模型超时、限流或同键等待超限时返回规则建议，HTTP 200 不计入网关的 5xx 失败 |

---

## 3. 安全认证、Header 透传与标准枚举

| 类别 | 规范说明 |
| :--- | :--- |
| 预置账号 | `admin`（管理员）和 `student1`（学生）。库内占位符 `__SEED_ON_BOOT__` 由网关启动时替换为 bcrypt 哈希 |
| JWT 规范 | 算法 `HS256`，密钥 `JWT_SECRET`，有效期 `JWT_EXPIRE_HOURS`（默认 `24`）；Claims：`{"sub": 2, "username": "student1", "role": "user", "exp": 1765800000}`（Go 端用自定义 struct 避免 `RegisteredClaims.Subject` 类型冲突） |
| 网关 Header 清洗 | **所有路由**转发前先剥离外部伪造的 `X-User-Id`、`X-Username`、`X-User-Role`、`X-Internal-Token`；免鉴权白名单严格按 **`Method + Path`** 匹配 |
| 网关 Header 注入 | 鉴权通过后注入 `X-User-Id`、`X-Username`、`X-User-Role`、`X-Request-Id`；下游受保护 `/api/v1/*` 校验 `X-User-Id` 为正整数（否则 `40101`） |
| 内部接口鉴权 | 所有 `/internal/v1/*` 校验 `X-Internal-Token == INTERNAL_API_TOKEN`（不匹配返回 `40301`）；网关直接拦截外部 `/internal/*` 返回 `40301` |
| 判题状态 `status` | 全大写：`PENDING`、`JUDGING`、`AC`、`WA`、`TLE`、`MLE`、`RE`、`CE`、`SE` |
| 语言 / 难度 | `language` 全小写：`python`、`cpp`；`difficulty`：`Easy`、`Medium`、`Hard` |

---

## 4. 外部接口契约（经 `gateway-auth :8080`）

### 4.1 路由总览

| 方法与路径 | 鉴权 | 下游服务 | 限流 / 关键说明 |
| :--- | :--- | :--- | :--- |
| `POST /api/v1/auth/register` | 免鉴权 | `gateway-auth` | `username` 去除首尾空白后为 3–64 字节，`password` 为 6–72 字节。成功返回 `201` |
| `POST /api/v1/auth/login` | 免鉴权 | `gateway-auth` | 成功返回 `200` + JWT 与用户信息 |
| `GET /api/v1/auth/me` | JWT | `gateway-auth` | 返回当前登录用户信息 |
| `GET /api/v1/problems` | 免鉴权 | `problem-submission` | 支持 `page`/`page_size`/`difficulty`/`keyword` 服务端分页检索 |
| `GET /api/v1/problems/:id` | 免鉴权 | `problem-submission` | 公开详情，**不返回**隐藏 `test_cases` |
| `POST /api/v1/problems` | JWT + `admin` | `problem-submission` | 新增题目，请求体上限 `8 MiB`，返回 `201` |
| `GET /api/v1/problems/:id/admin` | JWT + `admin` | `problem-submission` | 返回完整题目（含隐藏 `test_cases`） |
| `PUT /api/v1/problems/:id` | JWT + `admin` | `problem-submission` | 更新题目并失效详情缓存、递增列表版本号 |
| `POST /api/v1/submissions` | JWT | `problem-submission` | 限流；支持 `Idempotency-Key`；异步返回 `202` |
| `GET /api/v1/submissions` | JWT | `problem-submission` | 当前用户提交历史，支持 `problem_id`/`page`/`page_size` |
| `GET /api/v1/submissions/:id` | JWT | `problem-submission` | 校验本人或管理员；无失败用例时 `failed_case: null` |
| `GET /api/v1/ai/models` | JWT | `ai-agent` | 返回可用模型列表与默认配置（不含密钥） |
| `POST /api/v1/ai/diagnose` | JWT | `ai-agent` | 限流；支持 SSE / JSON、`fix`/`hint`、多轮追问与 `provider` |

### 4.2 认证、题库与提交接口载荷

下文的成功示例展示信封内的 `data` 字段。提交接口返回 202 表示数据库已记录本次提交且消息发布已确认。客户端可凭 `submission_id` 轮询结果。可选的 `Idempotency-Key` 仅对同一用户重复使用的同一键防重，30 秒内重复使用返回 HTTP 409 和 `40901`。不同键可以提交相同代码。

- **注册 / 登录 / 当前用户**
  - `POST /api/v1/auth/register` Req: `{"username":"alice","password":"Password123"}` → Res (`201`): `{"id":3,"username":"alice","role":"user"}`
  - `POST /api/v1/auth/login` Req: `{"username":"student1","password":"<password>"}` → Res (`200`): `{"token":"<jwt>","user":{"id":2,"username":"student1","role":"user"}}`
  - `GET /api/v1/auth/me` → Res (`200`): `{"id":2,"username":"student1","role":"user"}`
- **题目查询与管理**
  - `GET /api/v1/problems?page=1&page_size=20`（`page_size` 上限 `100`，可选 `difficulty` 与 `keyword`，其中关键词最长 `100` 字符且转义 `%`/`_`/`\`）→ Res (`200`):
    ```json
    { "items": [{ "id": 1, "title": "A + B Problem", "difficulty": "Easy", "time_limit_ms": 2000, "memory_limit_mb": 256 }], "total": 106, "page": 1, "page_size": 20, "total_pages": 6 }
    ```
  - `GET /api/v1/problems/:id` → Res (`200`): `{ "id": 1, "title": "...", "difficulty": "Easy", "description": "...", "input_desc": "...", "output_desc": "...", "samples": [{"input":"1 2\n","output":"3\n"}], "time_limit_ms": 2000, "memory_limit_mb": 256 }`
  - `POST /api/v1/problems` & `PUT /api/v1/problems/:id`：校验 `difficulty`、`time_limit_ms`（默认 `2000`，范围 `1~60000`）、`memory_limit_mb`（默认 `256`，范围 `16~4096`），Req 含 `title/difficulty/description/input_desc/output_desc/samples/test_cases/time_limit_ms/memory_limit_mb`，Res `data: {"id": 6}`。
  - `GET /api/v1/problems/:id/admin`：返回结构同公开详情，额外包含 `"test_cases": [...]`。
- **代码提交与查询**
  - `POST /api/v1/submissions`（可选 Header `Idempotency-Key`）Req: `{"problem_id":1,"language":"python","code":"a, b = map(int, input().split())\nprint(a + b)"}` → Res (`202`): `{"submission_id":1001,"status":"PENDING"}`
  - `GET /api/v1/submissions?problem_id=1&page=1&page_size=20` → Res (`200`, 按 `id DESC`): `{"items":[{"id":1001,"problem_id":1,"problem_title":"A + B Problem","language":"python","status":"AC","time_ms":28,"memory_kb":13200,"passed_cases":5,"total_cases":5,"created_at":"2026-12-14T12:00:00Z"}],"total":12}`
  - `GET /api/v1/submissions/:id`（`failed_case.case_index` 为 **1-based**，无失败用例时固定为 `null`）→ Res (`200`):
    ```json
    {
      "id": 1002, "user_id": 2, "problem_id": 1, "language": "python", "code": "...",
      "status": "WA", "time_ms": 34, "memory_kb": 14320, "passed_cases": 2, "total_cases": 5,
      "error_output": "",
      "failed_case": { "case_index": 3, "input": "1000000000 1000000000\n", "expected": "2000000000", "actual": "1999999999" },
      "created_at": "2026-12-14T12:00:00Z", "updated_at": "2026-12-14T12:00:01Z"
    }
    ```

### 4.3 AI Debug Agent 接口（`ai-agent :8082`）

- **可用模型列表**：`GET /api/v1/ai/models`（需 JWT，绝不返回 API Key）
  ```json
  {
    "default_provider": "deepseek", "mock_mode": false, "config_source": "nacos",
    "models": [
      { "id": "deepseek", "label": "DeepSeek Chat", "model": "deepseek-chat", "available": true },
      { "id": "qwen", "label": "通义千问 Qwen-Plus", "model": "qwen-plus", "available": true }
    ]
  }
  ```
  `DISCOVERY_MODE=nacos` 时，`ai-agent` 每 5 秒轮询 Nacos 配置中心 `ai-agent-llm.json`（`DEFAULT_GROUP`），通过 `api_key_env` 引用环境变量名实现零重启热更新。

- **AI 错因诊断**：`POST /api/v1/ai/diagnose`（需 JWT；可选 `provider` 指定模型，未知值返回 `40001`）
  1. 校验请求体和身份头。`X-User-Id` 应为正整数，否则返回 HTTP 401 和 `40101`。按 `provider` 选择模型，省略或传 `auto` 时使用默认提供方。
  2. 查缓存和创建 SSE 响应前，先调用 `GET /internal/v1/submissions/{id}/detail`。不存在返回 404，非本人且非管理员返回 403，详情服务异常返回 500。
  3. 缓存启用、提交已到终态且历史为空时查 Redis。命中时复用分析。未命中时，同进程同键的并发请求可等待首个请求的结果，等待可能发生在 SSE 开流之前。
  4. 发起新推理的流式请求先发送 SSE 响应头，再调用模型。`get_submission_context` 检查工具参数中的提交编号并复用前置详情。真实模型按需调用 `run_dry_judge`，完整修复默认最多试跑 2 次，启发提示最多 1 次。
  5. `user_question` 缺省或为 `null` 时归一化为空串，`stream` 默认为 `true`，`mode` 默认为 `fix`，也可选 `hint`。历史最多接收 10 条，保留最后 6 条非空消息，每条最多 2000 字符。示例请求如下。

    ```json
    { "submission_id": 1002, "user_question": "为什么答案不对？", "stream": true, "mode": "fix", "provider": "deepseek", "history": [] }
    ```

**SSE 事件契约**（`Content-Type: text/event-stream`）

以下以提交 `1002` 的 WA 结果示例说明事件。`done` 和 `error` 分别代表正常结束和异常结束。

| 事件名 | `data` 示例 | 说明 |
| :--- | :--- | :--- |
| `tool_call` | `{"tool":"get_submission_context","args":{"submission_id":1002}}` | 发起工具调用 |
| `tool_result` | `{"tool":"get_submission_context","summary":"获取到第1题提交，状态为 WA，耗时 34ms"}` | 工具执行摘要 |
| `token` | `{"content":"第 3 个用例的实际输出比预期少 1，请检查求和后的处理。"}` | 增量文本分片 |
| `done` | `{"cached":false,"mock":false,"mode":"fix","provider":"deepseek","model":"deepseek-chat","usage":{"prompt_tokens":640,"completion_tokens":180,"total_tokens":820}}` | 正常结束。Mock 模式可省略 `provider` 和 `model` |
| `error` | `{"code":50302,"message":"LLM服务超时或限流，已返回基础错因分析","degraded":true}` | 降级结束（先发至少一条规则 `token`） |

**非流式响应。** `stream: false` 时，成功返回 `code: 0`。`data` 包括 `analysis`、`suggested_code`、`tool_trace`、`cached`、`mock`、`degraded`、`mode` 和 `usage`，真实模型还可返回 `provider` 与 `model`。模型降级时返回 HTTP 200、`code: 50302` 和 `data.degraded: true`。网关无法连接诊断进程或熔断时，在开流前返回 HTTP 503 和 `50301`。

**用量口径。** `cached: true` 可表示复用了 Redis 结果或同进程请求的共享结果。此时 `usage` 可能包含原诊断用量，不能再次算作本次模型消耗。流式复用结果通过 `token` 和 `done` 返回，不重放工具调用。

---

## 5. 内部服务间接口（须校验 `X-Internal-Token`）

| 方法与路径 | 提供方 | 调用方 | 核心规则与返回要点 |
| :--- | :--- | :--- | :--- |
| `GET /internal/v1/problems/:id/testcases` | `problem-submission` | `judge-worker` | 返回 `problem_id`、`time_limit_ms`、`memory_limit_mb`、`test_cases` |
| `GET /internal/v1/submissions/:id/detail` | `problem-submission` | `ai-agent` | 扁平返回题目详情、限制、`samples`、源码、状态、`error_output`、`failed_case` |
| `PUT /internal/v1/submissions/:id/status` | `problem-submission` | `judge-worker` | 仅 `status` 必填。`JUDGING` 只更新状态和时间。`WA/TLE/MLE/RE` 可携带 `failed_case`，序号从 1 开始，字段最长 500 字符。`AC/CE/SE` 清空失败用例。终态未提供用例总数或传零时保留原值。成功更新时 `updated=true`，已有终态时 `updated=false` |
| `POST /internal/v1/judge/dry-run` | `judge-worker` | `ai-agent` | 入参 `language/code/stdin`（可选 `expected_output/time_limit_ms/memory_limit_mb`）；`code` 上限 `JUDGE_MAX_CODE_BYTES`（默认 `65536`）；不管判题结论如何均返回 HTTP `200` + `code: 0`，实际状态在 `data.status` |

`problem-submission` 每分钟扫描一次，对超过 5 分钟未更新的 `PENDING` 或 `JUDGING` 记录补偿置为 `SE` 并清理缓存。单次试跑不回写正式提交。`expected_output` 缺省或为空字符串时不比较答案，此时 `AC` 仅表示该输入执行成功。`dry-run` 的 `data` 示例为 `{"status":"AC","stdout":"20\n","stderr":"","time_ms":28,"memory_kb":12800}`。

---

## 6. RabbitMQ、Redis 与监控端点契约

### 6.1 RabbitMQ 消息契约
- **Exchange / Queue / Routing Key**：`oj.judge.exchange`（`direct`）/ `oj.judge.queue` / `judge.task`；两端均设 `durable=True, auto_delete=False, exclusive=False, arguments=None`（严禁单端加死信参数以免 `406 PRECONDITION_FAILED`）。
- **Message Body (JSON, UTF-8)**：
  ```json
  { "submission_id": 1001, "problem_id": 1, "user_id": 2, "language": "python", "code": "...", "time_limit_ms": 2000, "memory_limit_mb": 256, "created_at": "2026-12-14T12:00:00Z" }
  ```
- **消费约束**：每个消费者设 `prefetch_count=1`，正常回写后手动确认。处理器报告需要重试时，首次投递的消息退回队列一次，已重投的消息再次失败后不再入队。非 JSON 对象等无效载荷记录错误并确认丢弃。条件回写防止覆盖已有终态，不保证任务只执行一次。

### 6.2 Redis Key 命名契约

| Key 模式 | 用途 | TTL | 维护方 |
| :--- | :--- | :--- | :--- |
| `oj:problems:list:ver` | 新增或修改题目时用 `INCR` 递增版本 | 无显式 TTL | `problem-submission` |
| `oj:problems:list:v{ver}:...` | 列表分页缓存，版本变化后旧键自然过期 | 60 s + 抖动 | `problem-submission` |
| `oj:problem:{id}` | 题目详情缓存（不存在写 `__NOT_FOUND__`，TTL `30s`+抖动） | `300s`+抖动 | `problem-submission` |
| `oj:submission:{id}` | 终态提交结果缓存 | 120 s + 抖动 | `problem-submission` |
| `oj:idem:{user_id}:{key}` | 防重复提交幂等锁 | `30s` | `problem-submission` |
| `oj:ratelimit:{user_id}:{route_key}` | 网关用户级滑动窗口限流 | `60s` | `gateway-auth` |
| `oj:ai:cache:{sha256}` | 诊断结果缓存（哈希含 `runtime_mode:diagnose_mode:model`、题目、语言、状态、代码、提问、失败签名） | `3600s` | `ai-agent` |

题目详情、空值占位、列表分页和终态提交的过期时间均附加基础 TTL 的 `[0, 20%)` 随机抖动。关键词检索绕过分页缓存。

### 6.3 健康与监控端点

`GET /health` 以扁平 JSON 返回 `status`、`service` 和 `dependencies`。以下检查各自独立，不能用网关的一次响应判定全部服务健康。

| 服务 | 检查范围 | 依赖异常时 |
| :--- | :--- | :--- |
| `gateway-auth` | openGauss、Redis | 数据库异常返回 503 和 `down`，仅 Redis 异常返回 200 和 `degraded` |
| `problem-submission` | openGauss、RabbitMQ、Redis | 数据库或消息通道异常返回 503 和 `down`，仅 Redis 异常返回 200 和 `degraded` |
| `ai-agent` | Redis、启用时的 Nacos 注册状态 | 依赖异常返回 200 和 `degraded`。该端点不探测模型是否能成功推理 |
| `judge-worker` | RabbitMQ 消费者连接状态 | 断开时返回 503 和 `down` |

- `GET /metrics`（Prometheus 文本格式）：必含 `http_requests_total{method,path,status}` 与 `http_request_duration_seconds{method,path}`（`path` 用路由模板）；`judge-worker` 另含 `oj_judge_tasks_total{status}`；`ai-agent` 另含 `ai_llm_tokens_total{type="prompt"|"completion"}` 及调用/降级/缓存计数。
