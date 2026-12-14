# 03 冻结接口与消息契约（Frozen API & Message Contract）

> **警告**：本文件是四个微服务并行开发的唯一事实来源（Single Source of Truth）。未经团队协商并合入 `main`，任何个人或 AI Harness 不得擅自修改字段名、状态枚举、队列名、Redis Key 或端口号。

---

## 1. 服务拓扑与通信基准

| 服务名（Nacos 服务名） | 责任人 | 语言 | 容器端口 | 对外暴露 | 说明 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `gateway-auth` | 陈宏伟 | Go | `8080` | 是 | 统一 API 网关与用户认证 |
| `problem-submission` | 彭启诚 | Go | `8081` | 仅内部/调试 | 题库、提交与数据库服务 |
| `ai-agent` | 武瑷恬 | Python | `8082` | 仅内部/调试 | AI Debug Agent 与 SSE 编排 |
| `judge-worker` | 刘罡甫 | Python | `8083` | **禁止宿主机映射** | 弹性判题沙箱（支持多副本扩容） |

- **Docker 网络**：`oj-net`（bridge）
- **Nacos 配置**：`NACOS_NAMESPACE=public`，`NACOS_GROUP=DEFAULT_GROUP`
- **服务发现双模式**：所有服务支持 `DISCOVERY_MODE=nacos|static`。当为 `static` 时，直接使用环境变量 `PROBLEM_SERVICE_URL`、`AI_AGENT_SERVICE_URL`、`JUDGE_SERVICE_URL`。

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
| `0` | `200` / `201` / `202` | 成功 | 正常业务响应 |
| `40001` | `400` | 参数校验失败 | 缺少必填字段、不支持的语言、代码超长 |
| `40101` | `401` | 未认证或令牌无效 | 缺少 Bearer Token、JWT 过期或签名错误 |
| `40301` | `403` | 权限不足 | 非管理员调用建题接口、外部请求 `/internal/*`、内部令牌错误 |
| `40401` | `404` | 资源不存在 | 题目 ID 或提交记录 ID 不存在 |
| `40901` | `409` | 资源冲突/重复操作 | 用户名已存在、命中 `Idempotency-Key` 重复提交 |
| `42901` | `429` | 请求过于频繁 | 触发网关令牌桶限流 |
| `50001` | `500` | 服务内部错误 | 数据库/MQ 异常 |
| `50301` | `503` | 下游服务不可用/已熔断 | 熔断器打开（如 `ai-agent` 不可达） |
| `50302` | `503` | LLM 超时或降级 | 大模型 API 超时或限流时返回降级提示 |

---

## 3. 安全认证与内部透传 Header

1. **JWT 规范**（`gateway-auth` 签发与校验）：
   - 算法：`HS256`，密钥读取 `JWT_SECRET`
   - Claims 字段：
     ```json
     {
       "sub": 2,
       "username": "student1",
       "role": "user",
       "exp": 1765800000
     }
     ```
     （`role` 取值为 `"user"` 或 `"admin"`，有效期默认 24 小时）
2. **网关向下游转发时必须注入以下 Header**（并覆盖外部伪造的同名 Header）：
   - `X-User-Id`: 字符串形式的数字 ID（如 `"2"`）
   - `X-Username`: 用户名（如 `"student1"`）
   - `X-User-Role`: `"user"` 或 `"admin"`
   - `X-Request-Id`: UUID 链路追踪 ID（若客户端未传则由网关生成）
3. **内部服务鉴权**：
   - 所有 `/internal/v1/*` 接口必须校验请求头 `X-Internal-Token` 是否等于环境变量 `INTERNAL_API_TOKEN`，不匹配直接返回 HTTP `403` + `code: 40301`。
   - `gateway-auth` 必须拦截所有外部发往 `/internal/*` 的路径，直接拒绝并返回 `40301`。

---

## 4. 冻结枚举值

- **判题状态 `status`**（严格全大写）：
  `PENDING`（等待判题）、`JUDGING`（判题中）、`AC`（通过）、`WA`（答案错误）、`TLE`（超时）、`RE`（运行错误）、`CE`（编译错误）、`SE`（系统内部错误）
- **编程语言 `language`**（严格全小写）：
  `python`、`cpp`
- **题目难度 `difficulty`**：
  `Easy`、`Medium`、`Hard`

---

## 5. 外部接口契约（均经 `gateway-auth :8080` 访问）

### 5.1 认证模块（`gateway-auth` 本地处理）

- **注册**：`POST /api/v1/auth/register`（免鉴权）
  - Request: `{ "username": "alice", "password": "Password123" }`
  - Response (`201`): `{ "code": 0, "message": "ok", "data": { "id": 3, "username": "alice", "role": "user" }, "request_id": "..." }`
- **登录**：`POST /api/v1/auth/login`（免鉴权）
  - Request: `{ "username": "student1", "password": "Student@2026" }`
  - Response (`200`): `{ "code": 0, "message": "ok", "data": { "token": "<jwt>", "user": { "id": 2, "username": "student1", "role": "user" } }, "request_id": "..." }`
