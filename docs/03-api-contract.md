# 03 接口与消息契约（API & Message Contract）

> 定义各微服务之间的 REST 接口、SSE 事件流、RabbitMQ 消息体、Redis Key 规范与监控端点。

---

## 1. 服务拓扑与通信基准

| 服务名（Nacos 服务名） | 语言 | 容器端口（`SERVICE_PORT`） | 宿主机映射 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| `gateway-auth` | Go | `8080` | 是（`${GATEWAY_PORT:-8080}`） | 统一 API 网关与用户认证 |
| `problem-submission` | Go | `8081` | 仅内部/调试 | 题库、提交与数据库服务 |
| `ai-agent` | Python | `8082` | 仅内部/调试 | AI Debug Agent 与 SSE 编排 |
| `judge-worker` | Python | `8083` | **禁止直接映射** | 弹性判题沙箱（ECS-2 由 `judge-lb` 代理 `8083`） |

- **Docker 网络**：`oj-net`（bridge）；**监听规则**：进程内部固定监听 `SERVICE_PORT`，不读取宿主机映射端口变量。
- **服务发现**：`DISCOVERY_MODE=nacos|static`（`static` 时读 `PROBLEM_SERVICE_URL`、`AI_AGENT_SERVICE_URL`、`JUDGE_SERVICE_URL`）。
- **Nacos 基准**：`NACOS_GROUP=DEFAULT_GROUP`，`NACOS_NAMESPACE` 默认 `""`（代码中 `"public"` 统一规范化为 `""`）；`REGISTER_IP` 非空时优先作为注册 IP。
- **Go / Python 互通要点**：统一使用 `ephemeral=true`。Go 端（`nacos-sdk-go/v2`，gRPC `9848`）配置 `LogDir="/tmp/nacos/log"`、`CacheDir="/tmp/nacos/cache"`、`NotLoadCacheAtStart=true`；0 个健康实例时 `SelectInstances` 返回 error 并计入 `gobreaker`。Python 端（HTTP v1 `8848`）注册/查询/注销传裸服务名，心跳 `PUT /nacos/v1/ns/instance/beat` 的 JSON 需含 `ip`、`port`、`"cluster":"DEFAULT"`、`"serviceName":"DEFAULT_GROUP@@<service>"`、`"weight":1`、`"scheduled":true`，遇 `20404` 或非 200 立即重注册；查询遇 `404` 视为空列表并过滤 `healthy && enabled`；`NACOS_DEREGISTER_ON_EXIT=false` 时退出跳过注销。

---

## 2. 统一响应格式与错误码

非 SSE 接口统一返回 JSON 信封：

```json
{ "code": 0, "message": "ok", "data": {}, "request_id": "550e8400-e29b-41d4-a716-446655440000" }
```

| `code` | HTTP 状态 | 含义 | 适用场景 |
| :--- | :--- | :--- | :--- |
| `0` | `200/201/202` | 成功 | 正常响应（含 `dry-run` 执行完毕后的业务判题状态） |
| `40001` | `400` | 参数校验失败 | 缺字段、不支持的语言/模型 `provider`、代码超长 |
| `40101` | `401` | 未认证 / 令牌无效 | 缺 Bearer Token、JWT 无效、登录失败、缺非法 `X-User-Id` |
| `40301` | `403` | 权限不足 | 非管理员写题、越权查/诊他人提交、外部访问 `/internal/*`、内部令牌错误 |
| `40401` | `404` | 资源不存在 | 题目或提交记录不存在 |
| `40901` | `409` | 资源冲突 | 用户名重复、命中 `Idempotency-Key` |
| `42901` | `429` | 请求过于频繁 | 触发网关 Redis 60s 滑动窗口限流 |
| `50001` | `500` | 服务内部错误 | 数据库 / MQ 异常 |
| `50301` | `503` | 下游不可用 / 熔断 | 网关熔断器打开（如 `ai-agent` 宕机） |
| `50302` | `200`（SSE/JSON） | LLM 超时或降级 | `ai-agent` 内部捕获模型超时/限流后返回规则降级（不触发网关熔断） |

---

## 3. 安全认证、Header 透传与标准枚举

