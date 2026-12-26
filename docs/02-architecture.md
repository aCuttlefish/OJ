# 02 软件体系结构设计文档

> 本文档对应课程大作业第 7 页（2）“软件体系结构的设计”与第 9 页“设计文档-架构设计”。

---

## 1. 架构风格与技术选型理由

本系统采用 **微服务架构（Microservices） + 事件驱动异步解耦（Event-Driven Architecture） + 工具增强型 AI Agent（Tool-Augmented Agent）**：

1. **为什么必须拆分微服务，而不是单体架构？**
   - **故障与资源隔离**：在线判题需要执行不可信的代码编译与运行，必须把高危、CPU 密集型的 `judge-worker` 与面向用户的 Web API 隔离部署，防止死循环或内存溢出拖垮核心业务。
   - **独立横向扩缩容**：Web 浏览压力大时扩容 `problem-submission`，大量代码集中提交时单独扩容 `judge-worker`（在华为云部署时甚至直接部署在独立的 ECS-2 计算节点上）。
   - **异构语言协作**：网关与题库业务使用 **Go（Gin）**，兼顾高并发处理与极低容器内存占用（华为云实测镜像体积 `39.5 MB` / `45.2 MB`，非常适合 VMware 虚拟机演示）；判题沙箱与 AI Agent 使用 **Python（FastAPI）**，直接复用系统级进程控制与大模型 Tool Calling 生态。

2. **关键技术栈清单**
   - **API 网关与服务治理**：Go 1.22、Gin、`httputil.ReverseProxy`、`sony/gobreaker`（熔断器）、Nacos SDK
   - **业务与持久化**：Go 1.22、Gin、OpenGauss 5.0.0（PostgreSQL 协议兼容）、Redis 7（`go-redis`）、RabbitMQ 3.13（`amqp091-go`）、Nacos SDK
   - **AI Agent**：Python 3.11、FastAPI、OpenAI-compatible Async SDK（Function Calling + SSE）、`httpx`、`redis`
   - **弹性判题沙箱**：Python 3.11、FastAPI、`aio-pika` / `pika`、`prlimit` + `subprocess`、`g++`
   - **前端与监控**：Vue 3 + Vite + Nginx、Prometheus + Grafana

---

## 2. 总体系统架构图

```mermaid
flowchart TB
    User["用户浏览器 (Vue 3 SPA)"] --> Nginx["Nginx 静态托管与反向代理 (:80)"]
    Nginx -->|"/api/*"| GW["gateway-auth (Go :8080)<br/>JWT鉴权 | 限流 | 熔断 | SSE透传"]

    subgraph Registry["服务注册与配置中心"]
        Nacos["Nacos 2.3.2 (:8848 / :9848)"]
    end

    GW <-->|"注册与服务发现"| Nacos
    PS -->|"注册"| Nacos
    AI <-->|"注册与服务发现"| Nacos
    JW <-->|"注册与服务发现"| Nacos

    GW -->|"HTTP REST"| PS["problem-submission (Go :8081)<br/>题库 | 提交幂等 | 状态管理"]
    GW -->|"HTTP / SSE流式"| AI["ai-agent (Python :8082)<br/>Debug Agent | Function Calling"]

    GW -->|"users表注册登录认证"| OG[("OpenGauss 5.0 (:5432)")]
    PS -->|"题目与提交SQL读写"| OG
    PS -->|"热点缓存/幂等键"| RD[("Redis 7 (:6379)")]
    GW -->|"Lua ZSET 滑动窗口限流(60s)"| RD
    AI -->|"诊断结果缓存"| RD

    PS -->|"Publish judge.task"| MQ[["RabbitMQ 3.13 (:5672)<br/>oj.judge.exchange -> oj.judge.queue"]]
    MQ -->|"Consume (Prefetch=1)"| JW["judge-worker (Python :8083)<br/>受限沙箱 | 支持多副本横向扩容"]

    JW -->|"GET /internal/v1/problems/:id/testcases<br/>PUT /internal/v1/submissions/:id/status"| PS
    AI -->|"Tool 1: GET /internal/v1/submissions/:id/detail"| PS
    AI -->|"Tool 2: POST /internal/v1/judge/dry-run"| JW
    AI -->|"OpenAI兼容API"| LLM["云端大模型 API<br/>(DeepSeek / 通义千问 / ModelArts)"]

    Prom["Prometheus (:9090)"] -.->|"抓取 /metrics"| GW
    Prom -.-> PS
    Prom -.-> AI
    Prom -.-> JW
    Graf["Grafana (:3001)"] --> Prom
```

