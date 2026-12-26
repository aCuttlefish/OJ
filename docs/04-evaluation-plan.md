# 04 软件体系结构分析与评估方案

> 本文档直接对应课程大作业第 7 页（3）“对完成的软件体系结构进行分析与评估，给出评估的详细过程”，也是答辩 PPT 的核心章节之一。评估方法采用 **ATAM（Architecture Tradeoff Analysis Method，架构权衡分析方法）定性分析 + Locust 压测与故障注入定量实验**。

---

## 1. ATAM 质量属性效用树（Utility Tree）

```text
系统总体效用
├── 性能 (Performance)
│   ├── 热点读取延迟: 题库高频查询响应时间 [H, M] -> Redis 缓存
│   └── 峰值提交延迟: 并发提交接口快速响应 [H, H] -> RabbitMQ 异步削峰
├── 可扩展性 (Scalability)
│   └── 判题吞吐扩展: 高峰期仅扩容判题容器即可线性提速 [H, H] -> 无状态 Worker + 竞争消费
├── 可用性与容错 (Availability)
│   └── 局部故障隔离: AI Agent 或外部 LLM 挂掉不影响主判题链路 [H, H] -> 熔断器 + 独立超时
├── 安全性与资源隔离 (Security & Isolation)
│   ├── 不可信代码防护: 死循环/爆内存代码不拖垮 Web 与宿主机 [H, H] -> prlimit + 容器限额 + 最小环境变量白名单
│   └── AI 诊断越权防护: Prompt 注入不能读取其他用户提交 [H, M] -> 开流前归属校验 + 工具参数锁
├── 可测试性 (Testability)
│   └── 离线 Agent 闭环: 无外网/API Key 时仍可验证工具协作 [H, M] -> Mock Agent + 可注入下游传输层
└── 可修改性 (Modifiability)
    └── 异构扩展: 独立替换 AI 模型或新增判题语言不影响其他服务 [M, M] -> REST 契约 + 异构微服务
```
*注：`[重要性, 实现难度]` 取值 `H`（高）、`M`（中）、`L`（低）。*

---

## 2. 核心质量属性场景（Quality Attribute Scenarios）

| 场景编号 | 质量属性 | 刺激源与刺激 | 环境 | 制品 | 期望响应与度量指标 | 对应架构策略 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **S1** | **性能（削峰）** | 50 个并发用户同时提交代码 | 正常运行时，题库服务与 MQ 正常（压测调高限流阈值） | `problem-submission` + RabbitMQ | 提交接口不等待编译运行，直接入库并投递 MQ，**P99 响应时间 < 100ms，错误率 0%** | 异步事件驱动架构 |
| **S2** | **可扩展性** | 积压 60 份耗时代码判题任务（如第 5 题质数统计） | 华为云或本地 Docker 环境 | `judge-worker` | 仅将 `judge-worker` 副本数从 **1 扩至 2 再扩至 4**，总耗时显著下降，任务全部正确消费不重复不丢失 | 无状态容器 + MQ `Prefetch=1` 竞争消费 |
| **S3** | **可用性（容错）** | 手动 `docker stop oj-ai-agent` 模拟 AI 服务宕机 | 用户持续访问看题、提交与诊断功能 | `gateway-auth`（`gobreaker`） | 网关触发熔断并返回友好降级提示（`50301`），**看题与代码提交判题功能 100% 正常** | 故障隔离 + 熔断降级机制 |
| **S4** | **安全性（隔离）** | 用户恶意提交 `while True: pass`、分配大数组或 `print(os.environ)` 探密代码 | 判题沙箱运行中 | `judge-worker` | 沙箱在 `time_limit_ms` 附近强杀子进程并上报 `TLE`/`RE`，**无法获取全栈密钥，同容器后续正常提交与主站 API 无卡顿** | 容器资源限额 + `prlimit` + 最小环境变量白名单 + 文件重定向 |
| **S5** | **可修改性/缓存性能** | 重复请求同一道题与相同错误代码的 AI 诊断 | 高频访问场景 | `problem-submission` & `ai-agent` | Redis 缓存命中后，题目详情延迟显著下降，AI 诊断响应由数秒降至几十毫秒，LLM Token 消耗归零 | 旁路缓存（Cache-Aside） |
| **S6** | **可用性（LLM 降级）** | 云端 LLM 超时、限流、鉴权失败或断网 | 主干服务正常、用户正在请求 AI 诊断 | `ai-agent` | 在 `LLM_TIMEOUT_SECONDS` 内结束等待；流式先输出规则摘要再发 `error{50302}`，非流式返回 HTTP 200 + `code:50302`；看题、提交和判题不可用率为 0% | 独立超时 + 规则降级 + 降级结果不缓存 |
| **S7** | **安全性（访问控制）** | 用户 A 请求用户 B 的 `submission_id`，或在提问中诱导模型查询其他提交 | AI 诊断请求到达、尚未开启 SSE | `ai-agent` | 越权请求在开流前返回 403 + `40301`；模型篡改工具参数时执行器拒绝调用，其他提交内容不进入模型上下文 | 前置归属校验 + `submission_id` 工具级一致性锁 |
| **S8** | **可测试性/可演示性** | 无外网、无 API Key、无真实 Redis | 本地单测或 VMware 离线验收 | `ai-agent` | `LLM_MOCK_MODE=true` 时仍调用真实 `dry-run` 完成工具闭环；自动化测试用注入的 HTTP Transport、MemoryCache 与假 LLM 覆盖 58 个用例 | 依赖注入 + 确定性 Mock Agent + Redis fail-open |
| **S9** | **可修改性** | 更换 OpenAI 兼容模型供应商或增加新工具 | 服务配置/代码演进 | `ai-agent` | 换供应商只改 `LLM_BASE_URL`、`LLM_MODEL`；新增工具主要局限于 schema 与执行分支，SSE 事件协议不变 | OpenAI 兼容适配器 + 统一 ToolExecutor |

