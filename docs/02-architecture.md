# 02 软件体系结构设计文档

> 本文档说明 `oj-microservices` 的整体架构风格、服务拆分决策、通信拓扑与关键工程兼容性设计。

---

## 1. 架构风格与技术选型理由

本系统采用 **微服务架构（Microservices） + 事件驱动异步解耦（Event-Driven Architecture） + 工具增强型 AI Agent（Tool-Augmented Agent）**：

1. **为什么必须拆分微服务，而不是单体架构？**
   - **故障与资源隔离**：在线判题需要执行不可信的代码编译与运行，必须把高危、CPU 密集型的 `judge-worker` 与面向用户的 Web API 隔离部署，防止死循环或内存溢出拖垮核心业务。
   - **独立横向扩缩容**：Web 浏览压力大时扩容 `problem-submission`，大量代码集中提交时单独扩容 `judge-worker`（在华为云部署时甚至直接部署在独立的 ECS-2 计算节点上）。
   - **异构语言协作**：网关与题库业务使用 **Go（Gin）**，兼顾高并发处理与极低容器内存占用（华为云实测镜像体积 `39.5 MB` / `45.2 MB`，内存与磁盘占用低）；判题沙箱与 AI Agent 使用 **Python（FastAPI）**，直接复用系统级进程控制与大模型 Tool Calling 生态。

2. **关键技术栈清单**

| 层级 / 模块 | 语言 / 运行时 | 核心框架与组件 | 主要职责 |
| :--- | :--- | :--- | :--- |
| API 网关与认证（`gateway-auth`） | Go 1.22 | Gin、`httputil.ReverseProxy`、`sony/gobreaker`、Nacos Go SDK | 统一入口、JWT 鉴权、滑动窗口限流、熔断降级、SSE 流式转发 |
| 题库与提交服务（`problem-submission`） | Go 1.22 | Gin、OpenGauss 5.0.0（`lib/pq`）、Redis 7、RabbitMQ 3.13（`amqp091-go`） | 题库 CRUD、热点缓存与空值占位、幂等提交、异步投递与超时补偿 |
| AI Debug Agent（`ai-agent`） | Python 3.11 | FastAPI、OpenAI 兼容 Async SDK、`httpx`、Redis、Nacos 配置轮询 | Function Calling 编排、SSE 推送、多模型动态切换（DeepSeek / Qwen） |
| 弹性判题沙箱（`judge-worker`） | Python 3.11 | FastAPI、`pika`、`prlimit`、`subprocess`、`g++` | 消费判题任务、受限编译运行、资源隔离、`dry-run` 试运行接口 |
| 前端与可观测性 | Node 20 / Nginx | Vue 3、Vite、Nginx、Prometheus、Grafana | 刷题与诊断交互、静态托管与反向代理、指标采集与监控看板 |

---

## 2. 总体系统架构图

![总体系统分层架构图](images/diagrams/overall_architecture.png)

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

### 3.2 AI Debug Agent 工具调用流程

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

![华为云双机部署架构图](images/diagrams/cloud_deployment_topology.png)

---

## 5. 关键架构设计与技术决策

围绕异构微服务协作、数据库兼容性、流式响应与资源安全隔离，系统在架构设计层面确定了以下五项关键技术决策：

### 5.1 数据库兼容与内存控制
- **兼容模式与 SQL 规范**：OpenGauss 5.0 基于 PG 9.2 内核，初始化阶段通过 `bootstrap_opengauss.sh` 创建 `DBCOMPATIBILITY = 'PG'` 的业务库以保留空字符串 `''` 语义；建表与种子数据统一采用原生 `ON DUPLICATE KEY UPDATE NOTHING` 语法，并在初始化末尾由 `zz_grant_permissions.sh` 向业务账号授权。
- **驱动与认证策略**：Go 服务采用标准 `database/sql` + `github.com/lib/pq`，容器端配置 `GS_HOST_AUTH_METHOD=md5` 与 `password_encryption_type=1`，保证连接稳定且无需引入额外私有驱动依赖。
- **内存上限控制**：通过 `OTHER_PG_CONF` 显式限制 `shared_buffers = 256MB`、`max_process_memory = 3GB` 及容器 `mem_limit: 3g`，使 OpenGauss 在 8 GiB 主机上可与其他服务稳定共存。

### 5.2 服务注册与跨节点通信
- **统一命名空间映射**：Nacos 2.x 控制台默认显示为 `public`，底层 API 与 SDK 实际使用空字符串 `""`。各服务在配置加载时统一将 `"public"` 规范化为 `""`，避免 Go 与 Python 注册到不同命名空间。
- **双机跨节点可达性**：`judge-worker` 在 Compose 中仅声明 `expose: ["8083"]`，不绑定宿主机端口，以支持 `--scale judge-worker=N` 扩容；云端 ECS-2 由前置 `judge-lb`（Nginx `:8083`）借助 Docker 内置 DNS 动态轮询各副本。ECS-1 通过 `ECS1_REGISTER_IP` 注册私网 IP，确保跨节点服务发现与内部调用互通。

### 5.3 SSE 实时流式转发
- `gateway-auth` 对 `/api/v1/ai/diagnose` 代理链路显式配置 `FlushInterval: -1`、`DisableCompression: true`（剥离 `Accept-Encoding`）以及 `ResponseHeaderTimeout: 60s`，不设置总请求超时，保证下游 `ai-agent` 的 SSE 事件块实时刷出而不被代理层缓冲或中途截断。

### 5.4 判题沙箱安全与资源隔离
- **进程级资源约束**：由于 `judge-worker` 同时运行 FastAPI、RabbitMQ 消费者与 Nacos 心跳线程，执行子进程不使用存在多线程死锁风险的 `preexec_fn`，统一采用 Linux `prlimit` 对编译期（`--as=448MB --fsize=16MB`）和运行期（Python 保底 `192/+64MB`、C++ 保底 `64/+32MB`、上限 `448MB`、`--fsize=1MB`）施加资源上限。
- **计时与内存采集**：`RLIMIT_CPU` 设为 `math.ceil(time_limit_ms / 1000.0) + 1` 并配合 wall-clock 监控判定 `TLE`；内存峰值通过 `os.wait4` 单次获取，结合 `ru_maxrss` 与 `MemoryError` / `std::bad_alloc` 判定 `MLE`。
- **最小权限与密钥隔离**：`judge-worker` 容器不挂载全量 `.env`，且编译与运行子进程仅传入 `PATH`、`HOME`、`TMPDIR` 最小环境变量白名单，防止不可信代码读取数据库密码或 API Key。

### 5.5 Nacos 动态模型配置与密钥隔离
- `ai-agent` 在 Nacos 模式下每 5 秒轮询 `ai-agent-llm.json`（`DEFAULT_GROUP`），支持在运行期切换默认模型提供方或增改 OpenAI 兼容端点，无需重启容器。
- 配置文件中仅保存 `api_key_env`（环境变量名引用）而不存放明文密钥，密钥仍保留在容器环境变量中；当配置解析失败或格式不合法时保留上一次有效配置，保证线上服务可用性。
