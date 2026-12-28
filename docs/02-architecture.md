# 02 软件体系结构设计文档

## 1. 架构风格与服务划分

### 1.1 拆分依据

高校 OJ 有三种不同的等待时间。读题需要尽快返回，正式评测允许排队，AI 诊断则希望在等待模型时逐步看到反馈。模块化单体也能组织这些功能，并对模型调用设置超时。我们选择四个独立运行的后端服务，主要为了单独增加判题吞吐量、把不可信代码移出主机业务进程，并让诊断策略单独迭代。相应代价是多了网络调用、服务发现、故障处理和分布式状态管理。

| 业务能力 | 服务边界与数据职责 | 选择及代价 |
| :--- | :--- | :--- |
| 用户认证和入口治理 | `gateway-auth` 管理用户表，签发和校验 JWT，统一处理路由、限流、熔断 | 下游复用登录身份，内部接口仍需验证调用方。网关自身的可用性会影响所有外部请求。 |
| 题目与提交管理 | `problem-submission` 管理题目、测试点和提交记录，发布正式判题任务并接收结果 | 将题目限制、提交状态与结果放在同一服务内，便于条件更新。数据库写入和消息投递之间仍有失败窗口。 |
| 受限执行 | `judge-worker` 运行测试用例并回写结果，也接受临时试跑。仅在执行期间使用本地工作目录 | 正式判题可单独增加消费者。临时试跑和正式判题共用执行资源，峰值时可能互相等待。 |
| 代码诊断 | `ai-agent` 组织上下文、工具、模型调用和降级，管理诊断缓存 | 模型和提示词可独立调整。新的诊断依赖提交详情接口，还需控制模型成本和等待时长。 |

两个 Go 服务共用一个 openGauss 实例。`submissions.user_id` 引用 `users.id`，跨表约束和数据库故障仍可能同时影响两项业务。四个服务按能力划分，并未做到数据基础设施完全隔离。

### 1.2 AI Debug Agent 的独立部署边界

以学生请求“这次为什么超时”为例，外部大模型负责推理，诊断服务负责控制模型可以看到的提交、允许调用的工具、试跑次数和失败时的响应。题库负责正式记录，判题服务负责运行代码。即便替换模型提供方，外部入口仍可保持 `POST /api/v1/ai/diagnose` 和原有事件格式。

| 可以核查的特征 | 对应实现或验证范围 |
| :--- | :--- |
| 独立进程与制品 | [独立 Dockerfile](../services/ai-agent/Dockerfile)安装本服务依赖，用 Uvicorn 运行 FastAPI。[应用编排](../deploy/docker-compose.app.yml)单列 `ai-agent` 的构建上下文、镜像与容器，服务监听 8082。 |
| 明确的协作接口 | [诊断入口](../services/ai-agent/app/main.py)组织权限和响应。[内部客户端](../services/ai-agent/app/clients.py)经 HTTP 取得提交详情并按需请求试跑。诊断服务不直接读写提交表，也不消费正式判题任务。 |
| 独立演进 | 切换已配置模型可通过 Nacos 热更新。修改提示词或工具策略时，若请求、响应与事件契约兼容，可仅重建并替换诊断镜像。变更共享契约则须协调网关、前端或其他调用方。 |
| 故障边界 | [本地停服实验](evidence/local-20261228/perf/results/s3.log)中，诊断进程停止后网关快速返回 50301，题目仍可读取，新提交最终通过。只重启同版本诊断进程，其余三个进程号保持不变，冷却后诊断恢复。 |
| 独立换版与回退 | [本地换版记录](evidence/local-20261228/s9/README.md)中，只替换诊断进程，在原版和临时修改 Mock 标题的演练版之间切换，再恢复原版。经同一网关核对输出变化，三次诊断均未命中缓存。网关、题库和判题进程号及启动时钟不变。此实验验证了接口兼容时的进程级换版，未覆盖云端滚动发布。 |

### 1.3 技术选型

网关与题库服务用 Go 处理网络转发和数据访问。判题服务与诊断服务用 Python，分别使用子进程资源控制能力和模型 SDK。Go 镜像大小可在[部署文档](05-deployment-guide.md)查阅，运行内存需另行测量。

