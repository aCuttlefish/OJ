# judge-worker 源码结构文档

> 对应课程要求「源码结构文档（目录树 + 各包/目录文字说明）」。
> 服务职责：在线评测系统的**弹性判题沙箱微服务**（Python 3.11 + FastAPI + RabbitMQ Consumer + Nacos），容器内部端口 `8083`。

## 1. 目录树

```text
services/judge-worker/
├── Dockerfile                  # python:3.11-slim + g++ + util-linux(prlimit)，非 root 用户 ojjudge 运行
├── requirements.txt            # 运行时依赖（fastapi / uvicorn / pika / httpx / prometheus-client / pydantic）
├── requirements-dev.txt        # 测试依赖（pytest）
├── pytest.ini                  # pytest 配置：testpaths=tests、pythonpath=.
├── README.md                   # 模块说明与必读规范入口
├── SOURCE_STRUCTURE.md         # 本文件：源码结构文档
├── DEFENSE_QA.md               # 答辩问答速记（核心流程、设计取舍、排障、高频问题）
├── app/
│   ├── __init__.py
│   ├── main.py                 # ★服务入口：FastAPI 应用工厂 create_app()、Runtime 依赖容器、lifespan 生命周期
│   │                           #   路由：GET /health、GET /metrics、POST /internal/v1/judge/dry-run
│   │                           #   并发控制：threading.Semaphore(JUDGE_CONCURRENCY) + asyncio.to_thread
│   ├── config.py               # ★配置：Settings（环境变量解析、Nacos 命名空间规范化、RabbitMQ URL 编码）
│   │                           #   冻结常量：8 种判题状态、python/cpp 语言枚举、默认限制
│   ├── envelope.py             # 统一 JSON 响应信封与冻结错误码（40001/40301/50001...）
│   ├── errors.py               # 全局异常处理器：RequestValidationError -> HTTP 400 + 40001（绝不吐 422）
│   ├── observability.py        # Prometheus 指标 + 纯 ASGI 中间件（request_id、路由模板 path 标签）
│   │                           #   指标：http_requests_total / http_request_duration_seconds / oj_judge_tasks_total
│   ├── schemas.py              # Pydantic 请求模型 DryRunRequest（language/code/stdin/expected_output/limits）
│   ├── nacos.py                # Nacos HTTP v1 客户端 + 后台注册/心跳线程
│   │                           #   register/beat(20404 立即重注册)/deregister/list_instances(过滤 healthy&&enabled)
│   ├── clients.py              # problem-submission 内部接口客户端（GET testcases / PUT status）
│   │                           #   ProblemResolver：static 直连 / nacos 服务发现轮询（5s 缓存、过期缓存兜底）
│   ├── sandbox/
│   │   ├── __init__.py
│   │   ├── comparator.py       # 输出比对：逐行 rstrip；失败用例 500 字符截断；报错 1KB 字节截断
│   │   └── runner.py           # ★受限沙箱执行器 Sandbox：
│   │                           #   - 编译：g++ -O2 -std=c++17；Python 用 py_compile 语法检查（语法错误判 CE）
│   │                           #   - 执行：prlimit --cpu/--as/--fsize + 干净 env 白名单 + stdout/stderr 文件重定向
│   │                           #   - 测量：os.wait4 读取单次 ru_maxrss；wall-clock 超时 os.killpg 杀进程组
│   │                           #   - 结果：JudgeResult（多用例终态）/ DryRunResult（单次试运行）
│   └── worker/
│       ├── __init__.py
│       ├── processor.py        # ★判题状态机：JUDGING -> 拉测试用例 -> 沙箱判题 -> 回写终态（含重试）
│       └── consumer.py         # RabbitMQ 消费者后台线程：
│                               #   - 冻结声明 oj.judge.exchange(direct) / oj.judge.queue / routing_key=judge.task
│                               #   - prefetch_count=1 + Manual Ack；首次临时失败 nack requeue 一次，重投仍失败丢弃
│                               #   - 断线自动重连；is_connected 供 /health 判断
└── tests/
    ├── conftest.py             # 测试夹具：make_settings / FakeConsumer / app_client / wait_until
    ├── test_comparator.py      # 输出比对与截断工具单测
    ├── test_sandbox.py         # ★真实沙箱执行：python/cpp 的 AC/WA/TLE/RE/CE + 干净 env + 输出截断 + 清理
    ├── test_api.py             # /internal/v1/judge/dry-run 鉴权、恒 200+code0、参数 400+40001、/health、/metrics
    ├── test_processor.py       # MQ 状态机：JUDGING->终态、重试、SE 兜底、非法消息丢弃
    ├── test_consumer.py        # 冻结声明参数、prefetch/manual-ack、ack/nack 策略（假 channel）
    └── test_nacos.py           # Nacos 注册/心跳/发现 HTTP 契约、20404 重注册、退出注销开关、配置归一化
```

## 2. 关键调用链

