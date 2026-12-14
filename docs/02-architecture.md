# 02 软件体系结构设计文档

> 本文档对应课程大作业第 7 页（2）“软件体系结构的设计”与第 9 页“设计文档-架构设计”。

---

## 1. 架构风格与技术选型理由

本系统采用 **微服务架构（Microservices） + 事件驱动异步解耦（Event-Driven Architecture） + 工具增强型 AI Agent（Tool-Augmented Agent）**：

1. **为什么必须拆分微服务，而不是单体架构？**
   - **故障与资源隔离**：在线判题需要执行不可信的代码编译与运行，必须把高危、CPU 密集型的 `judge-worker` 与面向用户的 Web API 隔离部署，防止死循环或内存溢出拖垮核心业务。
   - **独立横向扩缩容**：Web 浏览压力大时扩容 `problem-submission`，大量代码集中提交时单独扩容 `judge-worker`（在华为云部署时甚至直接部署在独立的 ECS-2 计算节点上）。
   - **异构语言协作**：网关与题库业务使用 **Go（Gin）**，兼顾高并发处理与极低容器内存占用（单镜像约 20~30MB，非常适合 VMware 虚拟机演示）；判题沙箱与 AI Agent 使用 **Python（FastAPI）**，直接复用系统级进程控制与大模型 Tool Calling 生态。

2. **关键技术栈清单**
   - **API 网关与服务治理**：Go 1.22、Gin、`httputil.ReverseProxy`、`sony/gobreaker`（熔断器）、Nacos SDK
   - **业务与持久化**：Go 1.22、OpenGauss 5.0.0（PostgreSQL 协议兼容）、Redis 7、RabbitMQ 3.13（`amqp091-go`）
   - **AI Agent**：Python 3.11、FastAPI、OpenAI-compatible Async SDK（Function Calling + SSE）、`httpx`、`redis`
   - **弹性判题沙箱**：Python 3.11、FastAPI、`aio-pika` / `pika`、`subprocess` + `resource.setrlimit`、`g++`
   - **前端与监控**：Vue 3 + Vite + Nginx、Prometheus + Grafana

---

## 2. 总体系统架构图

```mermaid
flowchart TB
    User["用户浏览器 (Vue 3 SPA)"] --> Nginx["Nginx 静态托管与反向代理 (:80)"]
    Nginx -->|"/api/*"| GW["gateway-auth (Go :8080)\nJWT鉴权 | 限流 | 熔断 | SSE透传"]

    subgraph Registry["服务注册与配置中心"]
        Nacos["Nacos 2.3.2 (:8848 / :9848)"]
    end

    GW -.->|"服务发现"| Nacos
    PS -.->|"注册"| Nacos
    AI -.->|"注册与发现"| Nacos
    JW -.->|"注册"| Nacos

    GW -->|"HTTP REST"| PS["problem-submission (Go :8081)\n题库 | 提交幂等 | 状态管理"]
    GW -->|"HTTP / SSE流式"| AI["ai-agent (Python :8082)\nDebug Agent | Function Calling"]

    PS -->|"SQL读写"| OG[("OpenGauss 5.0 (:5432)")]
    PS -->|"热点缓存/幂等键"| RD[("Redis 7 (:6379)")]
    GW -->|"限流计数"| RD
    AI -->|"诊断结果缓存"| RD

    PS -->|"Publish judge.task"| MQ[["RabbitMQ 3.13 (:5672)\noj.judge.exchange -> oj.judge.queue"]]
    MQ -->|"Consume (Prefetch=1)"| JW["judge-worker (Python :8083)\n受限沙箱 | 支持多副本横向扩容"]

    JW -->|"PUT /internal/v1/submissions/:id/status"| PS
    AI -->|"Tool 1: GET /internal/v1/submissions/:id/detail"| PS
    AI -->|"Tool 2: POST /internal/v1/judge/dry-run"| JW
    AI -->|"OpenAI兼容API"| LLM["云端大模型 API\n(DeepSeek / 通义千问 / ModelArts)"]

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
    G->>G: 校验JWT + 令牌桶限流 + 注入 X-User-Id
    G->>P: 转发请求
    P->>R: SETNX oj:idem:{user_id}:{key} (TTL 30s)
    alt 重复提交
        P-->>G: 返回 40901 Duplicate Submission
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
    J->>P: PUT /internal/v1/submissions/{id}/status (AC/WA/TLE/RE/CE)
    P->>D: UPDATE submissions 终态与耗时
    P->>R: 缓存终态 oj:submission:{id} (TTL 120s)
    J->>Q: BasicAck 确认消息消费完成

    loop 前端轮询 (每 1s)
        U->>G: GET /api/v1/submissions/{id}
        G->>P: 查缓存 / OpenGauss
        P-->>U: 返回判题终态与 failed_case_json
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
    G->>G: 检查 gobreaker 熔断状态 (若AI挂掉直接快速降级)
    G->>A: 反向代理流式透传 (FlushInterval: -1)
    A->>A: 检查 Redis 缓存 oj:ai:cache:{sha256}
    A->>L: 发送题目上下文 + Function Definitions
    L-->>A: 返回 tool_call: get_submission_context(submission_id)
    A-->>U: SSE event: tool_call
    A->>P: GET /internal/v1/submissions/{id}/detail (X-Internal-Token)
    P-->>A: 返回题目、代码、报错、failed_case
    A-->>U: SSE event: tool_result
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
        subgraph ECS1["ECS-1 核心节点 (4C 8G)"]
            FE["frontend + gateway-auth (:80 / :8080)"]
            Core["problem-submission (:8081) + ai-agent (:8082)"]
            Infra["OpenGauss + Redis + RabbitMQ + Nacos"]
            Obs["Prometheus + Grafana"]
        end

        subgraph ECS2["ECS-2 独立判题计算节点 (2C 4G)"]
            JW1["judge-worker #1"]
            JW2["judge-worker #2"]
            JWn["judge-worker #N (按需扩容)"]
        end
    end

    SWR["华为云 SWR 容器镜像仓库"] -.->|"docker pull"| ECS1
    SWR -.->|"docker pull"| ECS2

    ECS2 -->|"VPC内网直连 :5672 / :8848 / :8081"| ECS1
    Core -->|"内网调用 dry-run :8083"| ECS2
```

