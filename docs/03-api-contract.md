# 03 接口与消息契约（API & Message Contract）

> 本文件定义各微服务之间的 REST 接口、SSE 事件流、RabbitMQ 消息体、Redis Key 规范与监控端点。

---

## 1. 服务拓扑与通信基准

| 服务名（Nacos 服务名） | 语言 | 容器内部监听端口 (`SERVICE_PORT`) | 对外宿主机映射 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| `gateway-auth` | Go | `8080` | 是（`${GATEWAY_PORT:-8080}`） | 统一 API 网关与用户认证 |
| `problem-submission` | Go | `8081` | 仅内部/调试 | 题库、提交与数据库服务 |
| `ai-agent` | Python | `8082` | 仅内部/调试 | AI Debug Agent 与 SSE 编排 |
| `judge-worker` | Python | `8083` | **禁止直接映射宿主机端口** | 弹性判题沙箱（支持多副本扩容；云端 ECS-2 由 `judge-lb` 代理 `8083`） |

- **Docker 网络**：`oj-net`（bridge）
- **Nacos 配置**：
  - `NACOS_GROUP=DEFAULT_GROUP`
  - `NACOS_NAMESPACE` **默认为空字符串 `""`**（Nacos 2.x 默认 `public` 命名空间的真实 ID 为 `""`；各服务代码若读到 `"public"` 必须自动转换为 `""`）。
  - `REGISTER_IP`：可选环境变量；非空时优先作为注册到 Nacos 的实例 IP（华为云双机场景使用）。
- **Nacos 2.3.2 Go / Python 互通细则**：
  - Go 端（`nacos-sdk-go/v2`，gRPC `port+1000=9848`）与 Python 端（HTTP v1 `8848`）统一使用 `ephemeral=true`、`groupName=DEFAULT_GROUP`，`namespaceId` 为空时**不传或传 `""`**；Go SDK 必须显式设置 `LogDir: "/tmp/nacos/log"`、`CacheDir: "/tmp/nacos/cache"`、`NotLoadCacheAtStart: true`（注意 `SelectInstances` 在 0 个健康实例时返回 `error`，需转入网关 `gobreaker` 失败计数）；
  - Python 端 `POST /nacos/v1/ns/instance`、`GET /nacos/v1/ns/instance/list` 与 `DELETE /nacos/v1/ns/instance` 的 query 参数均传裸服务名 `serviceName=<service>`、`groupName=DEFAULT_GROUP`、`ephemeral=true`；而 `PUT /nacos/v1/ns/instance/beat` 的 `beat` JSON 必须完整包含 `ip`、`port`、`"cluster": "DEFAULT"`（不能用 `"clusterName"`）、`"serviceName": "DEFAULT_GROUP@@<service>"`、`"weight": 1`、`"scheduled": true`，若返回 `code == 20404` 或非 200 须立即重新调用 `POST /nacos/v1/ns/instance` 注册；查询 `/instance/list` 遇到 HTTP `404` 视为空列表并过滤 `healthy && enabled`；读取 `NACOS_ADDR` 时剥离可能存在的 `http://` 前缀；当 `NACOS_DEREGISTER_ON_EXIT=false` 时退出跳过注销。
- **服务发现模式**：所有服务支持 `DISCOVERY_MODE=nacos|static`。当为 `static` 时，直接使用环境变量 `PROBLEM_SERVICE_URL`、`AI_AGENT_SERVICE_URL`、`JUDGE_SERVICE_URL`。
- **端口读取规则**：所有微服务进程内部固定监听 `SERVICE_PORT`（默认对应上表容器端口），禁止读取 `GATEWAY_PORT`/`PROBLEM_SERVICE_PORT` 等宿主机映射变量作为监听端口。

---

## 2. 统一响应格式与错误码

### 2.1 标准 JSON 信封（非 SSE 接口均须遵守）