---

## 3. 核心业务链路时序图

### 3.1 代码提交与异步判题链路

```mermaid
sequenceDiagram
    actor U as 用户前端
    participant G as gateway-auth (Go)
    participant P as problem-submission (Go)
    participant R as Redis
    participant D as OpenGauss
    participant Q as RabbitMQ
    participant J as judge-worker (Python)

    U->>G: POST /api/v1/submissions (JWT + Idempotency-Key)
    G->>G: 校验JWT + Redis Lua 滑动窗口限流 + 注入 X-User-Id
    G->>P: 转发请求
    P->>R: SETNX oj:idem:{user_id}:{key} (TTL 30s)
    alt 重复提交
        P-->>G: 返回 40901 Duplicate Submission
        G-->>U: 409 Conflict
    else 首次提交
        P->>D: INSERT submissions (status='PENDING')
        P->>Q: Publish 任务到 oj.judge.exchange
        P-->>G: 202 Accepted {submission_id, status: PENDING}
        G-->>U: 返回 submission_id
    end

    Q->>J: 投递判题任务 (Manual Ack, Prefetch=1)
    J->>P: PUT /internal/v1/submissions/{id}/status (JUDGING)
    J->>P: GET /internal/v1/problems/{pid}/testcases
    J->>J: 临时目录编译(C++) & 受限子进程逐个执行用例
    J->>P: PUT /internal/v1/submissions/{id}/status (AC/WA/TLE/MLE/RE/CE)
    P->>D: UPDATE submissions 终态与耗时
    P->>R: 删除/更新终态缓存 oj:submission:{id} (TTL 120s)
    Note over P,D: 后台每分钟扫描超 5 分钟仍滞留于 PENDING/JUDGING 的任务并置为 SE
    J->>Q: BasicAck 确认消息消费完成

    loop 前端轮询 (每 1s)
        U->>G: GET /api/v1/submissions/{id}
        G->>P: 转发查询
        P-->>G: 查缓存 / OpenGauss 返回判题终态与 failed_case
        G-->>U: 返回响应
    end
```

### 3.2 AI Debug Agent 工具调用闭环链路

```mermaid
sequenceDiagram
    actor U as 用户前端
    participant G as gateway-auth (Go)
    participant A as ai-agent (Python)
    participant P as problem-submission (Go)
    participant J as judge-worker (Python)
    participant L as 云端 LLM API

    U->>G: POST /api/v1/ai/diagnose (SSE)
    G->>G: 检查 gobreaker 熔断状态 (若AI不可达快速返回50301)
    G->>A: 反向代理流式透传 (FlushInterval: -1)
    A->>P: 【流开始前】GET /internal/v1/submissions/{id}/detail (X-Internal-Token)
    P-->>A: 返回题目、代码、报错、failed_case
    A->>A: 校验 submission.user_id 归属权 (40401/40301 直接返回HTTP JSON)
    A->>A: 若已达终态，检查 Redis 缓存 oj:ai:cache:{sha256}
    A-->>U: 立即返回 HTTP 200 SSE 响应头
    A->>L: 发送 submission_id、用户提问与 Function Definitions (不提前塞代码全文)
    L-->>A: 返回 tool_call: get_submission_context(submission_id)
    A-->>U: SSE event: tool_call
    A-->>U: SSE event: tool_result (校验参数==req.submission_id 防IDOR，复用前置上下文)
    A->>L: 回传上下文，请求生成修复代码或边界用例
    L-->>A: 返回 tool_call: run_dry_judge(language, code, stdin)
    A-->>U: SSE event: tool_call
    A->>J: POST /internal/v1/judge/dry-run (X-Internal-Token)
    J-->>A: 返回沙箱实际运行输出与耗时
    A-->>U: SSE event: tool_result
    A->>L: 汇总验证结果，流式生成最终分析
    loop 流式输出
        L-->>A: token chunk
        A-->>U: SSE event: token
    end
    A-->>U: SSE event: done
```