---

## 3. 敏感点与权衡点分析（ATAM 核心步骤）

### 3.1 全局权衡点与敏感点

1. **权衡点 T1（一致性 vs. 吞吐量与响应速度）**：
   - **选择**：代码提交采用 RabbitMQ 异步判题（最终一致性），且题目详情与提交终态接入 Redis 缓存。
   - **收益**：用户提交请求 P99 从数秒（同步判题）骤降至几十毫秒，系统不会因判题阻塞线程池。
   - **代价**：前端需要短暂轮询结果（约 1 秒延迟），且管理员新增题目时必须主动失效 `oj:problems:list` 缓存，增加了代码复杂度。
2. **权衡点 T2（轻量容器内隔离安全性 vs. 虚拟机内存开销与启动速度）**：
   - **选择**：在受限 Docker 容器内使用非 root 用户 + `prlimit` 资源限制 + 干净 `env` 白名单 + 文件重定向跑代码，而非每次判题通过 `docker.sock` 动态拉起新 Docker 容器（Docker-in-Docker）。
   - **收益**：每次判题启动耗时控制在 20~50ms，不需要向判题容器暴露高危的宿主机 Docker Daemon 权限，VMware 虚拟机内存可控；且通过剥离 `judge-worker` 全量 `.env` 和子进程环境变量白名单防止直接窃密。
   - **代价与演进边界**：同容器进程级隔离与 `oj-net` 内网仍存在同 UID `/proc` 与内网可达边界，但通过外层容器 `mem_limit=512m`、`pids_limit=128`、`no-new-privileges` 满足课程安全边界；生产环境可进一步替换为 `nsjail`/`isolate` + `--network=none` + 独立低权 UID。
3. **敏感点 SP1（`Prefetch` 与 `JUDGE_CONCURRENCY` 并发背压）**：
   - 若 RabbitMQ 消费者一次预取太多任务（如 `prefetch=100`），会导致单个扩容的新副本抢不到任务；必须锁死 `prefetch=1` 并配合 `Semaphore(JUDGE_CONCURRENCY=1)`，才能既保证多副本负载均衡又防止单容器并发 `g++` 编译 OOM。