```json
{
  "code": 0,
  "message": "ok",
  "data": {},
  "request_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

### 2.2 标准业务错误码表

| `code` | HTTP 状态码 | 含义 | 适用场景 |
| :--- | :--- | :--- | :--- |
| `0` | `200` / `201` / `202` | 成功 | 正常业务响应（包含 `dry-run` 沙箱正常运行完毕后返回的业务判题状态） |
| `40001` | `400` | 参数校验失败 | 缺少必填字段、不支持的语言、代码超长、FastAPI 参数校验失败 |
| `40101` | `401` | 未认证或令牌无效 | 缺少 Bearer Token、JWT 过期或签名错误、登录用户名或密码错误、下游缺少/非法 `X-User-Id` |
| `40301` | `403` | 权限不足 | 非管理员建题、查看/诊断他人提交、外部请求 `/internal/*`、内部令牌错误 |
| `40401` | `404` | 资源不存在 | 题目 ID 或提交记录 ID 不存在 |
| `40901` | `409` | 资源冲突/重复操作 | 用户名已存在、命中 `Idempotency-Key` 重复提交 |
| `42901` | `429` | 请求过于频繁 | 触发网关 Redis 60 秒计数窗口限流 |
| `50001` | `500` | 服务内部错误 | 数据库/MQ 异常 |
| `50301` | `503` | 下游服务不可用/已熔断 | 网关熔断器打开（如 `ai-agent` 宕机或不可达） |
| `50302` | `200`（SSE `error` / non-stream） | LLM 超时或降级 | `ai-agent` 内部捕获云端大模型超时/限流后触发规则降级（绝不返回 503 以免误触发网关熔断） |

---

## 3. 安全认证与内部透传 Header

1. **预置演示账号**：
   - `admin` / `Admin@2026`（`role: "admin"`）
   - `student1` / `Student@2026`（`role: "user"`）
   - 数据库初始化脚本写入初始占位密码 `__SEED_ON_BOOT__`，由 `gateway-auth` 启动时幂等替换为标准 `bcrypt($2a$10$)` 哈希。
2. **JWT 规范**（`gateway-auth` 签发与校验）：
   - 算法：`HS256`，密钥读取 `JWT_SECRET`，有效期读取 `JWT_EXPIRE_HOURS`（默认 `24` 小时）。
   - Claims 字段（Go 端请使用自定义 Struct 定义 `Sub int64`、`Username string`、`Role string`、`Exp int64`，避免和标准 `RegisteredClaims.Subject` 字符串类型冲突）：
     ```json
     {
       "sub": 2,
       "username": "student1",
       "role": "user",
       "exp": 1765800000
     }
     ```
3. **网关 Header 清洗与注入**：
   - 在**所有路由（包括免鉴权的公开路由）**进入代理前，`gateway-auth` 必须先剥离客户端可能伪造的 `X-User-Id`、`X-Username`、`X-User-Role`、`X-Internal-Token`；
   - 免鉴权路由必须严格按 **`Method + Path`** 匹配（例如仅放行 `GET /api/v1/problems`，绝不能放行 `POST /api/v1/problems`）；
   - 鉴权通过后注入：
     - `X-User-Id`: 字符串形式的数字 ID（如 `"2"`）
     - `X-Username`: 用户名（如 `"student1"`）
     - `X-User-Role`: `"user"` 或 `"admin"`
     - `X-Request-Id`: UUID 链路追踪 ID（若客户端未传则由网关生成）
   - 下游所有需用户鉴权的 `/api/v1/*` 接口必须校验 `X-User-Id` 为正整数，若缺失或格式非法一律返回 HTTP `401` + `code: 40101`。
4. **内部服务鉴权**：
   - 所有 `/internal/v1/*` 接口必须校验请求头 `X-Internal-Token` 是否等于环境变量 `INTERNAL_API_TOKEN`，不匹配直接返回 HTTP `403` + `code: 40301`。
   - `gateway-auth` 必须拦截所有外部发往 `/internal/*` 的路径，直接拒绝并返回 HTTP `403` + `code: 40301`。

---

## 4. 标准枚举值

- **判题状态 `status`**（严格全大写）：
  `PENDING`（等待判题）、`JUDGING`（判题中）、`AC`（通过）、`WA`（答案错误）、`TLE`（超时）、`MLE`（内存超限）、`RE`（运行错误）、`CE`（编译错误）、`SE`（系统内部错误）
- **编程语言 `language`**（严格全小写）：
  `python`、`cpp`
- **题目难度 `difficulty`**：
  `Easy`、`Medium`、`Hard`

---

## 5. 外部接口契约（均经 `gateway-auth :8080` 访问）

### 5.1 认证模块（`gateway-auth` 本地处理）

- **注册**：`POST /api/v1/auth/register`（免鉴权；校验规则：`username` 长度 `3~64` 字符，`password` 长度 `>= 6` 字符）
  - Request: `{ "username": "alice", "password": "Password123" }`
  - Response (`201`): `{ "code": 0, "message": "ok", "data": { "id": 3, "username": "alice", "role": "user" }, "request_id": "..." }`
- **登录**：`POST /api/v1/auth/login`（免鉴权）
  - Request: `{ "username": "student1", "password": "Student@2026" }`
  - Response (`200`): `{ "code": 0, "message": "ok", "data": { "token": "<jwt>", "user": { "id": 2, "username": "student1", "role": "user" } }, "request_id": "..." }`
- **当前用户信息**：`GET /api/v1/auth/me`（需 JWT）
  - Response (`200`): `{ "code": 0, "message": "ok", "data": { "id": 2, "username": "student1", "role": "user" }, "request_id": "..." }`

### 5.2 题库与提交模块（`gateway-auth` 转发至 `problem-submission :8081`）

- **题目列表（服务端分页与搜索）**：`GET /api/v1/problems?page=1&page_size=20&difficulty=Easy&keyword=sum`（免鉴权）
  - 可选 Query 参数：`page`（默认 `1`）、`page_size`（默认 `20`，上限 `100`）、`difficulty`（`Easy` / `Medium` / `Hard`）、`keyword`（最长 100 字符，支持题号/标题不区分大小写模糊匹配，自动转义 `%`/`_`/`\`）。
  - Response (`200`):
    ```json
    {
      "code": 0,
      "message": "ok",
      "data": {
        "items": [
          { "id": 1, "title": "A + B Problem", "difficulty": "Easy", "time_limit_ms": 2000, "memory_limit_mb": 256 }
        ],
        "total": 106,
        "page": 1,
        "page_size": 20,
        "total_pages": 6
      },
      "request_id": "..."
    }
    ```
- **题目详情**：`GET /api/v1/problems/:id`（免鉴权；**禁止返回隐藏 `test_cases`**）
  - Response (`200`):
    ```json
    {
      "code": 0,
      "message": "ok",
      "data": {
        "id": 1,
        "title": "A + B Problem",
        "difficulty": "Easy",
        "description": "...",
        "input_desc": "...",
        "output_desc": "...",
        "samples": [{ "input": "1 2\n", "output": "3\n" }],
        "time_limit_ms": 2000,
        "memory_limit_mb": 256
      },
      "request_id": "..."
    }
    ```
- **新增题目**：`POST /api/v1/problems`（需 JWT 且 `X-User-Role == "admin"`；请求体上限 `8 MiB`；校验 `difficulty` 须属于 `Easy`/`Medium`/`Hard`，`time_limit_ms` 缺省默认 `2000`（范围 `1~60000`），`memory_limit_mb` 缺省默认 `256`（范围 `16~4096`））
  - Request: `{ "title": "...", "difficulty": "Easy", "description": "...", "input_desc": "...", "output_desc": "...", "samples": [...], "test_cases": [...], "time_limit_ms": 2000, "memory_limit_mb": 256 }`
  - Response (`201`): `{ "code": 0, "message": "ok", "data": { "id": 6 }, "request_id": "..." }`
- **读取完整题目（含隐藏测试点）**：`GET /api/v1/problems/:id/admin`（需 JWT 且 `X-User-Role == "admin"`）
  - Response (`200`): `{ "code": 0, "message": "ok", "data": { ...problem, "test_cases": [...] }, "request_id": "..." }`
- **更新题目与测试点**：`PUT /api/v1/problems/:id`（需 JWT 且 `X-User-Role == "admin"`；请求体上限 `8 MiB`；校验规则同新增；成功后删除 `oj:problem:{id}` 并递增 `oj:problems:list:ver`）
  - Response (`200`): `{ "code": 0, "message": "ok", "data": { "id": 6 }, "request_id": "..." }`
- **提交代码**：`POST /api/v1/submissions`（需 JWT；支持可选请求头 `Idempotency-Key`）
  - Request:
    ```json
    {
      "problem_id": 1,
      "language": "python",
      "code": "a, b = map(int, input().split())\nprint(a + b)"
    }
    ```
  - Response (`202`):
    ```json
    {
      "code": 0,
      "message": "accepted",
      "data": { "submission_id": 1001, "status": "PENDING" },
      "request_id": "..."
    }
    ```
- **提交历史列表**：`GET /api/v1/submissions?problem_id=1&page=1&page_size=20`（需 JWT，仅返回当前用户 `X-User-Id` 的提交；`problem_id` 可选，不传则查全部；按 `id DESC` 倒序排列；`page` 默认 `1`，`page_size` 默认 `20` 且上限 `100`）
  - Response (`200`):
    ```json
    {
      "code": 0,
      "message": "ok",
      "data": {
        "items": [
          {
            "id": 1001,
            "problem_id": 1,
            "problem_title": "A + B Problem",
            "language": "python",
            "status": "AC",
            "time_ms": 28,
            "memory_kb": 13200,
            "passed_cases": 5,
            "total_cases": 5,
            "created_at": "2026-12-14T12:00:00Z"
          }
        ],
        "total": 12
      },
      "request_id": "..."
    }
    ```
- **单条提交状态详情**：`GET /api/v1/submissions/:id`（需 JWT；服务端须校验 `submission.user_id == X-User-Id || X-User-Role == "admin"`，否则返回 `40301`）
  - 注意：`failed_case.case_index` 为 **1-based** 编号（从 `1` 开始）；当无失败用例（如 `PENDING`/`JUDGING`/`AC`/`CE`/`SE`）时，`failed_case` 固定返回 `null`。
  - Response (`200`):
    ```json
    {
      "code": 0,
      "message": "ok",
      "data": {
        "id": 1001,
        "user_id": 2,
        "problem_id": 1,
        "language": "python",
        "code": "...",
        "status": "WA",
        "time_ms": 34,
        "memory_kb": 14320,
        "passed_cases": 2,
        "total_cases": 5,
        "error_output": "",
        "failed_case": {
          "case_index": 3,
          "input": "1000000000 1000000000\n",
          "expected": "2000000000",
          "actual": "1999999999"
        },
        "created_at": "2026-12-14T12:00:00Z",
        "updated_at": "2026-12-14T12:00:01Z"
      },
      "request_id": "..."
    }
    ```

### 5.3 AI Debug Agent 模块（`gateway-auth` 转发至 `ai-agent :8082`）

- **获取可用模型列表与当前默认配置**：`GET /api/v1/ai/models`（需 JWT，不返回任何 API Key）
  - Response (`200`):
    ```json
    {
      "code": 0,
      "message": "ok",
      "data": {
        "default_provider": "deepseek",
        "mock_mode": false,
        "config_source": "nacos",
        "models": [
          { "id": "deepseek", "label": "DeepSeek Chat", "model": "deepseek-chat", "available": true },
          { "id": "qwen", "label": "通义千问 Qwen-Plus", "model": "qwen-plus", "available": true }
        ]
      },
      "request_id": "..."
    }
    ```
  - 动态热更新：当 `DISCOVERY_MODE=nacos` 时，`ai-agent` 默认每 5 秒轮询 Nacos 配置中心的 `ai-agent-llm.json`（`group=DEFAULT_GROUP`），推荐通过 `api_key_env` 引用环境变量名，避免在控制台存放明文密钥；修改配置后无需重启容器即可生效。

- **AI 错因诊断与验证**：`POST /api/v1/ai/diagnose`（需 JWT；可选字段 `provider` 指定模型提供方如 `"deepseek"` / `"qwen"`，留空跟随默认配置，未知值返回 `40001`）
  - **前置校验与流启动顺序（严禁颠倒，防止 IDOR 越权绕过与流开始后无法返回 403/404 HTTP 状态码）**：
    1. 校验 `X-User-Id` 为正整数（否则 HTTP `401` + `40101`）；
    2. **在检查 Redis 缓存与创建 SSE `StreamingResponse` 之前**，先调用 `GET /internal/v1/submissions/{submission_id}/detail`：若不存在直接返回 HTTP `404` JSON `40401`；若 `detail.user_id != X-User-Id && X-User-Role != "admin"` 直接返回 HTTP `403` JSON `40301`；
    3. 仅当提交已达终态（`AC/WA/TLE/MLE/RE/CE/SE`）且非多轮追问（`history` 为空）时检查 Redis 缓存 `oj:ai:cache:{sha256}`（Key 计算公式：`sha256(f"{runtime_mode}:{diagnose_mode}:{model}:{problem_id}:{language}:{status}:{code.strip()}:{(user_question or '').strip()}:{fail_sig}:{err_sig}")`，存入统一 JSON `{"analysis": "...", "suggested_code": "...", "tool_trace": [...], "mock": false, "mode": "fix", "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}` 供流式/非流式共用）；
    4. 若 `stream: true`，**在发起任何 LLM 或 `dry-run` 调用前**立即返回 `StreamingResponse`（附加 `Cache-Control: no-cache`、`X-Accel-Buffering: no`）。命中缓存时在生成器内直接输出 `token` + `done {"cached": true, "mock": ..., "mode": ..., "usage": ...}`；未命中缓存时运行工具调用流程（初始 Prompt 仅向模型传 `submission_id`、`user_question` 与工具定义而不提前塞入源码全文，待模型调用 `get_submission_context` 时工具执行器强制校验 `args["submission_id"] == req.submission_id` 防 Prompt 注入越权并用 `<untrusted_student_code>` 标签隔离用户代码，随后按需联动 `run_dry_judge`，默认上限 `AI_MAX_DRY_RUN_CALLS=2`，`hint` 模式上限 `1`）。
  - Request（`user_question` 可选默认 `""`；`stream` 可选默认 `true`；`mode` 可选 `"fix"` | `"hint"` 默认 `"fix"`；`history` 可选多轮历史，最多接收 10 条、实际保留最后 6 条非空消息，每条内容截断至 2000 字符）:
    ```json
    {
      "submission_id": 1001,
      "user_question": "为什么会超时？怎么改成能过的版本？",
      "stream": true,
      "mode": "fix",
      "history": []
    }
    ```
  - 当 `stream: true` 时，返回 `Content-Type: text/event-stream`，按以下标准 SSE 事件格式输出：
    ```text
    event: tool_call
    data: {"tool": "get_submission_context", "args": {"submission_id": 1001}}

    event: tool_result
    data: {"tool": "get_submission_context", "summary": "获取到第5题提交，状态为 TLE，耗时 1005ms"}

    event: tool_call
    data: {"tool": "run_dry_judge", "args": {"language": "python", "stdin": "100000\n"}}

    event: tool_result
    data: {"tool": "run_dry_judge", "summary": "沙箱实测新方案耗时 48ms，输出 9592"}

    event: token
    data: {"content": "你的代码使用了 O(N^2) 试除法..."}

    event: done
    data: {"cached": false, "mock": false, "mode": "fix", "usage": {"prompt_tokens": 640, "completion_tokens": 180, "total_tokens": 820}}
    ```
  - **LLM 超时/限流降级协议**：
    - 当 `stream: true` 时：`ai-agent` 先发送至少一条 `event: token` 输出基于 `failed_case`/`error_output` 拼装的规则化诊断摘要，随后发送 `event: error`（`{"code": 50302, "message": "LLM服务超时或限流，已返回基础错因分析", "degraded": true}`）并关闭流。
    - 当 `stream: false` 时：返回 HTTP `200` + `{ "code": 50302, "message": "llm degraded", "data": { "analysis": "...", "suggested_code": "", "tool_trace": [...], "cached": false, "mock": false, "degraded": true, "mode": "fix", "usage": { "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0 } }, "request_id": "..." }`。
    - 若 `ai-agent` 本身宕机未返回响应头，由 `gateway-auth` 熔断器直接返回 HTTP `503` + `{"code": 50301, ...}`。
  - 正常 `stream: false` 返回标准 JSON 信封：
    ```json
    {
      "code": 0,
      "message": "ok",
      "data": {
        "analysis": "...",
        "suggested_code": "...",
        "tool_trace": [
          { "tool": "get_submission_context", "status": "ok" },
          { "tool": "run_dry_judge", "status": "ok", "time_ms": 48 }
        ],
        "cached": false,
        "mock": false,
        "degraded": false,
        "mode": "fix",
        "usage": { "prompt_tokens": 640, "completion_tokens": 180, "total_tokens": 820 }
      },
      "request_id": "..."
    }
    ```

---

## 6. 内部服务间接口契约（均须校验 `X-Internal-Token`）

### 6.1 `problem-submission :8081` 提供的内部接口

1. **拉取题目隐藏测试用例（供 `judge-worker` 判题使用）**：
   `GET /internal/v1/problems/:id/testcases`
   - Response (`200`):
     ```json
     {
       "code": 0,
       "message": "ok",
       "data": {
         "problem_id": 1,
         "time_limit_ms": 2000,
         "memory_limit_mb": 256,
         "test_cases": [
           { "input": "1 2\n", "output": "3\n" }
         ]
       },
       "request_id": "..."
     }
     ```
2. **拉取完整提交上下文（供 `ai-agent` 工具调用使用）**：
   `GET /internal/v1/submissions/:id/detail`
   - Response (`200`，扁平结构，包含题目限制供 `run_dry_judge` 使用):
     ```json
     {
       "code": 0,
       "message": "ok",
       "data": {
         "id": 1001,
         "user_id": 2,
         "problem_id": 5,
         "problem_title": "Count Primes（区间质数统计）",
         "problem_description": "...",
         "input_desc": "...",
         "output_desc": "...",
         "samples": [{ "input": "10\n", "output": "4\n" }],
         "time_limit_ms": 1000,
         "memory_limit_mb": 256,
         "language": "python",
         "code": "...",
         "status": "TLE",
         "time_ms": 1005,
         "memory_kb": 14320,
         "passed_cases": 5,
         "total_cases": 6,
         "error_output": "",
         "failed_case": {
           "case_index": 6,
           "input": "200000\n",
           "expected": "17984",
           "actual": ""
         }
       },
       "request_id": "..."
     }
     ```
3. **回写判题状态与结果（供 `judge-worker` 使用）**：
   `PUT /internal/v1/submissions/:id/status`
   - **部分更新与参数规则**：
     - 仅 `status` 为必填字段，其余所有字段均允许省略或传零值（Go Gin 端**严禁**对数值或字符串结果字段加 `binding:"required"`）；
     - `JUDGING` 状态请求体示例：`{ "status": "JUDGING" }`。服务端仅更新 `status = 'JUDGING'` 与 `updated_at`，**禁止覆盖 `total_cases`、`passed_cases` 等已有字段**，且**禁止写入 Redis 缓存**；
     - `WA`、`TLE`、`RE` 三种失败终态**均必须在首个失败用例处停止并填充 `failed_case`**（1-based `case_index`，超长字段截断至 500 字符；`TLE`/`RE` 时 `actual` 填已捕获 stdout 或 `""`），`AC`/`CE`/`SE` 传 `failed_case: null`；若为 `SE` 且未传/`total_cases == 0`，保留数据库已有 `total_cases`；
     - 当进入终态后，数据库 `failed_case_json` 无失败用例存 `""`（查询层跳过 `json.Unmarshal` 返回 `"failed_case": null`）；写入 Redis `oj:submission:{id}` 时**必须序列化回查 OpenGauss 后的完整 `GET /api/v1/submissions/:id` `data` 对象**（含 `id`、`user_id`、`problem_id`、`language`、`code`、`created_at`、`updated_at`），或直接删除该缓存 Key 让下次读取回源。
   - Request（终态示例）:
     ```json
     {
       "status": "WA",
       "time_ms": 34,
       "memory_kb": 14320,
       "passed_cases": 2,
       "total_cases": 5,
       "error_output": "",
       "failed_case": {
         "case_index": 3,
         "input": "1000000000 1000000000\n",
         "expected": "2000000000",
         "actual": "1999999999"
       }
     }
     ```
   - Response (`200`): `{ "code": 0, "message": "ok", "data": { "updated": true }, "request_id": "..." }`
  - **超时补偿扫描**：`problem-submission` 后台每 1 分钟扫描超过 5 分钟仍处于 `PENDING` 或 `JUDGING` 的记录，将其状态置为 `SE` 并清理对应缓存。

### 6.2 `judge-worker :8083` 提供的内部接口

1. **沙箱试运行接口（供 `ai-agent` 验证生成用例或修复代码）**：
   `POST /internal/v1/judge/dry-run`
   - 字段规则：`stdin` 可选（默认 `""`）；`expected_output` 可选（未传、`null` 或空字符串 `""` 时均跳过输出比对，只要进程退出码为 `0` 即返回 `AC`）；`time_limit_ms` 可选（默认读 `JUDGE_DEFAULT_TIME_MS=2000`）；`memory_limit_mb` 可选（默认读 `JUDGE_DEFAULT_MEMORY_MB=256`）。
   - `code` 长度上限：与外部提交接口一致，按环境变量 `JUDGE_MAX_CODE_BYTES`（默认 `65536`）校验；`code` 为空或超限时返回 HTTP `400` + `code: 40001`（`judge-worker` 容器 Compose 编排须同步注入该环境变量，防止 LLM 生成的超长代码撑爆 512MB 判题容器）。
   - 状态码规则：无论被测代码跑出 `AC`、`WA`、`TLE`、`RE` 还是 `CE`，接口均返回 **HTTP `200` + `code: 0`**，实际判题结论在 `data.status`，编译或运行报错在 `data.stderr`。
   - Request:
     ```json
     {
       "language": "python",
       "code": "n = int(input())\nprint(n * 2)",
       "stdin": "10\n",
       "expected_output": "20\n",
       "time_limit_ms": 2000,
       "memory_limit_mb": 256
     }
     ```
   - Response (`200`):
     ```json
     {
       "code": 0,
       "message": "ok",
       "data": {
         "status": "AC",
         "stdout": "20\n",
         "stderr": "",
         "time_ms": 28,
         "memory_kb": 12800
       },
       "request_id": "..."
     }
     ```

---

## 7. RabbitMQ 消息契约

- **Exchange**：`oj.judge.exchange`（`type="direct"`, `durable=True`, `auto_delete=False`, `arguments=None`）
- **Queue**：`oj.judge.queue`（`durable=True`, `auto_delete=False`, `exclusive=False`, `arguments=None`）
- **Routing Key**：`judge.task`
  *(两端 Go/Python 声明时必须严格使用上述完全一致的参数，禁止额外附加死信参数以免触发 `406 PRECONDITION_FAILED`)*
- **Message Body (JSON, UTF-8)**：
  ```json
  {
    "submission_id": 1001,
    "problem_id": 1,
    "user_id": 2,
    "language": "python",
    "code": "a, b = map(int, input().split())\nprint(a + b)",
    "time_limit_ms": 2000,
    "memory_limit_mb": 256,
    "created_at": "2026-12-14T12:00:00Z"
  }
  ```
- **消费约束**：`judge-worker` 必须设置 `prefetch_count = 1`，并在将终态回写 `problem-submission` 成功后执行 `basic_ack`；若数据库回写临时失败，应短间隔重试后再决定是否 `nack`（避免死循环无限重入队）。

---

## 8. Redis Key 命名契约

| Key 模式 | 用途 | TTL | 维护方 |
| :--- | :--- | :--- | :--- |
| `oj:problems:list:ver` / `oj:problems:list:v{ver}:...` | 题目列表版本号及分页缓存（写入时 `INCR ver` 实现逻辑失效，TTL 含 `[0, 20%)` 抖动） | `60s`（+抖动） | `problem-submission` |
| `oj:problem:{id}` | 单个题目公开详情缓存（不存在时写入 `__NOT_FOUND__` 空值占位符，TTL `30s`+抖动防穿透） | `300s`（+抖动） | `problem-submission` |
| `oj:submission:{id}` | 已达终态的提交结果缓存 | `120s` | `problem-submission` |
| `oj:idem:{user_id}:{key}` | 防重复提交幂等锁 | `30s` | `problem-submission` |
| `oj:ratelimit:{user_id}:{route_key}` | 网关用户级限流窗口 | `60s` | `gateway-auth` |
| `oj:ai:cache:{sha256}` | 诊断结果缓存（哈希含 `runtime_mode:diagnose_mode:model`、题目、语言、状态、代码、提问及失败用例/报错签名，仅终态且非追问写入） | `3600s` | `ai-agent` |

---

## 9. 公共监控端点（全部 4 个服务必选）

- `GET /health`：**豁免标准信封，直接返回扁平 JSON**：
  `{ "status": "ok" | "degraded" | "down", "service": "<service_name>", "dependencies": { "<dep>": "ok" | "down" } }`。各服务核心依赖（`gateway-auth` 的 OpenGauss、`problem-submission` 的 OpenGauss/RabbitMQ、`judge-worker` 的 RabbitMQ）不可达返回 HTTP `503`（`down`）；仅可降级依赖（`gateway-auth`/`problem-submission`/`ai-agent` 中的 Redis）不可达时返回 HTTP `200`（`degraded`）。
- `GET /metrics`：暴露 Prometheus 文本格式指标：基础指标必须包含 `http_requests_total{method, path, status}` 与 `http_request_duration_seconds{method, path}`（其中 `path` 使用路由模板如 `/api/v1/submissions/:id`，严禁使用原始 ID 导致指标基数爆炸）；`judge-worker` 额外包含 `oj_judge_tasks_total{status=...}`；`ai-agent` 额外包含 `ai_llm_tokens_total{type="prompt"|"completion"}`。
