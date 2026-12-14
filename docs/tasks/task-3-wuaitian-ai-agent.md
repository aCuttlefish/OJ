# 任务书 3：AI Debug Agent 微服务（武瑷恬）

> **致 AI Harness**：在开始写任何代码前，请先读完仓库根目录 `AGENTS.md` 和 `docs/03-api-contract.md`。本任务是课程 `+5%` 加分和答辩汇报的核心亮点，务必把“Agent 通过 Function Calling 跨微服务协同 + 沙箱实测验证”的真实闭环做扎实，而不是简单的 ChatGPT 套壳问答。

---

## 1. 基本信息与工作边界

- **负责人**：武瑷恬
- **Git 分支**：`feat/agent-wat`
- **允许修改的目录**：
  - `services/ai-agent/`
- **禁止修改的文件**：`docs/03-api-contract.md`、`deploy/*`、其他三人的 `services/*` 目录。

---

## 2. 需要实现的模块与功能（`services/ai-agent`，Python 3.11 + FastAPI，端口 `8082`）

### 2.1 治理、统一异常处理器与基础设施接入
1. **端口与环境变量**：进程固定监听 `SERVICE_PORT`（默认 `8082`）；Redis 读取 `REDIS_HOST/PORT/PASSWORD/DB`。
2. **双模服务发现与重试**：支持 `DISCOVERY_MODE=nacos|static`：
   - `nacos` 模式下把 `NACOS_NAMESPACE` 的 `"public"` 规范化为 `""`（`namespaceId` 为空时不传或传 `""`），读取 `NACOS_ADDR` 剥离可能的 `http://` 前缀，优先使用 `REGISTER_IP` 通过 Nacos HTTP v1（`POST /nacos/v1/ns/instance` 传裸 `serviceName=ai-agent`、`groupName=DEFAULT_GROUP`、`ephemeral=true`）注册 `ai-agent` 并配合 5s 后台心跳保活（`/beat` JSON 中必须完整包含 `ip`、`port`、`"cluster": "DEFAULT"`、`"serviceName": "DEFAULT_GROUP@@ai-agent"`、`"weight": 1`、`"scheduled": true`，遇到 `code == 20404` 或非 200 立即重新注册）；查询 `/instance/list` 遇到 HTTP `404` 视为空列表并过滤 `healthy && enabled`（`judge-worker` 可能有多个副本实例，注意轮询或随机挑选）；启动连接失败需内置重试；
   - `static` 模式下直接使用 `PROBLEM_SERVICE_URL` 和 `JUDGE_SERVICE_URL`。
3. 调用其他服务内部接口时，统一携带请求头 `X-Internal-Token: <INTERNAL_API_TOKEN>`，并透传 `X-Request-Id`。
4. **FastAPI 全局异常处理器（关键）**：必须覆盖 `RequestValidationError`（返回 HTTP `400` + `code: 40001`）、`StarletteHTTPException` 与通用 `Exception`，保证所有非流式错误严格返回契约 JSON 信封（不要吐出 FastAPI 默认 `422`）。
5. 暴露 `GET /health`（扁平 JSON，Redis 断开时返回 HTTP `200` `degraded`）和 `GET /metrics`（Prometheus 格式：必须包含 `http_requests_total{method, path, status}`、`http_request_duration_seconds{method, path}`，以及诊断请求量、缓存命中数、LLM 调用延迟与降级次数）。

### 2.2 AI Agent 工具集（Function Calling Tools）

在向大模型发起对话时，注册以下两个核心工具（Tools），并在 Prompt 中要求模型**必须先拉取提交上下文、定位问题后如果给出了修复代码或边界用例，必须调用沙箱试运行验证后再输出最终结论**：

1. **`get_submission_context(submission_id: int)`**
   - 内部请求 `GET http://<problem-submission>/internal/v1/submissions/{submission_id}/detail`
   - **防 Prompt 注入 IDOR 锁**：在工具执行函数内强制校验 `int(args["submission_id"]) == req.submission_id`（不匹配直接拒绝返回错误），并优先直接复用前置鉴权步骤已经拉取到的上下文字典，避免重复请求。
   - 返回题目描述、输入输出格式、时限/内存限制（`time_limit_ms`、`memory_limit_mb`）、用户语言和代码、判题状态、报错输出及首个失败用例（`failed_case`）。