4. **敏感点 SP2（OpenGauss 连接池与内存参数配置）**：
   - OpenGauss 5.0 默认 `max_process_memory` 按裸机（10~12GB）分配，在 8GB VMware 虚拟机与 4C8G 云主机中需显式调低 `shared_buffers = 256MB`、`max_process_memory = 3GB` 并合理限制 Go 服务数据库连接池上限，防止高并发无缓存查询时触发 OOM。

### 3.2 AI Debug Agent 架构战术映射

| 战术类别 | 具体战术 | 实现落点 |
| :--- | :--- | :--- |
| 故障隔离 | AI 能力独立为微服务；problem 5s、dry-run 20s、LLM 25s 分别设置超时 | `clients.py`、`llm.py` |
| 故障检测与降级 | SDK 异常统一包装、规则化 `50302` 输出、降级计数 | `llm.py`、`agent.py`、`ai_llm_degraded_total` |
| 熔断协同 | LLM 降级使用 HTTP 200 + 业务码 50302，避免把外部模型故障计入网关 5xx 熔断 | `main.py` 非流式响应与 SSE `error` 事件 |
| 依赖切除 | Redis 异常按未命中处理，健康状态只标记 degraded | `cache.py`、`GET /health` |
| 限制资源消耗 | 工具调用轮次上限固定为 4，沙箱试运行次数上限 `AI_MAX_DRY_RUN_CALLS=2`（`hint` 模式为 `1`） | `LLMAgent`、`ToolExecutor` |
| 输入校验与最小权限 | 开流前归属校验；工具内再次锁定 `submission_id` | `main.diagnose()`、`ToolExecutor` |
| 提升性能 | 内容寻址结果缓存；复用前置已取的上下文 | `oj:ai:cache:{sha256}`、`get_submission_context` |
| 可修改性与可测试性 | 依赖注入、OpenAI 兼容后端、MockTransport / MemoryCache / 假 LLM | `create_app()`、`tests/` |
| 可观测性 | 统一 `request_id`、纯 ASGI 访问指标、工具与降级指标 | `observability.py` |
| 服务治理 | Nacos 心跳、`20404` 立即重注册、注册失败指数退避 | `nacos.py` |

### 3.3 AI Debug Agent 敏感点与权衡点

**敏感点：**

1. **SP3（前置校验顺序）**：上下文读取和归属校验必须发生在缓存查询与开流之前；顺序一旦改变，403/404 将无法以正确 HTTP 状态返回，并可能形成越权数据旁路。
2. **SP4（SSE 透传链路）**：本服务的 `X-Accel-Buffering: no` 与网关的 `FlushInterval: -1` 缺一不可，否则实时 token 会被缓冲成一次性响应。
3. **SP5（`LLM_TIMEOUT_SECONDS`）**：阈值过大会拉长失败等待并影响演示，过小会把正常长回答误判为超时；当前默认 25 秒需结合所选模型实测。
4. **SP6（缓存 Key 组成）**：`problem_id`、`language`、`status`、规范化后的 `code`、`user_question` 任一遗漏，都可能让过期或无关诊断被错误复用。

**权衡点：**

| 编号 | 选择 | 收益 | 代价 |
| :--- | :--- | :--- | :--- |
| T3 流式响应 vs. 前置校验 | 先校验、后开流、再调模型 | 401/403/404 能以标准 HTTP 信封返回，越权不可绕过 | 缓存查询和首字节发送必须等待一次提交详情读取 |
| T4 降级使用 HTTP 200 + 50302 | 不用 5xx 表示外部模型故障 | 避免触发网关熔断，AI 故障不向主干外溢 | 与“失败即 5xx”的直觉不同，前端必须识别业务码/SSE 事件 |
| T5 Mock 模式仍调用真实沙箱 | 离线模式保留 `run_dry_judge` | 无 Key 时也能演示真实跨服务闭环 | Mock 诊断仍依赖 `judge-worker` 可用并受排队时间影响 |
| T6 纯 ASGI 观测中间件 | 不使用 `BaseHTTPMiddleware` | 避免 SSE 被包装层缓冲，指标覆盖所有响应 | 需要自行处理响应头与 request ID，代码量增加 |
| T7 流式仅发送 token | 不在 `done` 中增加 `suggested_code` | 保持冻结契约稳定 | 前端无法从流式响应直接取得结构化修复代码，若扩展需团队改契约 |

