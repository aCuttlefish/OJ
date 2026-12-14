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

### 2.1 治理与基础设施接入
1. 支持 `DISCOVERY_MODE=nacos|static`：
   - `nacos` 模式下注册 `ai-agent` 到 Nacos（端口 `8082`），并通过 Nacos 动态解析 `problem-submission` 和 `judge-worker` 的服务地址（**注意**：`judge-worker` 可能有多个副本实例，需支持从健康实例列表中选一个可用实例）；
   - `static` 模式下直接使用 `PROBLEM_SERVICE_URL` 和 `JUDGE_SERVICE_URL`。
2. 调用其他服务内部接口时，统一携带请求头 `X-Internal-Token: <INTERNAL_API_TOKEN>`，并透传 `X-Request-Id`。
3. 暴露 `GET /health`（检查 Redis 与服务状态）和 `GET /metrics`（Prometheus 格式，统计诊断请求量、缓存命中数、LLM 调用延迟与降级次数）。

### 2.2 AI Agent 工具集（Function Calling Tools）

在向大模型发起对话时，注册以下两个核心工具（Tools），并在 Prompt 中要求模型**必须先拉取提交上下文、定位问题后如果给出了修复代码或边界用例，必须调用沙箱试运行验证后再输出最终结论**：

1. **`get_submission_context(submission_id: int)`**
   - 内部请求 `GET http://<problem-submission>/internal/v1/submissions/{submission_id}/detail`
   - 返回题目描述、输入输出格式、用户语言和代码、判题状态、报错输出及首个失败用例（`failed_case`）。
2. **`run_dry_judge(language: str, code: str, stdin: str, expected_output: str = "")`**
   - 内部请求 `POST http://<judge-worker>/internal/v1/judge/dry-run`
   - 把 AI 生成的修复代码或针对性构造的边界测试输入丢进真实判题沙箱跑一遍，拿到真实 `status`、`stdout`、`stderr`、`time_ms`、`memory_kb`。

### 2.3 核心接口：`POST /api/v1/ai/diagnose`

1. **Redis 语义/内容缓存**：
   - 计算 `sha256(f"{submission_id}:{user_question.strip()}")`，查询 Redis Key `oj:ai:cache:{sha256}`（TTL `3600s`）。
   - 如果命中缓存且该提交已达终态，直接流式回放缓存结果（SSE `done` 事件中标记 `"cached": true`），不重复消耗 LLM Token。
2. **双模运行（真实 LLM + 确定性 Mock 模式）**：
   - 当 `LLM_MOCK_MODE=true` 时，不请求外网大模型，按标准顺序**真实调用上述两个微服务工具接口**（`get_submission_context` 和 `run_dry_judge`），然后输出结构化、高质量的流式诊断结果。这样即使没有 API Key 或现场断网压测，也能完整演示工具调用闭环！
   - 当 `LLM_MOCK_MODE=false` 时，使用 `openai` 异步客户端（`AsyncOpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY, timeout=LLM_TIMEOUT_SECONDS)`）进行多轮 Tool Calling 循环（限制最大工具调用轮次 `max_rounds=4`，防止死循环）。
3. **SSE 与非流式双响应格式**：
   - 当请求体 `"stream": true`（默认）时，返回 `StreamingResponse(..., media_type="text/event-stream")`，严格发送以下事件：
     - `event: tool_call` -> `{"tool": "...", "args": {...}}`
     - `event: tool_result` -> `{"tool": "...", "summary": "..."}`
     - `event: token` -> `{"content": "..."}`
     - `event: done` -> `{"cached": false, "mock": false}`
     - `event: error` -> `{"code": 50302, "message": "..."}`
   - 当请求体 `"stream": false` 时，返回标准 JSON 信封（含 `analysis`、`suggested_code`、`tool_trace`、`cached`、`mock`）。
