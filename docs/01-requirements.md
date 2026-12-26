# 01 需求分析文档

> **项目名称**：基于异构微服务与容器沙箱的在线代码评测与 AI Debug Agent 系统（`oj-microservices`）  
> **课程名称**：北京理工大学《软件体系结构原理与方法》小组大作业

---

## 1. 建设背景与目标

传统单体架构的在线代码评测（Online Judge, OJ）系统存在一个典型痛点：代码编译与执行属于**高风险、CPU/内存密集型任务**。一旦有用户提交死循环、递归爆栈或恶意消耗内存的代码，单体进程或宿主机容易被拖垮，直接影响正常的题库浏览和提交接口；同时，遇到高峰期批量提交时，单体架构无法只对“判题”这一计算瓶颈独立扩容。

此外，初学编程的用户在收到 `WA`（答案错误）或 `TLE`（超时）后，往往不知道是哪类边界条件出错，也难以立刻验证自己的修复思路。

因此，本项目的核心目标是构建一个**重技术架构、轻冗余业务**的微服务应用系统：
1. 将高危判题执行与 Web 业务解耦，利用消息队列异步削峰，支持判题节点无状态横向扩容；
2. 采用 **Go + Python 异构语言微服务**，各自发挥并发网关与 AI 生态优势；
3. 将 **AI Debug Agent** 作为独立微服务，通过 Function Calling 主动调用题库服务与判题沙箱接口，实现“错因分析 -> 生成边界测试数据 -> 沙箱试运行验证”的闭环；
4. 全系统完成 Docker 容器化封装、OpenGauss 持久化、华为云双节点部署与体系结构定量评估。

---

## 2. 功能性需求（极简高价值闭环）

为突出软件体系结构与微服务核心技术、避免业务功能膨胀，本系统只保留最核心的 4 项功能域：

### FR-1 用户认证与统一入口治理（`gateway-auth`）
- 支持用户注册、登录与个人信息查询，基于 JWT（HS256）完成无状态鉴权；
- 对所有下游微服务提供统一路由转发，自动剥离/校验外部访问路径，阻止公网直接访问 `/internal/v1/*` 内部接口；
- 针对代码提交与 AI 诊断接口实行基于用户的限流，针对 AI 服务配置熔断降级。

### FR-2 题库管理与幂等异步提交（`problem-submission`）
- 预置 106 道算法题（含 Hot 100，含样例与隐藏测试用例），支持管理员新增、编辑题目与隐藏测试点；
- 提供服务端分页与关键词检索的题目列表、题目详情（隐去隐藏测试用例）、个人提交历史与单次提交结果查询；
- 用户提交代码后，支持通过 `Idempotency-Key` 防止短时间内重复点击造成多次判题；记录先以 `PENDING` 写入 OpenGauss，随后投递至 RabbitMQ 即刻返回提交 ID，由前端轮询最终状态；后台每分钟扫描超过 5 分钟仍滞留于 `PENDING/JUDGING` 的任务并补偿置为 `SE`。

### FR-3 弹性隔离代码判题（`judge-worker`）
- 消费 RabbitMQ 中的判题任务，支持 `python` 和 `cpp` 两种语言；
- 在限制了 CPU 时间（如 2000ms）、内存上限（如 256MB）和进程数的沙箱环境中逐个运行测试用例（编译期与运行期均施加 `prlimit` 限制）；
- 精确输出 9 种标准状态：`PENDING` / `JUDGING` / `AC` / `WA` / `TLE` / `MLE` / `RE` / `CE` / `SE`，并记录耗时、内存、通过用例数及首个失败用例信息回写题库服务；
- 对外（内网）暴露 `dry-run` 试运行接口，供 AI Debug Agent 验证构造的边界用例或修复代码。

### FR-4 AI Debug Agent 闭环诊断（`ai-agent`）
- 当用户针对某次提交触发“AI 诊断”时，支持**完整修复（`fix`）**与**启发提示（`hint`，不直接给出完整代码）**双模式，以及保留最近 6 条对话的多轮追问（`history`）；Agent 通过工具调用（Function Calling）自主完成以下步骤：
  1. 调用 `problem-submission` 内部接口获取题目描述、用户代码、报错输出与首个失败用例（用户代码以 `<untrusted_student_code>` 标签隔离）；
  2. 结合大模型能力定位逻辑 bug 或时间复杂度瓶颈，生成修复建议或引导性问题；
  3. **调用 `judge-worker` 内部 `dry-run` 接口**（默认上限 `AI_MAX_DRY_RUN_CALLS=2`，`hint` 模式上限 `1`），把边界用例或修复后代码放入真实沙箱试运行并拿到运行结果；
  4. 通过 SSE（Server-Sent Events）将工具调用过程、诊断结论与 Token 用量（`usage`）流式推给前端，并暴露 Prometheus 指标 `ai_llm_tokens_total`。