### 3.4 AI Debug Agent 风险与非风险

**风险（Risk）：**

| 编号 | 风险 | 缓解措施 |
| :--- | :--- | :--- |
| R-A1 | 云端模型断网、无 Key、限流导致核心亮点无法演示 | 默认准备 `LLM_MOCK_MODE=true` 演示路径；真实模式失败时执行 `50302` 规则降级 |
| R-A2 | 单副本 `judge-worker` 且并发度为 1 时，AI `dry-run` 排队超过客户端 20s | 联调时观察 RabbitMQ/工具指标；演示环境固定使用 2 副本降低排队风险 |
| R-A3 | 流式 `done` 不含 `suggested_code`，限制“一键填入修复代码”体验 | 当前保持冻结协议；如需扩展，由组长修改契约后全员同步 |
| R-A4 | Nacos 2.x HTTP v1 在不同小版本返回字段不同 | HTTP 200 且无失败码时接受心跳；`20404` 或非 200 立即重注册 |

**非风险（Non-risk）：**

- `ai-agent` 不直连 OpenGauss、不消费 RabbitMQ，数据库表结构和消息队列消费实现不会直接耦合进本服务；
- Redis 故障按 fail-open 处理，接口仍可完成诊断，只损失缓存收益；
- Prompt 注入导致的跨提交读取由服务端两层 IDOR 校验阻断，不依赖模型自律。

---

## 4. 定量压测与故障注入实验记录表（待刘罡甫实测填入）

> **压测前环境准备**：
> 1. 所有性能实验在 `LLM_MOCK_MODE=true` 下使用 `Locust` 执行（避免打爆外部大模型配额）；
> 2. 压测前在 `.env` 中临时调高 `RATE_LIMIT_SUBMIT_PER_MIN=1000`（或由 `locustfile.py` 并发使用多个账号），避免单用户 20 次/分限流触发 `42901` 影响吞吐测量；测完记得改回默认值 `20`。

### 实验一：Redis 缓存命中对比测试（对应场景 S5 及效用树“热点读取延迟”）
测试接口：`GET /api/v1/problems/1`，并发数 `50`，持续 `30s`。  
*操作方式*：通过修改 `problem-submission` 的环境变量 `CACHE_ENABLED=false` 与 `CACHE_ENABLED=true` 切换对比（**不要停掉 Redis 容器**，否则会引入连接失败报错干扰延迟基线）。

| 实验组 | 平均延迟 (ms) | P95 延迟 (ms) | P99 延迟 (ms) | QPS (req/s) | 错误率 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 无缓存（`CACHE_ENABLED=false`，直连 OpenGauss） | 52.7 | 91 | 110 | 717.4 | 0%（21320 请求 0 失败） |
| 开启 Redis 缓存（`CACHE_ENABLED=true`，`oj:problem:1`） | 49.6 | 64 | 80 | 713.2 | 0%（21214 请求 0 失败） |

> **实测记录（2026-12-22，华为云双机，Locust 2.48.0）**：ECS-1（4C8G）运行 gateway-auth / problem-submission / ai-agent / 中间件，ECS-2（2C4G）运行 judge-worker×2 + judge-lb；Locust 从测试机 124.70.70.203 以 50 并发、spawn-rate 50/s、持续 30s 压测 `http://1.92.152.177:8080/api/v1/problems/1`（经网关）。切换 `CACHE_ENABLED` 后重建 problem-submission 并预热 1 次请求，确认 Redis 出现 `oj:problem:1` 缓存键。两轮 QPS 接近（该并发下吞吐主要受 50 虚拟用户与网关/公网链路往返延迟主导）；缓存命中后 P95 91→64ms（-29.7%）、P99 110→80ms（-27.3%），平均延迟 52.7→49.6ms。原始统计见 `小组作业/results/` 对应 CSV。