| 层级 / 模块 | 语言 / 运行时 | 核心框架与组件 | 主要职责 |
| :--- | :--- | :--- | :--- |
| API 网关与认证（`gateway-auth`） | Go 1.22 | Gin、`httputil.ReverseProxy`、`sony/gobreaker`、Nacos Go SDK | 统一入口、JWT 鉴权、滑动窗口限流、熔断降级、SSE 流式转发 |
| 题库与提交服务（`problem-submission`） | Go 1.22 | Gin、OpenGauss 5.0.0（`lib/pq`）、Redis 7、RabbitMQ 3.13（`amqp091-go`） | 题库查询与维护、热点缓存与空值占位、幂等提交、异步投递与超时补偿 |
| AI Debug Agent（`ai-agent`） | Python 3.11 | FastAPI、OpenAI 兼容 Async SDK、`httpx`、Redis、Nacos 配置轮询 | Function Calling 编排、SSE 推送、多模型动态切换（DeepSeek / Qwen） |
| 弹性判题沙箱（`judge-worker`） | Python 3.11 | FastAPI、`pika`、`prlimit`、`subprocess`、`g++` | 消费判题任务、受限编译运行、资源隔离、`dry-run` 试运行接口 |
| 前端与可观测性 | Node 20 / Nginx | Vue 3、Vite、Nginx、Prometheus、Grafana | 刷题与诊断交互、静态托管与反向代理、指标采集与看板展示（需配置数据源和面板） |

---

## 2. 总体系统架构图

![总体系统分层架构图](images/diagrams/overall_architecture.png)

网关直接处理注册、登录和用户查询，访问用户表和限流用 Redis。题库请求由网关转发至 `problem-submission`。提交和诊断分开触发，正式评测不调用大模型。诊断服务获取提交详情时仍会访问题库服务，即便之后可以复用缓存结果。

## 3. 核心业务链路时序图

### 3.1 代码提交与异步判题

图中省略了网关的具体转发和存储组件。学生每次主动提交时，前端生成新键并在本次请求期间禁用按钮。网关校验 JWT、清洗并注入身份头，对提交接口执行滑动窗口限流。题库服务使用用户 ID 和请求键进行 30 秒防重，键缺省时跳过该步骤。

```mermaid
sequenceDiagram
    actor U as 学生前端
    participant G as 网关
    participant P as 题库与提交
    participant Q as RabbitMQ
    participant J as 判题副本
    U->>G: POST /api/v1/submissions
    G->>P: 转发用户身份、源码及可选幂等键
    alt 同一用户在有效期内复用键
        P-->>G: 40901 重复请求
        G-->>U: HTTP 409
    else 新请求，入库与投递成功
        P->>P: 写入 PENDING 记录
        P->>Q: 发布正式任务
        Q-->>P: 发布确认
        P-->>G: HTTP 202 及提交编号
        G-->>U: 返回提交编号
        par 后台评测
            Q->>J: 竞争消费，预取量为 1
            J->>P: 标记 JUDGING，获取测试用例
            J->>J: 编译或检查语法，受限执行并比对
            J->>P: 回写终态、耗时和首个失败信息
            P->>P: 条件更新并删除该提交的缓存
            P-->>J: 回写响应
            J->>Q: 手动确认消费
        and 查询进度
            loop 每秒轮询，直到终态或离开页面
                U->>G: GET /api/v1/submissions/{id}
                G->>P: 查询提交
                P-->>G: 状态和已有结果
                G-->>U: 返回本次查询结果
            end
        end
    end
```

`202` 表示提交已受理。返回受理响应与消费者开始执行的先后次序取决于调度。若投递失败，题库服务尝试将仍处于 `PENDING` 的记录置为 `SE`。若写库后、投递前进程退出，后台每分钟扫描超过 5 分钟没有更新的中间态记录。重复回写不会覆盖已有终态，但消息重投仍可能导致重复执行。处理规则见[接口与消息契约](03-api-contract.md)。

### 3.2 AI Debug Agent 工具调用

下面展示一次未命中缓存、由本请求发起推理的流式诊断。前端与诊断服务之间的请求和 SSE 事件均经网关转发，图中合并显示这一跳。沙箱试跑取决于本次诊断需求。

```mermaid
sequenceDiagram
    actor U as 学生前端
    participant A as AI 诊断服务
    participant P as 题库与提交
    participant L as 外部模型
    participant J as 判题服务
    U->>A: 经网关请求诊断
    A->>P: GET /internal/v1/submissions/{id}/detail
    P-->>A: 题目、提交、失败信息
    A->>A: 检查归属，处理缓存和并发合并
    A-->>U: HTTP 200，开启 SSE
    A->>L: 提交编号、提问和工具定义
    L-->>A: 请求 get_submission_context
    A->>A: 校验工具参数，复用前置详情
    A-->>U: 工具调用及结果摘要
    A->>L: 返回限定范围内的上下文
    opt 模型请求验证边界输入或修复方案
        L-->>A: 请求 run_dry_judge
        A->>J: POST /internal/v1/judge/dry-run
        J-->>A: 试跑结果、输出与耗时
        A-->>U: 试跑工具调用及结果摘要
        A->>L: 反馈试跑证据
    end
    loop 模型输出正文
        L-->>A: 文本增量
        A-->>U: token 事件
    end
    A-->>U: done 事件及用量统计
```

