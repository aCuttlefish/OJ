# ai-agent 源码结构说明（SOURCE_STRUCTURE）

> 课程 PPT 第 9~12 页要求「源码结构文档（目录树截图 + 文字说明）」，本文件可直接截图使用。
> 负责人：武瑷恬｜分支：`feat/agent-wat`｜技术栈：Python 3.11 + FastAPI（端口 `8082`）

## 1. 目录树

```text
services/ai-agent/
├── README.md                      # 上游预留的模块说明（合并时保留）
├── Dockerfile                     # python:3.11-slim 单阶段镜像，非 root 用户运行
├── .dockerignore                  # 构建上下文裁剪（tests 不进镜像）
├── requirements.txt               # 运行时依赖（fastapi/uvicorn/httpx/openai/redis/prometheus-client/pydantic）
├── requirements-dev.txt           # 测试依赖（pytest）
├── pytest.ini                     # pytest 配置
├── SOURCE_STRUCTURE.md            # 本文件：源码结构说明
├── DEFENSE_QA.md                  # 答辩问答准备（5~8 个高频问题）
├── INTEGRATION_CHECKLIST.md        # 跨服务联调前的契约确认清单
├── app/                           # 服务源码包
│   ├── __init__.py
│   ├── main.py                    # 应用工厂 create_app()、生命周期、/health、/metrics、POST /api/v1/ai/diagnose
│   ├── config.py                  # 环境变量配置（Settings）与冻结常量（缓存前缀/TTL/超时/状态枚举）
│   ├── envelope.py                # 统一 JSON 信封、错误码常量、ApiError、request_id 上下文
│   ├── errors.py                  # 全局异常处理器（RequestValidationError→400/40001 等）
│   ├── schemas.py                 # DiagnoseRequest 请求体模型（Pydantic）
│   ├── observability.py           # Prometheus 指标定义 + 纯 ASGI 观测中间件
│   ├── sse.py                     # SSE 事件编码（tool_call/tool_result/token/done/error）
│   ├── nacos.py                   # Nacos HTTP v1 注册 / 心跳 / 注销 / 实例查询
│   ├── resolver.py                # 双模服务发现（nacos 轮询 / static 直连）
│   ├── clients.py                 # 下游 HTTP 客户端（problem-submission / judge-worker）
│   ├── cache.py                   # Redis 诊断缓存（fail-open）
│   ├── tools.py                   # Function Calling 工具定义与执行器（两个工具 + IDOR 锁）
│   ├── narrative.py               # 确定性诊断文案（Mock 结论 / 规则降级 / 边界用例挑选）
│   ├── llm.py                     # OpenAI 兼容异步流式客户端封装
│   ├── agent.py                   # MockAgent / LLMAgent 两条执行路径（事件流）
│   └── service.py                 # 诊断服务编排（错误映射、缓存 Key、Agent 构造）
├── scripts/
│   └── integration_selfcheck.py   # 健康、指标、诊断缓存与 50302 降级联调自检
└── tests/                         # 自动化测试（pytest，49 个用例）
    ├── conftest.py                # 公共夹具：Mock 下游 HTTP 服务、应用工厂、SSE 解析、假 LLM 后端
    ├── test_diagnose_mock.py      # Mock 模式双工具闭环 + SSE 事件流
    ├── test_diagnose_validation.py# 401/403/404/400 前置校验顺序与错误码
    ├── test_cache.py              # Redis 缓存 Key 公式、命中跳过 LLM、仅终态读写
    ├── test_llm_agent.py          # 真实模式多轮 Tool Calling、最大轮次、50302 降级
    ├── test_tools.py              # 工具单元测试（IDOR 锁、dry-run 参数规则）
    ├── test_health_metrics.py     # /health、/metrics 契约
    └── test_nacos_discovery.py    # Nacos 注册/心跳/发现契约
```

## 2. 各模块职责说明（可直接写进文档）