- 支持 Redis 诊断结果缓存、同键并发请求合并（Singleflight）及 `LLM_MOCK_MODE` / 超时规则降级策略。

---

## 3. 非功能性需求（直接对应架构评估指标）

| 质量属性 | 量化指标要求 | 实现手段 |
| :--- | :--- | :--- |
| **性能（Performance）** | 热点题目详情查询在 Redis 缓存命中下 P99 < 50ms；代码提交接口因异步解耦，P99 < 100ms | Redis 热点缓存 + RabbitMQ 异步削峰 |
| **可扩展性（Scalability）** | 仅通过增加 `judge-worker` 容器副本数（1 -> 2 -> 4），批量判题总吞吐量呈近似线性提升，无需修改任何代码 | `judge-worker` 无状态设计 + Nacos 服务发现 + MQ 竞争消费（Prefetch=1） |
| **可用性与容错（Availability）** | 当 `ai-agent` 容器停机/无响应时，网关在连续失败后触发熔断快速返回 `50301`；当云端 LLM API 超时（>25s）或限流时，`ai-agent` 内部捕获并返回规则降级提示（`50302`），主干“看题-提交-判题”链路保持 100% 可用 | Go `gobreaker` 熔断器 + 独立超时控制 + 服务隔离 |
| **安全性与隔离（Security）** | 用户提交死循环或读取环境变量代码时，单个判题任务在时间上限内强制结束并释放资源，且无法获取业务密钥或影响同机 Web 服务 | 容器级 `mem_limit` / `pids_limit` + 非 root 用户 + `prlimit` 资源限制 + 最小环境变量白名单 |
| **可部署性与可观测性** | 全部组件支持容器化编排部署，支持华为云 SWR 镜像拉取部署，4 个服务均暴露 `/health` 和 `/metrics` | 多阶段 Dockerfile + Prometheus + Grafana |

---

## 4. 明确裁剪范围（Out of Scope）

为防止业务膨胀拖垮核心架构质量，以下功能**明确不做**：
- 实时在线竞赛排行榜（ACM/OI 赛制）
- 社区讨论区、点赞评论、题解广场
- 富文本后台管理系统、复杂 RBAC 权限树
- 多语言本地部署大模型（大模型统一调云端 OpenAI 兼容 API）

---

## 5. 任务拆解与依赖顺序（WBS）

本项目按**依赖关系**推进，能并行的环节由 4 名成员同步开展：

```mermaid
flowchart LR
    T0["T0 底座与数据库初始化<br/>(彭启诚)"] --> T1["T1 网关与前端<br/>(陈宏伟)"]
    T0 --> T2["T2 题库与提交服务<br/>(彭启诚)"]
    T3["T3 AI Debug Agent<br/>(武瑷恬，可先Mock单测)"] --> T5["T5 本地全链路联调<br/>(全员)"]
    T4["T4 弹性判题沙箱<br/>(刘罡甫，可先本地单测)"] --> T5
    T1 --> T5
    T2 --> T5
    T5 --> T6A["T6-A 华为云双机+SWR与压测评估<br/>(刘罡甫)"]
    T6A --> T6B["T6-B VMware虚拟机打包<br/>(彭启诚，含云端截图文档)"]
    T6A --> T6C["T6-C 15分钟演示录屏<br/>(武瑷恬)"]
    T6B --> T7["T7 文档截图整合与答辩PPT<br/>(陈宏伟总控 / 全员)"]
    T6C --> T7
```