2. **`run_dry_judge(language: str, code: str, stdin: str, expected_output: Optional[str] = None, time_limit_ms: int = 2000, memory_limit_mb: int = 256)`**
   - 内部请求 `POST http://<judge-worker>/internal/v1/judge/dry-run`（若无 `expected_output` 则传 `None` 或不传该字段，切勿把空字符串误当成期望输出；`time_limit_ms` / `memory_limit_mb` 尽量沿用上一步查到的题目限制）。
   - 把 AI 生成的修复代码或针对性构造的边界测试输入丢进真实判题沙箱跑一遍，拿到真实 `status`、`stdout`、`stderr`、`time_ms`、`memory_kb`。

### 2.3 核心接口：`POST /api/v1/ai/diagnose`

1. **请求参数与严格的前置校验顺序（严禁把 `403`/`404` 放进流生成器内！）**：
   - `user_question: Optional[str] = ""`（可选，允许缺省或 `null`，统一转 `""`）；`stream: bool = True`（可选，默认流式）。
   - **执行顺序（冻结）**：
     1. 校验请求头 `X-User-Id` 为正整数（缺失或非法返回 HTTP `401` JSON `40101`）；
     2. **在检查 Redis 缓存与创建 `StreamingResponse` 之前**，先调用 `get_submission_context(submission_id)` 拉取上下文：若提交不存在直接返回 HTTP `404` JSON `40401`；若 `detail["user_id"] != user_id and user_role != "admin"` 直接返回 HTTP `403` JSON `40301`；
     3. 只有通过归属权校验后，再处理缓存与流式响应。
2. **Redis 语义/内容缓存**：
   - 计算 `sha256(f"{detail['problem_id']}:{detail['language']}:{detail['status']}:{detail['code'].strip()}:{(user_question or '').strip()}")`，查询 Redis Key `oj:ai:cache:{sha256}`（TTL `3600s`），仅在提交处于终态（`AC/WA/TLE/RE/CE/SE`）时读/写缓存。
   - **写入内容与时机**：**仅当提交已达终态且本次非超时降级结果时**，将统一 JSON `{"analysis": ..., "suggested_code": ..., "tool_trace": ..., "mock": ...}` 写入缓存；命中缓存时，在流内直接输出 `token` 与 `done {"cached": true, "mock": ...}`（非流式直接返回 JSON），无需再调 LLM。
3. **双模运行（真实 LLM + 确定性 Mock 模式）**：
   - 当 `stream=true` 时，**在发起任何 LLM 或 `dry-run` 调用前**立即返回 `StreamingResponse`（附带 `Cache-Control: no-cache`、`X-Accel-Buffering: no`）。
   - 当 `LLM_MOCK_MODE=true` 时，不请求外网大模型，按标准顺序**发出 `get_submission_context` 的 `tool_call`/`tool_result`（复用前置拉取的上下文）并真实调用 `judge-worker` 的 `run_dry_judge` 工具接口**，然后流式输出结构化诊断结果。这样即使没有 API Key 或现场断网压测，也能完整演示工具调用闭环！
   - 当 `LLM_MOCK_MODE=false` 时，使用 `openai` 异步客户端（`AsyncOpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY, timeout=LLM_TIMEOUT_SECONDS)`）进行多轮 Tool Calling 循环（限制最大工具调用轮次 `max_rounds=4`，防止死循环）：**初始 Prompt 只向模型提供 `submission_id`、`user_question` 与工具定义（不要提前塞入题目与代码全文）**，确保大模型主动触发 `get_submission_context` 和 `run_dry_judge`；建议工具调用轮用 `stream=False`（或完整拼接分片 `delta.tool_calls` JSON），确认不再需要调用工具后的最终回复轮用 `stream=True` 实时输出 `token`。
4. **SSE 与非流式双响应格式（含 `50302` 降级协议）**：
   - 当 `stream=true` 时，返回 `StreamingResponse(..., media_type="text/event-stream")`，严格发送以下事件：
     - `event: tool_call` -> `{"tool": "...", "args": {...}}`
     - `event: tool_result` -> `{"tool": "...", "summary": "..."}`
     - `event: token` -> `{"content": "..."}`
     - `event: done` -> `{"cached": false, "mock": false}`
   - **超时与限流降级（冻结规范）**：
     - 如果云端 LLM 请求超时、鉴权失败或触发速率限制：
       - 若 `stream=true`：先发送至少一条 `event: token` 输出基于 `failed_case` 和 `error_output` 拼装的规则化诊断摘要，随后发送 `event: error`（`{"code": 50302, "message": "LLM服务超时或限流，已返回基础错因分析", "degraded": true}`）并正常结束流。
       - 若 `stream=false`：返回 HTTP `200` + `{ "code": 50302, "message": "llm degraded", "data": { "analysis": "...", "suggested_code": "", "tool_trace": [...], "cached": false, "mock": false, "degraded": true }, "request_id": "..." }`。

