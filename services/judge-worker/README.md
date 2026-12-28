# Elastic Judge Worker Service (`services/judge-worker`)

无状态弹性判题沙箱服务，基于 **Python 3.11 + FastAPI + RabbitMQ Consumer** 构建，容器内部监听 `SERVICE_PORT=8083`。

> 该服务在 Compose 编排中**不直接绑定宿主机端口**，仅通过 `expose: ["8083"]` 在内网互通，支持 `--scale judge-worker=N` 横向扩容；多节点云部署时由独立 Nginx `judge-lb` 对内网统一代理 `8083`。

## 核心功能

- **多语言受限沙箱**：支持 `python`（`py_compile` 语法检查）和 `cpp`（`g++ -O2 -std=c++17`），精准判定 `AC` / `WA` / `TLE` / `MLE` / `RE` / `CE` / `SE`。
- **安全隔离机制**：
  - 每次判题创建独立临时目录 `/tmp/oj_judge_*` 并在 `finally` 中清理；
  - 编译与运行阶段均使用最小环境变量白名单（`PATH`、`HOME`、`TMPDIR`），不向子进程泄露容器环境变量；
  - 禁用多线程下易死锁的 `preexec_fn`，改用 Linux `prlimit` 施加 `--cpu`、`--as`、`--fsize` 限制（编译与运行阶段分离配额）；
  - 输出重定向至临时文件，比对阶段读取最多 1MB，展示字段截断至 64KB、失败用例字段截断至 500 字符；
  - 使用 `os.wait4` 采集单次 `ru_maxrss`，结合 `MemoryError` / `std::bad_alloc` 判定 `MLE`；wall-clock 超时通过 `os.killpg` 强制终止（SIGKILL）整个进程组。
- **异步消费与并发控制**：消费 `oj.judge.exchange` -> `oj.judge.queue`（`routing_key=judge.task`），固定 `prefetch_count=1` + Manual Ack；临时故障首次 `nack(requeue=True)`，重投仍失败则丢弃防死循环。MQ 消费与 HTTP `dry-run` 共享 `Semaphore(JUDGE_CONCURRENCY)` 信号量，防止并发编译导致 OOM。
- **内部试运行接口**：`POST /internal/v1/judge/dry-run`（需 `X-Internal-Token`），供 `ai-agent` 沙箱验证修复代码或边界用例；无论代码判题结论如何，均返回 HTTP `200` + `code: 0`，实际状态在 `data.status`。
- **服务治理与监控**：支持 Nacos HTTP v1 注册、5s 心跳（`20404` 自动重注册）与 `static` 模式回退；暴露 `/health` 与 `/metrics`（含 `oj_judge_tasks_total{status=...}`）。

## 目录结构

```text
services/judge-worker/
├── app/
│   ├── __init__.py
│   ├── main.py                  # FastAPI 工厂、生命周期、/health、/metrics、dry-run 入口
│   ├── config.py                # 环境变量配置与协议常量
│   ├── envelope.py              # 统一 JSON 响应信封与错误码
│   ├── errors.py                # 全局异常处理器（校验失败返回 400 + 40001）
│   ├── observability.py         # Prometheus 指标与纯 ASGI 观测中间件
│   ├── schemas.py               # DryRunRequest 请求校验模型
│   ├── nacos.py                 # Nacos HTTP v1 注册/心跳/服务发现
│   ├── clients.py               # problem-submission 内部客户端与地址解析
│   ├── sandbox/
│   │   ├── comparator.py        # 逐行 rstrip 输出比对与长度截断
│   │   └── runner.py            # 编译、prlimit 执行、os.wait4 测量与超时终止
│   └── worker/
│       ├── processor.py         # 判题状态机（JUDGING -> 拉用例 -> 判题 -> 回写终态）
│       └── consumer.py          # RabbitMQ 消费者线程（prefetch=1、Manual Ack、断线重连）
├── tests/
│   ├── conftest.py
│   ├── test_api.py              # dry-run 鉴权、参数校验、/health 与 /metrics
│   ├── test_comparator.py       # 输出比对与截断测试
│   ├── test_consumer.py         # 队列声明参数、Ack/Nack 策略测试
│   ├── test_nacos.py            # Nacos 注册/心跳/发现契约测试
│   ├── test_processor.py        # 状态机、重试与 SE 异常处理测试
│   └── test_sandbox.py          # Python/C++ AC/WA/TLE/RE/CE 与隔离测试
├── Dockerfile                   # python:3.11-slim + g++ + util-linux（非 root 运行）
├── requirements.txt / requirements-dev.txt
├── pytest.ini
└── README.md
```

## 常用环境变量

| 变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `SERVICE_PORT` | `8083` | 内部 HTTP 监听端口 |
| `DISCOVERY_MODE` | `static` | `nacos` 或 `static` |
| `JUDGE_DEFAULT_TIME_MS` | `2000` | 默认时间限制（ms） |
| `JUDGE_DEFAULT_MEMORY_MB` | `256` | 默认内存限制（MB） |
| `JUDGE_MAX_CODE_BYTES` | `65536` | 允许提交的代码字节上限 |
| `JUDGE_CONCURRENCY` | `1` | 单容器并发沙箱上限 |
| `INTERNAL_API_TOKEN` | — | 内部接口鉴权令牌 |
| `NACOS_DEREGISTER_ON_EXIT` | `true` | 共享 IP 多副本部署时设为 `false` |

## 测试与构建

沙箱依赖 Linux `prlimit` 与 `g++`，建议在 Linux 环境或 Docker 容器内运行 `pytest`（共 94 个测试用例）：

```bash
# 构建镜像
docker build -t oj-judge-worker:test .

# 容器内执行完整测试
docker run --rm --entrypoint pytest oj-judge-worker:test -v
```

若宿主机已安装 `pytest`、`g++` 与 `prlimit`（Linux），也可直接执行 `pip install -r requirements-dev.txt && pytest -v`。

## 相关文档

- [接口与消息契约](../../docs/03-api-contract.md)
- [软件详细设计](../../docs/06-detailed-design.md)