```text
RabbitMQ 消息
  └─ worker/consumer.py: RabbitMQConsumer._on_message
       └─ worker/processor.py: Processor.process(task)
            ├─ clients.py: ProblemClient.update_status(id, {"status": "JUDGING"})
            ├─ clients.py: ProblemClient.fetch_testcases(problem_id)
            ├─ sandbox/runner.py: Sandbox.evaluate(language, code, test_cases, time_limit_ms, memory_limit_mb)
            │     ├─ _compile(): g++ 编译 / py_compile 语法检查（干净 env、10s 超时）
            │     └─ 逐用例 _run_case():
            │           prlimit --cpu/--as/--fsize  →  文件重定向 stdout/stderr  →  os.wait4 取 ru_maxrss
            │           超时 os.killpg(进程组 SIGKILL)  →  comparator.outputs_match 比对
            └─ clients.py: ProblemClient.update_status(id, 终态 payload)
  └─ basic_ack（临时失败首次 nack requeue=True，失败重投后 nack requeue=False）

POST /internal/v1/judge/dry-run（ai-agent 调用）
  └─ main.py: dry_run() 校验 X-Internal-Token、code 非空且 ≤ JUDGE_MAX_CODE_BYTES
       └─ asyncio.to_thread(runtime.run_dry_run, ...)  # 不阻塞事件循环
            └─ Runtime._semaphore.acquire()（与 MQ 消费共享 JUDGE_CONCURRENCY 信号量）
                 └─ Sandbox.run_single() → 恒返回 HTTP 200 + code 0，结论在 data.status

服务注册（DISCOVERY_MODE=nacos）
  └─ nacos.py: NacosRegistry 后台线程
       ├─ POST /nacos/v1/ns/instance（裸 serviceName=judge-worker，ephemeral=true，空 namespace 不传）
       ├─ 每 5s PUT /nacos/v1/ns/instance/beat（cluster=DEFAULT、serviceName=DEFAULT_GROUP@@judge-worker、weight=1、scheduled=true）
       │     └─ code==20404 或非 200 → 立即重新注册
       └─ 退出时仅当 NACOS_DEREGISTER_ON_EXIT != "false" 执行 DELETE 注销
```

## 3. 核心文件职责速查

| 文件 | 职责一句话 |
| :--- | :--- |
| `app/main.py` | FastAPI 应用、Runtime 依赖注入、/health、/metrics、dry-run 入口与并发信号量 |
| `app/config.py` | 环境变量 -> 不可变 Settings；冻结状态/语言枚举；RabbitMQ URL 编码 |
| `app/sandbox/runner.py` | 沙箱核心：编译、prlimit 执行、os.wait4 测内存、killpg 超时强杀、结果组装 |
| `app/sandbox/comparator.py` | 逐行 rstrip 比对、失败用例（1-based、500 字符截断）、1KB 报错截断 |
| `app/worker/processor.py` | MQ 判题状态机（JUDGING → 拉用例 → 判题 → 终态回写，重试 3 次） |
| `app/worker/consumer.py` | RabbitMQ 消费者线程：冻结参数声明、prefetch=1、Manual Ack、断线重连 |
| `app/clients.py` | problem-submission 内部接口客户端 + static/nacos 地址解析与轮询 |
| `app/nacos.py` | Nacos HTTP v1 注册、5s 心跳、20404 立即重注册、退出注销开关、服务发现 |
| `app/observability.py` | Prometheus 指标与纯 ASGI 观测中间件（request_id、路由模板标签） |
| `app/errors.py` / `envelope.py` | 统一信封与全局异常处理（校验失败 400 + 40001，内部鉴权失败 403 + 40301） |
| `app/schemas.py` | dry-run 请求体参数校验（language 枚举、限额范围、stdin 默认空串） |

## 4. 测试覆盖一览（`pytest -v` 共 87 个用例）

- **沙箱真实执行（`test_sandbox.py`）**：Python / C++ 的 AC、WA（首个失败用例即停、`case_index` 1-based）、TLE（`time_limit_ms=1000` 死循环精准判 TLE 而非 RE）、RE（除零 / 空指针段错误 / Python MemoryError）、CE（C++ 编译错误 / Python 语法错误）、编译报错 1KB 截断、失败字段 500 字符截断、stdout 64KB 截断、干净环境变量白名单不泄露容器密钥、临时目录清理。
- **接口契约（`test_api.py`）**：dry-run 必须校验 `X-Internal-Token`（缺失/错误 403 + 40301）；AC/WA/TLE/RE/CE 均返回 HTTP 200 + `code: 0`；`expected_output` 缺省 / `null` / `""` 均跳过比对；非法参数（缺字段、空/超长 code、非法语言、越界限额、类型错误）返回 HTTP 400 + `code: 40001`；`/health` 扁平 JSON 且 RabbitMQ 断开返回 503 `down`；`/metrics` 暴露三类必需指标且 path 使用路由模板。
- **MQ 状态机（`test_processor.py` / `test_consumer.py`）**：JUDGING 只传 `status`；测试用例拉取/终态回写失败重试 2~3 次；拉用例最终失败回写 `SE`；回写最终失败返回 RETRY；非法/超长消息直接 ACK 丢弃；冻结的 exchange/queue/binding 参数与 `prefetch_count=1`、`auto_ack=False`；首次临时失败 requeue 一次、重投仍失败丢弃。
- **Nacos（`test_nacos.py`）**：注册参数裸服务名、`public`→`""` 且空 namespace 不传、心跳 JSON 完整字段、`20404` 立即重注册、404 视为空列表并过滤 `healthy && enabled`、`NACOS_DEREGISTER_ON_EXIT=false` 不注销。