- **当前用户信息**：`GET /api/v1/auth/me`（需 JWT）
  - Response (`200`): `{ "code": 0, "message": "ok", "data": { "id": 2, "username": "student1", "role": "user" }, "request_id": "..." }`

### 5.2 题库与提交模块（`gateway-auth` 转发至 `problem-submission :8081`）

- **题目列表**：`GET /api/v1/problems`（免鉴权）
  - Response (`200`):
    ```json
    {
      "code": 0,
      "message": "ok",
      "data": {
        "items": [
          { "id": 1, "title": "A + B Problem", "difficulty": "Easy", "time_limit_ms": 2000, "memory_limit_mb": 256 }
        ]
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
- **新增题目**：`POST /api/v1/problems`（需 JWT 且 `X-User-Role == "admin"`）
  - Request: `{ "title": "...", "difficulty": "Easy", "description": "...", "input_desc": "...", "output_desc": "...", "samples": [...], "test_cases": [...], "time_limit_ms": 2000, "memory_limit_mb": 256 }`
  - Response (`201`): `{ "code": 0, "message": "ok", "data": { "id": 6 }, "request_id": "..." }`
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
- **提交历史列表**：`GET /api/v1/submissions?problem_id=1&page=1&page_size=20`（需 JWT，默认返回当前用户的提交）
  - Response (`200`): `{ "code": 0, "message": "ok", "data": { "items": [...], "total": 12 }, "request_id": "..." }`
- **单条提交状态详情**：`GET /api/v1/submissions/:id`（需 JWT）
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

- **AI 错因诊断与验证**：`POST /api/v1/ai/diagnose`（需 JWT）
  - Request:
    ```json
    {
      "submission_id": 1001,
      "user_question": "为什么会超时？怎么改成能过的版本？",
      "stream": true
    }
    ```
  - 当 `stream: true` 时，返回 `Content-Type: text/event-stream`，按以下标准 SSE 事件格式输出：
    ```text
    event: tool_call
    data: {"tool": "get_submission_context", "args": {"submission_id": 1001}}

    event: tool_result
    data: {"tool": "get_submission_context", "summary": "获取到第5题提交，状态为 TLE，耗时 2005ms"}

    event: tool_call
    data: {"tool": "run_dry_judge", "args": {"language": "python", "stdin": "100000\n"}}

    event: tool_result
    data: {"tool": "run_dry_judge", "summary": "沙箱实测新方案耗时 48ms，输出 9592"}

    event: token
    data: {"content": "你的代码使用了 O(N^2) 试除法..."}

    event: done
    data: {"cached": false, "mock": false}
    ```
    如遇错误或超时降级，输出 `event: error` 后跟标准 JSON 错误对象并结束流。
  - 当 `stream: false` 时，返回标准 JSON 信封：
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
        "mock": false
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
   - Response (`200`): 在公开提交详情基础上补充 `problem_title`、`problem_description`、`input_desc`、`output_desc`。
3. **回写判题状态与结果（供 `judge-worker` 使用）**：
   `PUT /internal/v1/submissions/:id/status`
   - Request:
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

### 6.2 `judge-worker :8083` 提供的内部接口

1. **沙箱试运行接口（供 `ai-agent` 验证生成用例或修复代码）**：
   `POST /internal/v1/judge/dry-run`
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
     （若未传 `expected_output`，只要成功运行退出码为 0 即返回 `AC` 与实际 `stdout`）

---

## 7. RabbitMQ 消息契约

- **Exchange**：`oj.judge.exchange`（type: `direct`, `durable: true`）
- **Queue**：`oj.judge.queue`（`durable: true`）
- **Routing Key**：`judge.task`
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
| `oj:problems:list` | 题目列表缓存（JSON 字符串） | `60s` | `problem-submission` |
| `oj:problem:{id}` | 单个题目公开详情缓存 | `300s` | `problem-submission` |
| `oj:submission:{id}` | 已达终态的提交结果缓存 | `120s` | `problem-submission` |
| `oj:idem:{user_id}:{key}` | 防重复提交幂等锁 | `30s` | `problem-submission` |
| `oj:ratelimit:{user_id}:{route_key}` | 网关用户级限流窗口 | `60s` | `gateway-auth` |
| `oj:ai:cache:{sha256}` | 相同代码与问题诊断结果缓存 | `3600s` | `ai-agent` |

---

## 9. 公共监控端点（全部 4 个服务必选）

- `GET /health`：返回 HTTP `200`（服务健康）或 `503`（核心依赖断开），JSON 包含 `status`、`service`、`dependencies`。
- `GET /metrics`：暴露 Prometheus 文本格式指标（至少包含 `http_requests_total`、`http_request_duration_seconds`，`judge-worker` 额外建议包含 `oj_judge_tasks_total{status=...}`）。