4. **超时与限流降级**：
   - 如果云端 LLM 请求超时、鉴权失败或触发速率限制，不要直接返回 500 堆栈给前端；应捕获异常，优先返回基于工具查到的 `failed_case` 和 `error_output` 拼装的**规则化降级诊断摘要**，并标记 `code: 50302` 或降级提示。

---

## 3. 关键工程避坑提醒（务必落实）

1. **SSE 工具调用过程不要吞掉**：
   - 如果用 OpenAI Stream 模式，第一轮模型返回的是 `tool_calls` 而不是正文文本。要把“正在调用哪个工具”和“沙箱返回了什么耗时结果”分别作为 `tool_call` 和 `tool_result` 事件推给前端，答辩演示时评委才能一眼看出来这是真正的 **Agent 跨服务闭环**，而不是单轮提示词问答。
2. **镜像瘦身**：
   - `requirements.txt` 只装 `fastapi`、`uvicorn`、`httpx`、`openai`、`redis`、`prometheus-client`、`nacos-sdk-python`、`pydantic` 等必要包，**严禁安装 `torch`、`transformers` 等重型机器学习库**。
3. **跨服务 HTTP 超时**：
   - 调用 `problem-submission` 设 `timeout=5.0s`，调用 `judge-worker/dry-run` 设 `timeout=10.0s`，避免沙箱执行期间自身无限挂起。

---

## 4. 必须交付的产物与自测清单

### 4.1 目录内必交文件
- `services/ai-agent/Dockerfile`（基于 `python:3.11-slim`，非 root 用户运行）
- `services/ai-agent/requirements.txt`
- `services/ai-agent/SOURCE_STRUCTURE.md`
- `services/ai-agent/DEFENSE_QA.md`

### 4.2 自动化验收命令（AI 必须运行并汇报输出）
1. `cd services/ai-agent && pytest -v`：
   - 至少覆盖：① Mock 下游 HTTP 服务，验证 `LLM_MOCK_MODE=true` 时完整触发 `get_submission_context` + `run_dry_judge` 两次工具调用；② 验证 SSE 输出包含 `tool_call`、`tool_result`、`token`、`done`；③ 验证 Redis 缓存命中跳过 LLM；④ 验证 LLM 超时时触发友好降级而不崩溃。
2. `docker build -t oj-ai-agent:test ./services/ai-agent` 构建成功。

---

## 5. 拆解执行清单（按先后顺序勾选）

- [ ] **Step 1 服务骨架与双模发现**：切出 `feat/agent-wat`，搭建 FastAPI 框架、`/health`、`/metrics` 与 `DISCOVERY_MODE=nacos|static` 下游地址解析（携带 `X-Internal-Token`）。
- [ ] **Step 2 两个微服务工具封装**：实现 `get_submission_context`（调 `problem-submission`）与 `run_dry_judge`（调 `judge-worker`），并配置各自 HTTP 超时。
- [ ] **Step 3 Mock 模式与 SSE 闭环**：先实现 `LLM_MOCK_MODE=true` 下的完整双工具调用 + SSE 事件流（`tool_call`、`tool_result`、`token`、`done`），确保脱离外网 Key 也能端到端跑通。
- [ ] **Step 4 真实 LLM 接入、缓存与降级**：接入 OpenAI 兼容异步客户端实现多轮 Tool Calling，加上 Redis 结果缓存及超时/限流时的 `50302` 降级摘要。
- [ ] **Step 5 单测与交付文档**：跑通 `pytest -v` 与 Docker 镜像构建，生成 `SOURCE_STRUCTURE.md` 与 `DEFENSE_QA.md` 并提 PR 合入 `main`。
- [ ] **Step 6 录屏与文档交付**：撰写《AI Agent 架构与工具调用设计文档》，协助刘罡甫补充 ATAM 定性分析，并在全链路跑通后策划录制 **15 分钟演示视频**（覆盖源码打包、镜像生成发布、功能与 AI 闭环、部署扩容管理）。