---

## 4. 华为云双机部署架构图

```mermaid
flowchart LR
    Internet["公网用户 / 评委老师"] -->|"EIP 按流量计费 (:80)"| ECS1

    subgraph VPC["华为云 VPC 内网 (192.168.0.0/24)"]
        subgraph ECS1["ECS-1 核心节点 (ecs-23cd-0001 · 4C 8G)<br/>FRONTEND_PORT=80, ECS1_REGISTER_IP=192.168.11.39"]
            FE["frontend (:80->80) + gateway-auth (:8080)"]
            Core["problem-submission (:8081) + ai-agent (:8082)"]
            Infra["OpenGauss + Redis + RabbitMQ + Nacos"]
            Obs["Prometheus (cloud配置) + Grafana"]
        end

        subgraph ECS2["ECS-2 独立判题计算节点 (ecs-23cd-0002 · 4C 8G)<br/>REGISTER_IP=192.168.4.73"]
            LB["judge-lb (Nginx :8083->8083)"]
            JW1["judge-worker #1 (expose 8083)"]
            JW2["judge-worker #2 (expose 8083)"]
            JWn["judge-worker #N (--scale扩容)"]
            LB --> JW1
            LB --> JW2
            LB --> JWn
        end
    end

    SWR["华为云 SWR 容器镜像仓库"] -.->|"docker compose pull"| ECS1
    SWR -.->|"docker compose pull"| ECS2

    ECS2 -->|"VPC内网直连 :5672 / :8848 / :9848 / :8081"| ECS1
    Core -->|"内网调用 dry-run :8083"| LB
    Obs -.->|"内网抓取 /metrics :8083"| LB
```

---

## 5. 关键工程兼容性设计与避坑记录

在架构实现阶段，以下六个技术细节已提前锁定在设计中，各服务必须严格遵守：

1. **OpenGauss 5.0 语法、空串兼容、权限、内存与 Go 驱动兼容**：
   - OpenGauss 5.0 基于 PostgreSQL 9.2 内核，**不支持** `ON CONFLICT (...) DO NOTHING`，初始化 SQL 必须使用原生 `ON DUPLICATE KEY UPDATE NOTHING`；
   - `opengauss/opengauss:5.0.0` 默认使用 Oracle 兼容模式（`DBCOMPATIBILITY = 'A'`），会把空字符串 `''` 当作 `NULL` 导致 `NOT NULL DEFAULT ''` 列插入报错，因此底座 Compose 通过 `OTHER_PG_CONF`、SQL 顶部及 `zz_grant_permissions.sh` 多重开启 `behavior_compat_options = 'accept_empty_str'`；
   - 容器初始化脚本由超管 `omm` 执行，末尾通过 `zz_grant_permissions.sh` 动态向应用用户授予库、Schema、表及自增序列权限；
   - **Go 驱动选型**：OpenGauss 5.0 原生默认使用自研 `sha256` 认证，且内核基于 PG 9.2（stock `jackc/pgx/v5` 的 Extended Query 与 `pg_type` 探测存在兼容隐患）。首选官方 `database/sql` + `gitcode.com/opengauss/openGauss-connector-go-pq`（或 `github.com/HuaweiCloudDeveloper/gaussdb-go`）；若使用标准 `lib/pq`，须在 `docker-compose.infra.yml` 锁定 `GS_HOST_AUTH_METHOD=md5` 与 `password_encryption_type = 1`；若执意使用 `pgx/v5`，必须强制开启 `pgx.QueryExecModeSimpleProtocol`；
   - **内存约束**：通过 `OTHER_PG_CONF` 显式限制 `shared_buffers = 256MB`、`max_process_memory = 3GB` 及容器 `mem_limit: 3g`，防止 8GB VMware 虚拟机 OOM。