### 实验二：异步提交削峰 + 判题副本横向扩容吞吐测试（对应场景 S1/S2）
测试方法：向第 5 题（或带 `time.sleep(0.3)` / 计算耗时约 300ms 的测试程序）连续提交 **60 份任务**，记录接口响应耗时与全部判完总耗时。

| `judge-worker` 副本数 | 提交接口 P99 (ms) | 60 份任务全部判完总耗时 (s) | 判题吞吐量 (jobs/min) | 相对 1 副本加速比 |
| :--- | :--- | :--- | :--- | :--- |
| `1` 个副本 | 788 | 29.52 | 122.0 | `1.00x` |
| `2` 个副本（`--scale judge-worker=2`） | 790 | 15.23 | 236.4 | `1.94x` |
| `4` 个副本（`--scale judge-worker=4`） | 789 | 7.82 | 460.2 | `3.77x` |

> **实测记录（2026-12-22，ECS-2 判题节点 2C4G，`deploy/docker-compose.judge-node.yml --scale judge-worker=N`）**：60 个虚拟用户同时提交第 5 题 Python 代码（`time.sleep(0.3)` 后输出错误答案，每个任务稳定约 0.3s 计算 + `py_compile` 与进程启动开销），经 ECS-2 上的 `judge-lb`（Nginx :8083）轮询到各 `judge-worker` 副本，RabbitMQ `oj.judge.queue` 以 `prefetch=1` 竞争消费。三轮均为 **60/60 正常判完（终态 WA）、0 失败**；提交接口 P99 稳定在 788~790ms（60 并发瞬时突发下异步削峰，提交请求不等待编译/运行），判题吞吐随副本数近线性提升：1→2 副本 1.94×，1→4 副本 3.77×。全量逐份明细与 Locust 统计 CSV 存于 `小组作业/results/exp2_r{1,2,4}_*.csv`。实验前另在 ECS-1 用主 compose 执行 `--scale judge-worker=3` 验证 3 副本正常启动、无端口冲突（RabbitMQ 消费者随扩容由 2 增至 5，随后缩容回 0 恢复为 2）。

### 实验三：熔断降级与死循环安全隔离故障注入（对应场景 S3/S4）

| 故障注入动作 | 观察现象与系统表现 | 恢复/防护耗时 | 是否影响主干业务 |
| :--- | :--- | :--- | :--- |
| 1. `docker stop oj-ai-agent` 后连续请求 `/api/v1/ai/diagnose` | 第 1~3 次：HTTP **503** + `code: 50301`（`ai-agent unavailable: dial tcp 192.168.0.66:8082 connect: connection refused`，约 1.5ms）；第 4~8 次：HTTP **503** + `50301`，消息变为 `ai-agent circuit breaker is open`（约 1.3ms 快速失败）；期间 `GET /api/v1/problems` 200、提交判题 **AC**（0.42s）。`docker start oj-ai-agent` 后 20s 内诊断恢复 HTTP 200 + `code: 0`。 | 熔断打开：连续 3 次失败后立即（<1s）；故障恢复：重启后约 20s（Nacos 重注册 + 熔断半开探测） | 否（看题、提交、判题链路 100% 正常） |
| 2. 提交 Python 死循环 `while True: pass`（第 5 题，`time_limit_ms=1000`） | 判 **TLE**：`time_ms=1201`（wall ≈ 1.62s）、`failed_case.case_index=1`、`actual=""`、`error_output="Time limit exceeded: 超过时间限制 1000 ms"`；进程组被 `os.killpg(SIGKILL)` 强杀，无残留；随后正常提交判 AC。 | 约 1.2s（wall-clock 1.0s + 0.2s 缓冲到点强杀） | 否（同容器后续正常提交 AC，0.42s） |
| 3. 提交异常申请大内存 `a = [1] * (10**9)`（第 1 题） | 判 **RE**：`prlimit --as=256MB` 触发 `MemoryError`（traceback 截断回写 1KB）；`time_ms≈17ms`、`failed_case.case_index=1`；进程退出，内存立即回收。 | <0.5s（进程非零退出即终止） | 否（随后正常提交判 AC） |

