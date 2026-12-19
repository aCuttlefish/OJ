# ai-agent 对接清单（发群里用）

> 本文件是 `services/ai-agent` 与其它成员的唯一对接入口，内容全部以 `docs/03-api-contract.md` 为准，**没有新增或修改任何契约字段**。
> 需要我在群里说的话，直接复制第 1、2 节即可。

## 1. 需要另外三位确认的事项

### 1.1 陈宏伟（gateway-auth / frontend）

| 事项 | 我的实现假设 |
| :--- | :--- |
| 转发路径 | `POST /api/v1/ai/diagnose` → `ai-agent:8082` 同路径转发 |
| 必须注入的 Header | `X-User-Id`（字符串数字）、`X-User-Role`（`user`/`admin`）、`X-Request-Id` |
| 必须剥离的 Header | 客户端伪造的 `X-User-Id` / `X-User-Role` / `X-Internal-Token` |
| SSE 转发 | 网关必须 `FlushInterval: -1`（否则 token 会攒到最后一次性到达前端）；本服务已返回 `Cache-Control: no-cache` + `X-Accel-Buffering: no` |
| 限流 | `RATE_LIMIT_AI_PER_MIN=10`；注意一次诊断只算一次网关请求（内部工具调用不经过网关） |
| 熔断 | `ai-agent` 无响应头返回时由网关返回 `503` + `50301`；本服务降级时返回 **HTTP 200 + 50302**，不会被算作失败 |
| 前端事件消费 | `tool_call` → `tool_result` → `token` → `done`；降级时是 `token`（至少一条）→ `error`，**降级后不再发送 `done`** |

**已决策（2026-12-16）**：保持冻结契约，流式 `done` **不增加** `suggested_code`。前端按现有 `token` 文本展示诊断，不要求为“一键填入”修改 SSE 数据结构。

### 1.2 彭启诚（problem-submission）

| 事项 | 我的实现假设 |
| :--- | :--- |
| 被调用接口 | `GET /internal/v1/submissions/{id}/detail`，带 `X-Internal-Token` 与 `X-Request-Id` |
| 响应字段 | 使用 `data.id / user_id / problem_id / problem_title / problem_description / input_desc / output_desc / samples / time_limit_ms / memory_limit_mb / language / code / status / time_ms / memory_kb / passed_cases / total_cases / error_output / failed_case` |
| 不存在时 | HTTP `404` 或 `code: 40401` —— 两种我都识别为 `404 + 40401` 返回给前端 |
| 无失败用例时 | `failed_case` 必须是 `null`（不是 `{}`、不是 `""`） |
| 超时 | 我对该接口的超时是 **5s** |

**待彭启诚确认**：① 提交不存在时是否返回 HTTP 404 + `40401`；② `AC` / `CE` / `SE` 时 `failed_case` 是否固定为 `null`；③ detail 接口能否返回 `PENDING` / `JUDGING`。本模块已决策允许诊断非终态提交，但**不读不写缓存**；前端建议只在终态展示诊断入口。

### 1.3 刘罡甫（judge-worker / deploy）

| 事项 | 我的实现假设 |
| :--- | :--- |
| 被调用接口 | `POST /internal/v1/judge/dry-run`，带 `X-Internal-Token` 与 `X-Request-Id` |
| 请求字段 | `language`、`code`、`stdin`；`expected_output` **为空时不传该字段**；`time_limit_ms` / `memory_limit_mb` 缺省沿用题目限制 |
| 响应 | 无论 AC/WA/TLE/RE/CE 都返回 HTTP 200 + `code: 0`，结论在 `data.status`，诊断信息在 `data.stderr` |
| 超时 | 我对该接口的超时是 **20s**（预留 C++ 编译与排队） |
| 并发 | 我的 Mock 诊断与真实诊断都会真实调用该接口；单副本 `JUDGE_CONCURRENCY=1` 时演示可能排队 |

**待刘罡甫确认**：① dry-run 是否**独立于 RabbitMQ 消费循环**（我需要随时可直接调用，不依赖判题任务队列）；② `expected_output` 缺省或 `""` 时是否跳过输出比对。演示/录屏已决策使用 `--scale judge-worker=2`，本客户端会对健康副本轮询。