2. **Nacos 2.x 默认命名空间映射**：
   - Nacos 控制台界面显示的默认命名空间名称为 `public`，但在底层 API 及 Go/Python SDK 中对应的真实 `namespaceId` 为**空字符串 `""`**，必须将 `NACOS_NAMESPACE` 置空并在代码中把 `"public"` 规范化为 `""`。
3. **Go 网关代理 SSE 流式输出的缓冲问题**：
   - Go 标准库 `httputil.ReverseProxy` 默认不会立即刷新响应流，会导致 `ai-agent` 的流式打字机效果卡到结束才一次性吐出。
   - 解决方案：`gateway-auth` 在代理 `/api/v1/ai/diagnose` 时，显式设置 `FlushInterval: -1`，关闭 `Accept-Encoding` gzip 缓冲，并设置 `ResponseHeaderTimeout: 60s`（不设总请求超时以免截断长流）。
4. **判题沙箱多线程限制、内存测量与 `RLIMIT_CPU` 整秒陷阱**：
   - **禁止在多线程进程中使用 `preexec_fn`**：`judge-worker` 同时运行 FastAPI、RabbitMQ Consumer 与 Nacos 心跳线程，Python `fork()+preexec_fn` 存在死锁风险。统一改用 Linux 原生 `prlimit --cpu=... --as=... --fsize=... -- <cmd>`；编译期（`--as=448MB --fsize=16MB`）与运行期（Python 兜底 `192/+64MB`，C++ 兜底 `64/+32MB`，上限 `448MB`）分别施加资源限制，并结合 `ru_maxrss` 与 `MemoryError` / `std::bad_alloc` 判定 `MLE`；
   - `stdout`/`stderr` 重定向到临时目录文件后，判题答案比对读取最多 1MB（对齐 `--fsize`）避免大输出误判，接口展示与 `failed_case` 仍截断至 64KB / 500 字符；`memory_kb` 通过 `os.wait4` 单次获取，禁止使用会被历史 `g++` 编译污染的 `RUSAGE_CHILDREN`；
   - `RLIMIT_CPU` 仅接受整数秒，必须设为 `math.ceil(time_limit_ms / 1000.0) + 1`，并在耗时达到 `time_limit_ms` 且被 `SIGXCPU`/`SIGKILL` 终止时统一判为 `TLE`。
5. **Judge Worker 水平扩容与双机通信设计**：
   - `judge-worker` 在 Compose 中严禁绑定宿主机 `ports:`，只 `expose: ["8083"]` 以支持 `--scale judge-worker=N`；
   - 在单机 Compose 中，各服务通过 `oj-net` 直接互通；在华为云 ECS-2 独立节点部署时，通过轻量 `judge-lb`（Nginx 监听宿主机 `8083:8083`，利用 Docker 内置 DNS `127.0.0.11` 动态代理到各 `judge-worker` 副本），同时 ECS-1 注入 `ECS1_REGISTER_IP=<ECS-1内网IP>`，保证双机跨节点双向可达。
6. **判题沙箱最小权限隔离（防环境变量窃密）**：
   - `docker-compose.app.yml` 与 `docker-compose.judge-node.yml` 严禁把全量 `.env` 挂给 `judge-worker`，确保其容器内完全不存在 `LLM_API_KEY`、`JWT_SECRET`、`OPENGAUSS_PASSWORD` 等无关密钥；
   - 编译与运行用户代码的 `subprocess` 仅传入最小干净 `env` 白名单（`PATH`、`HOME`、`TMPDIR`），彻底防止用户代码通过 `print(os.environ)` 泄露配置。