| 任务编号 | 任务模块 | 负责人 | 前置依赖 | 具体子任务拆解 | 完成标准（Definition of Done） |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **T0** | 底座与数据库验证 | 彭启诚 | 无 | 1. 拉起 `docker-compose.infra.yml`（OpenGauss/Redis/MQ/Nacos）<br>2. 验证 `init_opengauss.sql` 建表、授权、5 道题与 2 个用户哨兵行<br>3. 确定并向陈宏伟同步 Go 连接 OpenGauss 的可用驱动包与参数 | 容器全部 `healthy`，`oj_user` 读写表与序列权限正常，Go 驱动连通性确认 |
| **T1** | API 网关与前端 | 陈宏伟 | `T0`（仅认证连库依赖驱动确认；其余可先用 Mock） | 1. 注册/登录/JWT 签发、启动初始化默认账号与 `/internal/*` 拦截<br>2. Redis 用户级限流与 `gobreaker` 下游熔断<br>3. Nacos 服务发现与 SSE 流式反向代理（`FlushInterval: -1`）<br>4. 极简 3 页面前端 + Nginx 配置 | `go test ./...`、`npm run build`、Docker 构建通过，独立交付 `SOURCE_STRUCTURE.md` 与 `DEFENSE_QA.md` |
| **T2** | 题库与提交服务 | 彭启诚 | `T0` | 1. 题库列表/详情接口（严禁泄露隐藏用例）与 Redis 缓存（支持 `CACHE_ENABLED`）<br>2. 提交接口（`Idempotency-Key` 防重 + 写库 + 发 MQ）<br>3. 供判题机与 Agent 调用的 3 个 `/internal/v1/*` 接口<br>4. 状态部分更新（`JUDGING`）与终态缓存 | `go test ./...`、Docker 构建通过，能接收提交并正确推入 RabbitMQ |
| **T3** | AI Debug Agent | 武瑷恬 | 无（可用 Mock 下游先行单测） | 1. 双模切换（`LLM_MOCK_MODE=true/false`）与超时降级（`50302`）<br>2. Function Calling 联动 `get_submission_context` 与 `run_dry_judge`<br>3. SSE 事件流输出与 Redis 终态结果缓存 | `pytest -v`、Docker 构建通过，Mock 与真实模式下均能跑通两次工具调用闭环 |
| **T4** | 弹性判题沙箱 | 刘罡甫 | 无（可用本地单测先行） | 1. RabbitMQ 消费（`prefetch=1` + Manual Ack）与状态回写<br>2. `python`/`cpp` 受限沙箱（`prlimit` + 最小环境变量白名单 + 文件重定向 + `os.wait4` 测量）<br>3. `/internal/v1/judge/dry-run` 接口与非 root 容器化<br>4. 编写 Locust 压测脚本 | `pytest -v` 覆盖 AC/WA/TLE/RE/CE，Docker 构建且 `--scale judge-worker=3` 无端口冲突 |
| **T5** | 本地全链路联调 | 全员（陈宏伟主持） | `T1`~`T4` 合入 `main` | 1. 用 `-f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml` 一键拉起全栈<br>2. 走通注册登录 -> 交第 5 题触发 TLE -> AI Agent 诊断+沙箱试运行 -> 改对变 AC<br>3. 演练 `docker stop oj-ai-agent` 熔断降级 | 全链路端到端跑通，Nacos 看到 4 个服务在线，Prometheus 抓到指标 |
| **T6-A** | 华为云部署与评估 | 刘罡甫（武瑷恬协助 ATAM） | `T5` | 1. 镜像推送华为云 SWR<br>2. ECS-1 + ECS-2 双机（含 `judge-lb`）VPC 内网部署<br>3. 执行 `04-evaluation-plan.md` 3 组实验并填表截图 | 华为云公网可演示，压测与故障注入实验数据及截图全部补齐 |
| **T6-B** | VMware 虚拟机交付 | 彭启诚 | `T5`、`T6-A` | 1. 配置 Ubuntu 虚拟机（登录密码 `123456`）<br>2. 预装 IDE、代码仓库、离线 Docker 镜像缓存与云端部署截图文档 | 断网下在虚拟机内设 `LLM_MOCK_MODE=true` 执行双 Compose 启动命令可完整拉起并演示 |
| **T6-C** | 15 分钟演示录屏 | 武瑷恬 | `T5`、`T6-A` | 1. 按 `05-deployment-guide.md` 剧本录制源码打包、镜像构建发布、功能操作、部署扩容 4 个片段 | 输出约 15 分钟清晰无卡顿录屏 |
| **T7** | 文档定稿与 PPT | 陈宏伟总控 / 全员 | `T6-A`~`T6-C` | 1. 汇齐课程第 9 页全部文档截图<br>2. 整合 20 分钟答辩 PPT<br>3. 全员按各自 `DEFENSE_QA.md` 交叉模拟提问 | 交付物齐全，每人均能独立回答所写模块的技术细节与架构取舍 |