### 1.4 全组：LLM 配置

武瑷恬本地 `.env` 已完成真实模型配置，密钥不入库。2026-12-16 已使用项目的 `OpenAIBackend` 验证流式响应与 Function Calling 成功。

- 真机演示使用本地 `.env` 中的真实模型配置；
- 断网或无配额时切换 `LLM_MOCK_MODE=true`，仍可完整演示工具调用与真实沙箱验证；
- 任何录屏、日志和提交内容均不得显示 `LLM_API_KEY`。

## 2. 部署对接：compose 已就绪，**无需改动**

已核对仓库里的 `deploy/docker-compose.app.yml`，`ai-agent` 服务**已经定义好**，且与我的实现完全一致：

| compose 配置项 | 与我的实现对照 |
| :--- | :--- |
| `build.context: ../services/ai-agent` + `args.PIP_INDEX_URL` | ✅ 我的 `Dockerfile` 在 `services/ai-agent/`，且已声明 `ARG PIP_INDEX_URL` |
| `SERVICE_PORT: 8082` | ✅ 进程监听 `SERVICE_PORT`，默认 8082 |
| `DISCOVERY_MODE / NACOS_ADDR / NACOS_NAMESPACE / NACOS_GROUP / REGISTER_IP / NACOS_DEREGISTER_ON_EXIT` | ✅ 全部读取，命名一致 |
| `REDIS_HOST/PORT/PASSWORD/DB` | ✅ 一致 |
| `INTERNAL_API_TOKEN`、`PROBLEM_SERVICE_URL`、`JUDGE_SERVICE_URL` | ✅ 一致 |
| `LLM_BASE_URL / LLM_API_KEY / LLM_MODEL / LLM_TIMEOUT_SECONDS / LLM_MOCK_MODE` | ✅ 一致 |
| `ports: ${AI_AGENT_SERVICE_PORT:-8082}:8082`、`mem_limit: 512m` | ✅ 无需处理 |
| `depends_on: redis(healthy) / nacos(healthy)`、`networks: oj-net` | ✅ 无需处理 |
| 无 `command` 覆盖、无 `healthcheck` | ✅ 用镜像里的 `CMD` 与 `HEALTHCHECK`（打 `/health`） |

**结论：刘罡甫不需要为 `ai-agent` 改任何 compose 配置。**

需要注意的三点：

1. compose **没有**注入 `AI_MAX_TOOL_ROUNDS` / `AI_CACHE_ENABLED` / `LOG_LEVEL`，这三个在我这边都有默认值（`4` / `true` / `INFO`），不配置也能正常跑；
2. `LLM_MOCK_MODE` 默认 `false` 且 `LLM_API_KEY` 默认空 → 若既不填 Key 也不设 mock，我的服务会走 **50302 规则降级**（设计如此）。录屏/演示前记得检查 `.env`；
3. 云端双机时 `ai-agent` 只在 ECS-1 上跑（ECS-2 只跑 judge-worker），compose 里已用 `REGISTER_IP: ${ECS1_REGISTER_IP:-${REGISTER_IP:-}}` 处理了注册 IP。

## 3. 我这边已自测通过的验收项

| 验收项 | 结果 |
| :--- | :--- |
| `pytest -v`（49 个用例） | ✅ 全部通过 |
| Mock 模式双工具调用 + SSE 四类事件 | ✅ |
| 400/40001、401/40101、403/40301、404/40401 前置校验顺序 | ✅ |
| Redis 缓存命中跳过 LLM | ✅ |
| LLM 超时/限流 50302 降级（流式 + 非流式） | ✅ |
| `/health`（Redis 断开 → 200 degraded）、`/metrics` 必需指标 | ✅ |
| Nacos 注册 / 心跳 / 20404 重注册 / 实例过滤 / 轮询 | ✅ |
| `docker build -t oj-ai-agent:test ./services/ai-agent` | ✅ Docker Desktop 4.95.0 构建成功 |
| 构建镜像实启动 `/health`、`/metrics` | ✅ Redis 未启动时 200 degraded；必需指标存在 |
| 真实 LLM 流式响应与 Function Calling | ✅ 项目 `OpenAIBackend` 最小能力探针通过 |