> **补充安全验证（2026-12-22 实测）**：① 探密代码 `import os; print('|'.join(sorted(os.environ.keys())))` 的 `failed_case.actual` 仅为 `HOME|LC_CTYPE|PATH|TMPDIR`，未泄露容器内 `INTERNAL_API_TOKEN`、`RABBITMQ_PASSWORD` 等任何密钥（最小环境变量白名单生效）；② 百万字符输出 `print('a' * 2000000)` 触发 `--fsize=1MB` 限制，判 **RE**（`OSError: [Errno 27] File too large`），stdout 回传截断至最前 64KB、失败用例字段截断 500 字符；③ 攻击后紧接提交正常代码判 **AC**（0.42s），判题宿主机全程无卡顿。原始输出见 `小组作业/results/exp3_console.txt`。

### 4.4 2026-12-26 终版实测记录（华为云双 4C8G FlexusX + DeepSeek）

环境：ECS-1（`ecs-23cd-0001`，4C8G，`124.70.82.110` / `192.168.11.39`）+ ECS-2（`ecs-23cd-0002`，4C8G，`120.46.200.69` / `192.168.4.73`），启用真实 `deepseek-chat`、`MLE` 判定、Lua 滑动窗口限流、缓存异常防护及 5 分钟超时补偿扫描。

- **实验一（VPC 内网经网关读 `GET /api/v1/problems/1`，50 并发 × 15s，各 6,200 次，0% 报错）**：
  - 无缓存 → 开启 Redis：均值 `1.52 → 0.81 ms`（`-46.7%`），P50 `1.34 → 0.65 ms`（`-51.5%`），P95 `2.65 → 1.71 ms`（`-35.5%`），P99 `5.35 → 3.15 ms`（`-41.1%`）；
  - 空值缓存防穿透（`/problems/999999`，2,592 次 404，0% 报错）：均值 `0.38 ms`，Redis 写入 `__NOT_FOUND__`（TTL `29 s`）；
  - 直连 `:8081` 饱和压测：有/无缓存均约 `9,100 QPS`（单行主键热页命中 OpenGauss `shared_buffers`，瓶颈转向 JSON 序列化 CPU）；无间隔压测网关 `>4,300 QPS` 时暴露默认 `ReverseProxy` 连接池临时端口耗尽问题，已通过显式配置 `MaxIdleConnsPerHost: 100` 修复。
- **实验二（ECS-2 判题节点水平扩容，60 并发提交 × 0.3s 负载，0% 报错，全部 `WA`）**：
  - `1 副本`：`29.27 s`（`123.0 份/分`，`1.00×`，受理 P50 `52.68 ms`）；
  - `2 副本`：`14.66 s`（`245.5 份/分`，`2.00×`，受理 P50 `31.70 ms`）；
  - `4 副本`：`7.50 s`（`479.7 份/分`，`3.90×`，受理 P50 `29.00 ms`）。
- **实验三（故障注入与安全验证）**：
  - 停 `oj-ai-agent`：连续 4 次调用 `0.63–1.15 ms` 返回 HTTP `503`，主站题库正常 `200`（`2.75 ms`），重启 `22 s` 后恢复 `200`；
  - 死循环 `while True`（限 `1000 ms`）：`1201 ms` 强杀判 `TLE`；
  - 内存超限 `[0] * 10**8`（限 `128 MB`）：`15 ms` 精准判 `MLE`（峰值 `60,080 KB`）；
  - 2 MB stdout 截断至 `64 KB` 判 `RE`；环境变量白名单仅 `HOME,LC_CTYPE,PATH,TMPDIR`；管理端未登录 `401`、`student1` 访问 `403`。
- **AI Debug Agent 实测（真实 DeepSeek，`sid=3`）**：
  - 优化前（未限试运行次数，4 次沙箱调用）：`26.48 s`；
  - 优化后 `fix` 模式（1 次沙箱调用）：`2.06 s`（`3,825 Token`）；`hint` 模式（0 次沙箱调用）：`2.17 s`（`2,430 Token`）；多轮追问（绕过缓存）：`2.12 s`（`2,731 Token`）；Redis 缓存命中：`0.007 s`（`0 Token`）。