---

## 5. 关键工程兼容性设计与避坑记录

在架构实现阶段，以下四个技术细节已提前锁定在设计中，各服务必须严格遵守：

1. **OpenGauss 认证与驱动兼容**：
   - OpenGauss 5.0 容器默认使用 `sha256` 认证方式（而部分旧版 Go PostgreSQL 驱动只认 MD5 或 SCRAM-SHA-256）。
   - 解决方案：优先使用支持 OpenGauss 的 Go 驱动（如 `gitee.com/opengauss/openGauss-connector-go-pq` 或在容器初始化阶段验证 `pgx` / `lib/pq` 与 `pg_hba.conf` 的认证方式），并在 `init_opengauss.sql` 阶段将 JSON 字段统一定义为 `TEXT` 类型，由应用层做 JSON 序列化，彻底规避驱动扩展类型解析差异。
2. **Go 网关代理 SSE 流式输出的缓冲问题**：
   - Go 标准库 `httputil.ReverseProxy` 默认不会立即刷新响应流，会导致 `ai-agent` 的流式打字机效果卡到结束才一次性吐出。
   - 解决方案：`gateway-auth` 在代理 `/api/v1/ai/diagnose` 时，显式设置 `FlushInterval: -1`（立即 flush 每个字节块），并关闭 `Accept-Encoding` gzip 缓冲。
3. **Python `RLIMIT_AS` 虚拟内存限制地板**：
   - Python 解释器启动时动态链接库映射就会占用数十 MB 虚拟地址空间（`RLIMIT_AS`），如果直接把 `RLIMIT_AS` 设得过小（例如 64MB）会导致 Python 解释器根本起不来而误判为 `RE`。
   - 解决方案：在 `judge-worker` 中对 Python 子进程设置 `RLIMIT_AS = max(memory_limit_mb, 256) * 1024 * 1024`（最低兜底 256MB），或区分代码段与数据段限制；同时配合容器层的 `mem_limit: 512m` 防止宿主机 OOM。
4. **Judge Worker 水平扩容时的端口冲突**：
   - `docker compose up --scale judge-worker=4` 启动多个副本时，如果 `judge-worker` 绑定了宿主机端口（如 `8083:8083`），第 2 个副本会直接启动失败。
   - 解决方案：`judge-worker` 在 Compose 文件中**严禁声明 `ports:` 宿主机映射**，仅通过 `expose: ["8083"]` 在 Docker 内部网络 `oj-net` 中被 `ai-agent`（经 Nacos 或内网 DNS）发现调用。