- **开流前**　提交不存在时返回 404，越权返回 403，详情服务异常返回 500。开启缓存时，只有终态且不含追问历史的提交参与结果复用。同进程同键的并发请求可等待首个请求的结果，因此有些请求会在开流前等待。
- **试跑范围**　`fix` 默认最多试跑 2 次，`hint` 最多 1 次，也可以不试跑。没有提供期望输出时只观察程序是否运行成功。单次试跑通过不保证完整测试集通过。
- **故障处理**　网关无法连接诊断进程或熔断器已打开时返回 HTTP 503 和业务码 `50301`。诊断进程可用、外部模型失败时，服务返回规则分析，流式以 `error` 事件携带 `50302` 收尾，非流式使用 HTTP 200 和业务码 `50302`。两种故障分别对应评估场景 S3、S6。[四服务联调](evidence/local-20261228/perf/results/s6.log)中，上游模型替身返回 HTTP 503，诊断服务仍以 HTTP 200 返回基于失败用例的规则分析。

## 4. 华为云双机部署架构图

![华为云双机部署架构图](images/diagrams/cloud_deployment_topology.png)

ECS-1 运行入口、题库、AI 诊断和中间件，ECS-2 承载判题负载。**正式评测**由各副本从 RabbitMQ 竞争消费。**同步试跑和监控采集**通过 ECS-2 的 `judge-lb` 转发 HTTP 请求。多个副本共用一个注册入口，因此 Nacos 可显示一个判题地址，RabbitMQ 同时显示多个消费者。监控入口可达不能单独证明每个副本都健康。

[判题节点编排](../deploy/docker-compose.judge-node.yml)不为每个 worker 绑定独立的宿主机端口。运维人员通过 `--scale judge-worker=N` 手动调整副本数，新副本启动后自动参与消费。当前没有按负载自动调整副本数的控制器。题库服务在现有编排中指定了容器名和宿主机端口，若需要多副本，需先调整命名、端口映射和服务发现策略。

## 5. 关键架构设计与技术决策

### 5.1 数据库兼容与内存控制

初始化脚本 `bootstrap_opengauss.sh` 创建 `DBCOMPATIBILITY = 'PG'` 的业务库，保留空字符串语义。种子数据使用 `ON DUPLICATE KEY UPDATE NOTHING`，由 `zz_grant_permissions.sh` 授权。Go 服务通过 `database/sql` 与 `github.com/lib/pq` 访问数据库，部署模板采用 `GS_HOST_AUTH_METHOD=md5` 和 `password_encryption_type=1`。在 8 GiB 主机上，`shared_buffers` 设为 256 MB，`max_process_memory` 设为 3 GB，数据库容器设 `mem_limit: 3g`，为其余服务预留资源。

### 5.2 服务注册与跨节点通信

Nacos 的 `public` 命名空间在接口中按空字符串处理，避免 Go 与 Python 实例注册到不同空间。ECS-1 使用 `ECS1_REGISTER_IP` 注册可跨主机访问的私网地址。ECS-2 注册 `ECS2_PRIVATE_IP:8083`，由 Nginx 通过 Docker 内置 DNS 解析可用 worker。各副本退出时跳过主动注销，避免缩容时移除共享地址。

### 5.3 SSE 实时流式转发

网关分别为题库和诊断服务创建熔断器，按下游独立计数。AI 代理使用 `FlushInterval: -1`、`DisableCompression: true` 并移除 `Accept-Encoding`。收到响应头时即可判断本次代理是否成功，无需等待全部正文。网关等待 AI 响应头的上限为 60 秒，不设整个 SSE 请求的总时长。模型客户端默认的 25 秒超时只约束模型请求，多轮工具调用、沙箱执行和同键等待仍会增加总耗时。

### 5.4 判题沙箱安全与资源隔离

编译和运行通过 Linux `prlimit` 管理子进程，避免在多线程进程使用 `preexec_fn`。编译期虚拟地址空间限制为 448 MiB，单文件上限为 16 MiB。运行期限额按语言和题目配置计算，具体边界见[详细设计](06-detailed-design.md)。单文件上限为 1 MiB。

运行时以 `ceil(time_limit_ms / 1000) + 1` 秒设置 CPU 上限，另由墙钟计时控制超时。进程结束时通过 `os.wait4` 取得内存峰值，结合内存分配异常判断 `MLE`。子进程仅显式传入 `PATH`、`HOME` 和 `TMPDIR`。这些限制降低资源耗尽和直接泄露环境变量的风险，多个任务仍共享容器内的操作系统环境。

### 5.5 Nacos 动态模型配置

在 Nacos 模式下，`ai-agent` 默认每 5 秒轮询 `DEFAULT_GROUP` 中的 `ai-agent-llm.json`。在凭据已注入的前提下，可以切换默认提供方或调整兼容端点。部署时使用 `api_key_env` 引用环境变量名，避免把明文模型密钥写入配置中心。若 JSON 解析失败，沿用上一次有效配置。更换未注入的环境变量需要更新容器配置。
