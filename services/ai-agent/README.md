# AI Debug Agent Service (`services/ai-agent`)

基于 **Python 3.11 + FastAPI + OpenAI 兼容异步 SDK** 的独立 AI Debug Agent 微服务，容器内监听 `SERVICE_PORT=8082`。

## 核心功能

- **诊断模式与多轮追问**：支持 `fix`（完整修复代码）与 `hint`（启发式提示，不直接给出完整代码）两种模式，以及保留上下文的多轮追问（`history` 最多接收 10 条，保留最近 6 条非空消息）。
- **Function Calling 工具调用**：
  - `get_submission_context`：复用前置鉴权阶段获取的提交上下文，并强制校验 `submission_id` 一致性（防止 Prompt 注入越权读取其他提交）；用户代码以 `<untrusted_student_code>` 标签包裹隔离。
  - `run_dry_judge`：按需调用 `judge-worker` 内部 `/internal/v1/judge/dry-run` 接口验证边界用例或修复代码；单次诊断受 `AI_MAX_DRY_RUN_CALLS` 限制（默认 `2`，`hint` 模式为 `1`）。
- **前置校验与 SSE 流式输出**：`POST /api/v1/ai/diagnose` 在开启 SSE 流之前完成参数校验（`40001`）、身份校验（`40101`）、提交存在性（`40401`）与归属校验（`40301`），随后按 `tool_call`、`tool_result`、`token`、`done` / `error` 事件增量输出，使用纯 ASGI 观测中间件避免缓冲破坏流式实时性。
- **缓存、防重复计费与降级**：终态且非追问请求经 Redis 缓存（`oj:ai:cache:{sha256}`，TTL `3600s`），启用缓存时，同一进程内相同键的并发未命中请求通过 Singleflight 共享结果；Redis 异常时 fail-open。当 `LLM_MOCK_MODE=true` 时走确定性 Mock 路径（仍真实调用沙箱试运行）；真实模式下 LLM 超时或异常时输出规则化分析并返回 `50302`（非流式 HTTP `200` + `code: 50302`，避免误触发网关熔断），且降级结果不写缓存。
- **可观测性**：暴露 `/health` 与 `/metrics`（包含 `ai_diagnose_requests_total`、`ai_cache_hits_total`、`ai_llm_request_duration_seconds`、`ai_llm_degraded_total`、`ai_tool_calls_total`、`ai_llm_tokens_total`）。

## 目录结构

```text
services/ai-agent/
├── app/
│   ├── __init__.py
│   ├── main.py                  # 应用工厂 create_app()、/health、/metrics、/api/v1/ai/models、/api/v1/ai/diagnose
│   ├── config.py                # 环境变量配置与协议常量
│   ├── envelope.py              # 统一 JSON 响应信封与错误码
│   ├── errors.py                # 全局异常处理器（校验失败返回 400 + 40001）
│   ├── schemas.py               # DiagnoseRequest 请求体模型
│   ├── observability.py         # Prometheus 指标与纯 ASGI 观测中间件
│   ├── sse.py                   # SSE 帧编码工具
│   ├── nacos.py                 # Nacos HTTP v1 注册、心跳与发现
│   ├── resolver.py              # static / nacos 下游地址解析与轮询
│   ├── clients.py               # problem-submission / judge-worker HTTP 客户端
│   ├── cache.py                 # Redis 诊断缓存（fail-open）
│   ├── tools.py                 # Function Calling 工具定义与执行器（含 IDOR 校验）
│   ├── narrative.py             # 确定性诊断文案、规则降级摘要与代码提取
│   ├── llm_config.py           # 模型配置、提供方选择与 Nacos 热更新
│   ├── llm.py                   # OpenAI 兼容异步流式客户端封装
│   ├── agent.py                 # MockAgent 与 LLMAgent 事件流执行逻辑
│   └── service.py               # 服务编排、缓存 Key 计算与 Singleflight 合并
├── scripts/
│   └── integration_selfcheck.py # 健康、指标、缓存与 50302 降级联调自检脚本
├── tests/
│   ├── conftest.py
│   ├── test_cache.py
│   ├── test_diagnose_mock.py
│   ├── test_diagnose_validation.py
│   ├── test_dynamic_llm_config.py
│   ├── test_health_metrics.py
│   ├── test_llm_agent.py
│   ├── test_nacos_discovery.py
│   └── test_tools.py
├── Dockerfile                   # python:3.11-slim（非 root 运行）
├── requirements.txt / requirements-dev.txt
├── pytest.ini
└── README.md
```

## 常用环境变量

| 变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `SERVICE_PORT` | `8082` | HTTP 监听端口 |
| `DISCOVERY_MODE` | `static` | `nacos` 或 `static` |
| `LLM_MOCK_MODE` | `false` | 设为 `true` 时使用确定性 Mock 响应 |
| `LLM_BASE_URL` / `LLM_MODEL` / `LLM_API_KEY` | — | OpenAI 兼容模型端点、模型名与密钥 |
| `LLM_DEFAULT_PROVIDER` | `deepseek` | 默认模型提供方，支持请求中传入 `provider` |
| `QWEN_BASE_URL` / `QWEN_MODEL` / `QWEN_API_KEY` | — | 通义千问兼容接口、模型和密钥 |
| `LLM_TIMEOUT_SECONDS` | `25` | 单轮大模型请求超时（秒） |
| `AI_MAX_TOOL_ROUNDS` | `4` | 工具调用最大轮次 |
| `AI_MAX_DRY_RUN_CALLS` | `2` | 单次诊断沙箱试运行上限（`hint` 模式为 `1`） |
| `LLM_MAX_TOKENS` | `2048` | 单轮生成 Token 上限 |
| `INTERNAL_API_TOKEN` | — | 调用下游内部接口令牌 |

## 测试、构建与联调自检

```bash
# 在服务目录安装开发依赖并运行测试
pip install -r requirements-dev.txt
pytest -v

# 单独本地启动。先导出与下游一致的 INTERNAL_API_TOKEN，并确认两个下游地址从本机可达。
# 本地 Compose 中 worker 只在容器网络暴露 8083。使用 Compose 联调时参见部署文档。
DISCOVERY_MODE=static LLM_MOCK_MODE=true SERVICE_PORT=8082 \
  PROBLEM_SERVICE_URL=http://localhost:8081 \
  JUDGE_SERVICE_URL=http://localhost:8083 \
  INTERNAL_API_TOKEN="${INTERNAL_API_TOKEN:?请先设置内部令牌}" \
  uvicorn app.main:app --host 0.0.0.0 --port 8082

# 另开终端自检。将下方编号换成可访问的提交及其所属用户。
python scripts/integration_selfcheck.py --submission-id 1001 --user-id 2
# 仅在使用真实后端并模拟模型不可用时运行以下降级验证
python scripts/integration_selfcheck.py --submission-id 1001 --user-id 2 --expect-degraded

# 构建镜像
docker build -t oj-ai-agent:test .
```

## 相关文档

- [接口与消息契约](../../docs/03-api-contract.md)
- [软件详细设计](../../docs/06-detailed-design.md)