| 文件 | 职责 | 关键设计点 |
| :--- | :--- | :--- |
| `main.py` | 唯一的对外入口，负责组装依赖、注册路由与异常处理器 | 依赖全部通过 `create_app()` 注入，测试可替换为 Mock；`POST /api/v1/ai/diagnose` 严格按「校验 X-User-Id → 拉上下文 → 归属权校验 → 查缓存 → 开流」的冻结顺序执行 |
| `config.py` | 读取 `.env.example` 对齐的环境变量 | 进程只监听 `SERVICE_PORT`；`NACOS_NAMESPACE="public"` 自动规范化为 `""`；`loggable()` 打印配置时对密钥脱敏 |
| `envelope.py` | 统一响应信封 `{code,message,data,request_id}` | 错误码全部来自冻结契约（40001/40101/40301/40401/50001/50302），禁止自定义码 |
| `errors.py` | FastAPI 全局异常处理器 | 把 FastAPI 默认的 `422` 改成契约要求的 `400 + 40001`；任何未捕获异常也返回信封 |
| `observability.py` | Prometheus 指标与观测中间件 | 用纯 ASGI 中间件（不用 `BaseHTTPMiddleware`）避免破坏 SSE 实时性；`path` 标签用路由模板防高基数 |
| `sse.py` | SSE 帧编码 | `event: xxx\ndata: {...}\n\n`，`ensure_ascii=False` 保留中文，事件集严格对齐冻结合同 |
| `nacos.py` | Nacos HTTP v1 客户端与注册器 | query 传裸服务名、`namespaceId` 为空不传；心跳 body 用 `cluster` 而非 `clusterName`；`code==20404` 立即重新注册；启动注册失败指数退避重试 |
| `resolver.py` | 服务地址解析 | `DISCOVERY_MODE=nacos` 时查询实例列表并过滤 `healthy && enabled`，对 `judge-worker` 多副本轮询；`static` 时用环境变量直连 |
| `clients.py` | 下游 HTTP 封装 | problem 超时 5s、dry-run 超时 20s；统一带 `X-Internal-Token` 并透传 `X-Request-Id`；`expected_output` 为空时不传该字段 |
| `cache.py` | Redis 缓存 | Key 前缀 `oj:ai:cache:`，TTL 3600s；Redis 故障时 fail-open（当作未命中），不影响主流程 |
| `tools.py` | 两个 Function Calling 工具 | `get_submission_context` 复用前置上下文并做 **`submission_id` 一致性校验（防 Prompt 注入 IDOR）**；`run_dry_judge` 真实调用判题沙箱并做参数钳制 |
| `narrative.py` | 确定性诊断文本 | Mock 模式与降级模式都不依赖大模型，断网/无 Key 也能给出结构化中文诊断；同时负责从模型回答中提取 `suggested_code` |
| `llm.py` | OpenAI 兼容客户端 | `AsyncOpenAI(timeout=LLM_TIMEOUT_SECONDS, max_retries=0)`；把 SDK 异常统一包装为 `LLMError`；`UnavailableBackend` 处理“真实模式但没 Key”的情况 |
| `agent.py` | 两条 Agent 执行路径 | `MockAgent` 固定发两次 `tool_call`/`tool_result` 并真实打沙箱；`LLMAgent` 多轮流式 Tool Calling（`max_rounds=4` 防死循环），超时/限流时按冻结协议降级 |
| `service.py` | 服务编排 | 错误映射（40401/50001）、缓存 Key 公式（冻结的 sha256）、Agent 构造 |

## 3. 关键执行流程（答辩可直接讲的时序）

```text
POST /api/v1/ai/diagnose
   │
   ├─ 1. 全局异常处理器兜底 → 参数非法返回 400 + 40001（绝不是 422）
   ├─ 2. 校验 X-User-Id 为正整数 → 否则 401 + 40101
   ├─ 3. 【开流之前】调 problem-submission /internal/v1/submissions/{id}/detail
   │        ├─ 404 → HTTP 404 + 40401
   │        └─ user_id 不匹配且非 admin → HTTP 403 + 40301
   ├─ 4. 终态提交才查 Redis 缓存 oj:ai:cache:{sha256}
   │        └─ 命中 → 流内发 token + done{cached:true}（不再调 LLM）
   ├─ 5. stream=true → 立刻返回 StreamingResponse（此时还没调 LLM 与沙箱）
   │        ├─ event: tool_call   get_submission_context（复用步骤 3 的上下文）
   │        ├─ event: tool_result（摘要）
   │        ├─ event: tool_call   run_dry_judge（真实调用 judge-worker 沙箱）
   │        ├─ event: tool_result（真实 status/耗时）
   │        ├─ event: token ...（LLM 流式输出，Mock 模式为确定性诊断文本）
   │        └─ event: done {"cached":false,"mock":...}
   │              └─ 终态且未降级 → 写回 Redis（TTL 3600s）
   └─ 6. LLM 超时/限流 → 先发规则化 token，再发 error{code:50302,degraded:true} 并关流
            （非流式则返回 HTTP 200 + code 50302，避免触发网关熔断）
```

## 4. 本地运行与测试

```bash
cd services/ai-agent

# 安装依赖（本地调试用）
pip install -r requirements-dev.txt

# 自动化测试（49 个用例，全部通过）
pytest -v

# 本地单独启动（不依赖 Nacos / 其他服务）
DISCOVERY_MODE=static LLM_MOCK_MODE=true SERVICE_PORT=8082 \
PROBLEM_SERVICE_URL=http://problem-submission:8081 \
JUDGE_SERVICE_URL=http://judge-worker:8083 \
INTERNAL_API_TOKEN=replace-with-strong-internal-token-2026 \
uvicorn app.main:app --host 0.0.0.0 --port 8082

# 构建镜像
docker build -t oj-ai-agent:test ./services/ai-agent

# 全栈启动并准备好一个属于 user_id=2 的提交后，直连 ai-agent 做联调自检
python scripts/integration_selfcheck.py --submission-id 1001 --user-id 2

# 将服务配置为真实 LLM 模式且使用不可达端点后，验证 50302 且降级结果不缓存
python scripts/integration_selfcheck.py --submission-id 1001 --user-id 2 --expect-degraded
```