| 类别 | 规范说明 |
| :--- | :--- |
| 预置账号 | `admin` / `Admin@2026`（`role: "admin"`）；`student1` / `Student@2026`（`role: "user"`）；库内占位符 `__SEED_ON_BOOT__` 由网关启动时替换为 `bcrypt($2a$10$)` |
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
| `POST /api/v1/auth/register` | 免鉴权 | `gateway-auth` | `username` 3~64 字符，`password` >= 6 字符；成功返回 `201` |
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

- **注册 / 登录 / 当前用户**
  - `POST /api/v1/auth/register` Req: `{"username":"alice","password":"Password123"}` → Res (`201`): `{"id":3,"username":"alice","role":"user"}`
  - `POST /api/v1/auth/login` Req: `{"username":"student1","password":"Student@2026"}` → Res (`200`): `{"token":"<jwt>","user":{"id":2,"username":"student1","role":"user"}}`
  - `GET /api/v1/auth/me` → Res (`200`): `{"id":2,"username":"student1","role":"user"}`
- **题目查询与管理**
  - `GET /api/v1/problems?page=1&page_size=20&difficulty=Easy&keyword=sum`（`page_size` 上限 `100`，`keyword` 最长 `100` 字符且转义 `%`/`_`/`\`）→ Res (`200`):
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
      "id": 1001, "user_id": 2, "problem_id": 1, "language": "python", "code": "...",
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
  - **前置校验与开流顺序**（严禁颠倒）：
    1. 校验 `X-User-Id` 为正整数（否则 `401/40101`）；
    2. **查缓存与创建 SSE 响应前**先调 `GET /internal/v1/submissions/{id}/detail`：不存在返回 `404/40401`，非本人且非管理员返回 `403/40301`；
    3. 仅终态且 `history` 为空时查 Redis `oj:ai:cache:{sha256}`；
    4. `stream: true` 时在调 LLM 前立即返回 SSE 响应头（附加 `Cache-Control: no-cache`、`X-Accel-Buffering: no`）。初始 Prompt 不提前塞代码全文；模型调用 `get_submission_context` 时校验 `args["submission_id"] == req.submission_id` 并以 `<untrusted_student_code>` 标签隔离用户代码；`run_dry_judge` 上限 `AI_MAX_DRY_RUN_CALLS=2`（`hint` 模式为 `1`）。
  - Req（`user_question` 默认 `""`、`stream` 默认 `true`、`mode` 为 `"fix"|"hint"` 默认 `"fix"`、`history` 最多接收 10 条/保留最后 6 条且每条截断 2000 字符）:
    ```json
    { "submission_id": 1001, "user_question": "为什么会超时？", "stream": true, "mode": "fix", "provider": "deepseek", "history": [] }
    ```
  - **SSE 事件契约**（`Content-Type: text/event-stream`）:

| 事件名 | `data` 示例 | 说明 |
| :--- | :--- | :--- |
| `tool_call` | `{"tool":"get_submission_context","args":{"submission_id":1001}}` | 发起工具调用 |
| `tool_result` | `{"tool":"run_dry_judge","summary":"沙箱实测耗时 48ms，输出 9592"}` | 工具执行摘要 |
| `token` | `{"content":"你的代码使用了 O(N^2) 试除法..."}` | 增量文本分片 |
| `done` | `{"cached":false,"mock":false,"mode":"fix","provider":"deepseek","model":"deepseek-chat","usage":{"prompt_tokens":640,"completion_tokens":180,"total_tokens":820}}` | 正常结束 |
| `error` | `{"code":50302,"message":"LLM服务超时或限流，已返回基础错因分析","degraded":true}` | 降级结束（先发至少一条规则 `token`） |

  - **非流式响应（`stream: false`）**：正常返回 `code: 0`，`data` 含 `analysis`、`suggested_code`、`tool_trace`、`cached`、`mock`、`degraded`、`mode`、`provider`、`model`、`usage`；LLM 超时/限流时返回 HTTP `200` + `code: 50302` + `degraded: true`。若 `ai-agent` 进程不可达，网关熔断直接返回 HTTP `503` + `code: 50301`。

---

## 5. 内部服务间接口（须校验 `X-Internal-Token`）

| 方法与路径 | 提供方 | 调用方 | 核心规则与返回要点 |
| :--- | :--- | :--- | :--- |
| `GET /internal/v1/problems/:id/testcases` | `problem-submission` | `judge-worker` | 返回 `problem_id`、`time_limit_ms`、`memory_limit_mb`、`test_cases` |
| `GET /internal/v1/submissions/:id/detail` | `problem-submission` | `ai-agent` | 扁平返回题目详情、限制、`samples`、源码、状态、`error_output`、`failed_case` |
| `PUT /internal/v1/submissions/:id/status` | `problem-submission` | `judge-worker` | 仅 `status` 必填；`JUDGING` 仅改状态且不写缓存；`WA/TLE/RE` 填 1-based `failed_case`（超长截断 500 字符），`AC/CE/SE` 传 `null`；`SE` 未传 `total_cases` 保留原值；返回 `{"updated":true}` |
| `POST /internal/v1/judge/dry-run` | `judge-worker` | `ai-agent` | 入参 `language/code/stdin`（可选 `expected_output/time_limit_ms/memory_limit_mb`）；`code` 上限 `JUDGE_MAX_CODE_BYTES`（默认 `65536`）；不管判题结论如何均返回 HTTP `200` + `code: 0`，实际状态在 `data.status` |

*补充*：`problem-submission` 后台每 1 分钟扫描超过 5 分钟仍滞留于 `PENDING` 或 `JUDGING` 的记录，补偿置为 `SE` 并清理缓存。`dry-run` 返回 `data`: `{"status":"AC","stdout":"20\n","stderr":"","time_ms":28,"memory_kb":12800}`。

---

## 6. RabbitMQ、Redis 与监控端点契约

### 6.1 RabbitMQ 消息契约
- **Exchange / Queue / Routing Key**：`oj.judge.exchange`（`direct`）/ `oj.judge.queue` / `judge.task`；两端均设 `durable=True, auto_delete=False, exclusive=False, arguments=None`（严禁单端加死信参数以免 `406 PRECONDITION_FAILED`）。
- **Message Body (JSON, UTF-8)**：
  ```json
  { "submission_id": 1001, "problem_id": 1, "user_id": 2, "language": "python", "code": "...", "time_limit_ms": 2000, "memory_limit_mb": 256, "created_at": "2026-12-14T12:00:00Z" }
  ```
- **消费约束**：`prefetch_count=1`，终态回写成功后 `basic_ack`；回写临时失败时短间隔重试后再决定是否 `nack`。

### 6.2 Redis Key 命名契约

| Key 模式 | 用途 | TTL | 维护方 |
| :--- | :--- | :--- | :--- |
| `oj:problems:list:ver` / `oj:problems:list:v{ver}:...` | 题目列表版本号与分页缓存（写入 `INCR ver` 失效，含 `[0, 20%)` 抖动） | `60s`+抖动 | `problem-submission` |
| `oj:problem:{id}` | 题目详情缓存（不存在写 `__NOT_FOUND__`，TTL `30s`+抖动） | `300s`+抖动 | `problem-submission` |
| `oj:submission:{id}` | 终态提交结果缓存 | `120s` | `problem-submission` |
| `oj:idem:{user_id}:{key}` | 防重复提交幂等锁 | `30s` | `problem-submission` |
| `oj:ratelimit:{user_id}:{route_key}` | 网关用户级滑动窗口限流 | `60s` | `gateway-auth` |
| `oj:ai:cache:{sha256}` | 诊断结果缓存（哈希含 `runtime_mode:diagnose_mode:model`、题目、语言、状态、代码、提问、失败签名） | `3600s` | `ai-agent` |

### 6.3 公共监控端点（4 个服务必选）
- `GET /health`（豁免信封，返回扁平 JSON）：`{"status":"ok"|"degraded"|"down","service":"<name>","dependencies":{"<dep>":"ok"|"down"}}`。核心依赖（OpenGauss / RabbitMQ）不可达返回 HTTP `503`（`down`）；仅 Redis 不可达返回 HTTP `200`（`degraded`）。
- `GET /metrics`（Prometheus 文本格式）：必含 `http_requests_total{method,path,status}` 与 `http_request_duration_seconds{method,path}`（`path` 用路由模板）；`judge-worker` 另含 `oj_judge_tasks_total{status}`；`ai-agent` 另含 `ai_llm_tokens_total{type="prompt"|"completion"}` 及调用/降级/缓存计数。