---

## 3. 关键工程避坑提醒（务必落实）

1. **SSE 工具调用过程不要吞掉**：
   - 如果用 OpenAI Stream 模式，第一轮模型返回的是 `tool_calls` 而不是正文文本。要把“正在调用哪个工具”和“沙箱返回了什么耗时结果”分别作为 `tool_call` 和 `tool_result` 事件推给前端，答辩演示时评委才能一眼看出来这是真正的 **Agent 跨服务闭环**。
2. **镜像瘦身**：
   - `requirements.txt` 只装 `fastapi`、`uvicorn`、`httpx`、`openai`、`redis`、`prometheus-client`、`pydantic` 等必要包，**严禁安装 `torch`、`transformers` 等重型机器学习库**。
3. **跨服务 HTTP 超时**：
   - 调用 `problem-submission` 设 `timeout=5.0s`，调用 `judge-worker/dry-run` 设 `timeout=20.0s`（预留 C++ `g++` 编译与 `Semaphore(1)` 排队时间），避免沙箱执行期间自身无限挂起或提前断连。

---

## 4. 必须交付的产物与自测清单

### 4.1 目录内必交文件
- `services/ai-agent/Dockerfile`（基于 `python:3.11-slim`，非 root 用户运行）
- `services/ai-agent/requirements.txt`
- `services/ai-agent/SOURCE_STRUCTURE.md`
- `services/ai-agent/DEFENSE_QA.md`

### 4.2 自动化验收命令（AI 必须运行并汇报输出）
1. `cd services/ai-agent && pytest -v`：
   - 至少覆盖：① Mock 下游 HTTP 服务，验证 `LLM_MOCK_MODE=true` 时完整触发 `get_submission_context` + `run_dry_judge` 两次工具调用；② 验证 SSE 输出包含 `tool_call`、`tool_result`、`token`、`done`；③ 验证非法参数返回 HTTP `400` + `code: 40001`、越权提交诊断返回 `40301`；④ 验证 Redis 缓存命中跳过 LLM；⑤ 验证 LLM 超时时按冻结协议触发 `50302` 降级而不崩溃。
2. `docker build -t oj-ai-agent:test ./services/ai-agent` 构建成功。

---

## 5. 拆解执行清单（按先后顺序勾选）

- [ ] **Step 1 服务骨架与双模发现**：切出 `feat/agent-wat`，搭建 FastAPI 框架、全局异常处理器、`/health`、`/metrics` 与 `DISCOVERY_MODE=nacos|static` 下游解析（含 `"public"`->`""` 与 `X-Internal-Token`）。
- [ ] **Step 2 两个微服务工具封装**：实现 `get_submission_context`（调 `problem-submission` 并做归属校验）与 `run_dry_judge`（调 `judge-worker`）。
- [ ] **Step 3 Mock 模式与 SSE 闭环**：先实现 `LLM_MOCK_MODE=true` 下的完整双工具调用 + SSE 事件流（`tool_call`、`tool_result`、`token`、`done`），确保脱离外网 Key 也能端到端跑通。
- [ ] **Step 4 真实 LLM 接入、缓存与降级**：接入 OpenAI 兼容异步客户端实现多轮 Tool Calling，加上终态 Redis 缓存及超时/限流时的 `50302` 降级输出。
- [ ] **Step 5 单测与交付文档**：跑通 `pytest -v` 与 Docker 镜像构建，生成 `SOURCE_STRUCTURE.md` 与 `DEFENSE_QA.md` 并提 PR 合入 `main`。
- [ ] **Step 6 录屏与文档交付**：完善 `docs/06-detailed-design.md` 中的 AI Agent 章节，协助刘罡甫补充 ATAM 定性分析，并在全链路跑通后策划录制 **15 分钟演示视频**（参考 `docs/05-deployment-guide.md` 第 4 节剧本）。
