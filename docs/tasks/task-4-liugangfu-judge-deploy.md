# 任务书 4：弹性判题沙箱与云端部署评估（刘罡甫）

> **致 AI Harness**：在开始写任何代码前，请先读完仓库根目录 `AGENTS.md` 和 `docs/03-api-contract.md`。本模块是体现“为什么非拆成微服务不可”和完成课程第 7 页（3）“体系结构分析与评估”的核心所在。

---

## 1. 基本信息与工作边界

- **负责人**：刘罡甫
- **Git 分支**：`feat/judge-lgf`
- **允许修改的目录**：
  - `services/judge-worker/`
  - `deploy/docker-compose.app.yml`
  - `deploy/docker-compose.judge-node.yml`
  - `deploy/prometheus/`
  - `deploy/nginx/`
  - `deploy/locust/`
  - `docs/04-evaluation-plan.md`（回填实测压测数据）、`docs/05-deployment-guide.md`（补充华为云实际截图说明）
- **禁止修改的文件**：`docs/03-api-contract.md`、`deploy/sql/*`、其他三人的 `services/*` 目录。

---

## 2. 需要实现的模块与功能

### 2.1 `services/judge-worker`（Python 3.11 + FastAPI + RabbitMQ Consumer，容器内监听 `SERVICE_PORT=8083`）

1. **配置读取与双入口架构（同进程运行 FastAPI + 后台 RabbitMQ 消费线程/协程）**：
   - 监听端口固定读取 `SERVICE_PORT`（默认 `8083`）；默认值与并发上限读取 `JUDGE_DEFAULT_TIME_MS`（默认 `2000`）、`JUDGE_DEFAULT_MEMORY_MB`（默认 `256`）、`JUDGE_CONCURRENCY`（默认 `1`）；RabbitMQ 读取 `RABBITMQ_HOST/PORT/USER/PASSWORD/VHOST`。
   - FastAPI 必须注册全局异常处理器（`RequestValidationError` -> HTTP `400` + `code: 40001` 等），提供 `GET /health`（扁平 JSON，RabbitMQ 断开时返回 HTTP `503` `down`）、`GET /metrics`（`http_requests_total{method, path, status}`、`http_request_duration_seconds{method, path}`，及 `oj_judge_tasks_total{status="..."}`）和内部试运行接口 `POST /internal/v1/judge/dry-run`（必须校验 `X-Internal-Token`）。
   - 使用并发信号量（多线程 Consumer 用 `threading.Semaphore(JUDGE_CONCURRENCY)`，或异步通过 `asyncio.to_thread` + `asyncio.Semaphore`；**严禁在协程事件循环中直接阻塞执行同步 `subprocess`**）控制单个 512MB 容器内同时运行/编译的沙箱数量，避免 `dry-run` 与 MQ 任务同时编译触发 OOM。
   - 后台 Consumer 连接 RabbitMQ（启动失败需内置重试等待），严格使用冻结参数声明 `oj.judge.exchange`（`direct`, `durable=True`, `auto_delete=False`, `arguments=None`）和 `oj.judge.queue`（`durable=True`, `auto_delete=False`, `exclusive=False`, `arguments=None`），**设置 `prefetch_count = 1`** 和 **Manual Ack**。
2. **Nacos 服务注册与发现**：
   - 支持 `DISCOVERY_MODE=nacos|static`：
     - `nacos` 模式下把 `NACOS_NAMESPACE` 的 `"public"` 规范化为 `""`（`namespaceId` 为空不传），读取 `NACOS_ADDR` 剥离可能的 `http://` 前缀，优先使用 `REGISTER_IP` 通过 Nacos HTTP v1（`POST /nacos/v1/ns/instance` 传裸 `serviceName=judge-worker`、`groupName=DEFAULT_GROUP`、`ephemeral=true`）注册 `judge-worker`（端口 `8083`）并配合 5s 后台心跳保活（`/beat` JSON 必须完整包含 `ip`、`port`、`"cluster": "DEFAULT"`、`"serviceName": "DEFAULT_GROUP@@judge-worker"`、`"weight": 1`、`"scheduled": true`，遇到 `code == 20404` 或非 200 立即重新注册）；仅当 `NACOS_DEREGISTER_ON_EXIT != "false"` 时退出注销；发现 `problem-submission` 时处理 `404` 空列表并过滤 `healthy && enabled`；
     - `static` 模式下直接使用 `PROBLEM_SERVICE_URL`。
3. **代码判题与安全隔离沙箱（支持 `python` 和 `cpp`）**：
   - 为每次判题在 `/tmp` 下创建唯一临时目录（用完 `finally` 彻底清理）。
   - **最小环境变量白名单（安全硬要求）**：无论是 `g++` 编译还是运行用户 `python`/`cpp` 代码，调用 `subprocess` 时**必须显式传入干净白名单 `env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": workdir, "TMPDIR": workdir}`**，严禁继承容器环境变量。
   - **编译阶段**（针对 `cpp`）：使用 `g++ -O2 -std=c++17 main.cpp -o main` 编译，设置编译超时（如 10 秒）且**不可套用用户级 `RLIMIT_AS` 内存限制**（`g++` 虚拟地址空间较大，否则容易误判）；若编译失败，直接回写状态 `CE` 及截断后的编译报错信息。
   - **执行阶段（逐个运行测试用例）**：
     - **严禁在多线程进程中使用 `preexec_fn`**（Python 官方明确警告 `fork()+preexec_fn` 在多线程下可能永久死锁）：统一改用 `python:3.11-slim` 自带的 Linux 原生 `prlimit` 命令包裹执行（`prlimit --cpu=<cpu_sec> --as=<mem_bytes> --fsize=1048576 -- <cmd>`）：
       - `--cpu`：**必须设为 `math.ceil(time_limit_ms / 1000.0) + 1`**（防止 1000ms 题目设 `1` 秒导致内核提前发 `SIGXCPU` 误判为 `RE`）；
       - `--as`：限制虚拟内存，**务必对 Python 设置最低兜底 `max(memory_limit_mb, 256) * 1024 * 1024`**；
       - `--fsize`：限制输出文件大小（`1048576` 即 1MB 防爆盘）。
     - **文件重定向防 OOM**：严禁使用 `stdout=PIPE` 捕获输出（死循环狂打输出会在截断前先撑爆 512MB 容器）；将 `stdout` 与 `stderr` 重定向到工作目录内的临时文件，运行结束后仅读取前 64KB（报错回写截断至 1KB）。
     - **单次精确内存测量**：严禁使用 `resource.getrusage(resource.RUSAGE_CHILDREN)`（会被历史 `g++` 编译 200MB 峰值永久污染）；必须用 `os.wait4(proc.pid, 0)` 读取单次 `rusage.ru_maxrss`（Linux 下单位即为 KB），或安装 GNU `time` 包通过 `/usr/bin/time -f "%M"` 获取。
     - 同时配置 wall-clock `timeout = time_limit_ms / 1000.0 + 0.2`（`start_new_session=True`），超时强杀整个进程组（`os.killpg`）并判定 `TLE`；**若进程因 `SIGXCPU` 或 `SIGKILL` 退出且耗时 `>= time_limit_ms`，同样必须判为 `TLE`**。
     - 输出比对与失败记录：**`WA`、`TLE`、`RE` 三种失败情况均须在首个失败用例处停止，并填充 `failed_case`**（`case_index` 为 **1-based** 编号，包含 `input`、`expected`、`actual`，超长字符串截断至 500 字符；`TLE`/`RE` 时 `actual` 填已捕获的 stdout 或 `""`，`error_output` 填截断至 1KB 的超时或报错信息）；`AC`/`CE`/`SE` 时 `failed_case` 传 `null`。
     - 全部通过判定 `AC`，记录最大单个用例耗时 `time_ms` 和内存峰值 `memory_kb`。
4. **完整状态机回写**（调用 `problem-submission` 所有 `/internal/v1/*` 接口必须携带请求头 `X-Internal-Token: <INTERNAL_API_TOKEN>`）：
   - 收到 MQ 消息后，先调 `PUT /internal/v1/submissions/{id}/status` 仅传 `{"status": "JUDGING"}`；
   - 调 `GET /internal/v1/problems/{pid}/testcases` 获取测试用例；
   - 判完后再调 `PUT /internal/v1/submissions/{id}/status` 更新终态；回写成功后执行 `basic_ack`（回写异常时重试 2~3 次，避免阻塞队列）。
5. **内部接口 `POST /internal/v1/judge/dry-run`**：
   - 供武瑷恬的 AI Agent 实时验证边界用例或修复代码，复用同一套沙箱执行函数。
   - 参数规范：`stdin: str = ""` 可选（默认空字符串）；`expected_output` 可选，当未传、`None` 或为空字符串 `""` 时均跳过输出比对（退出码为 0 即返回 `AC`）；`time_limit_ms` / `memory_limit_mb` 可选（使用环境变量默认值）。
   - 响应规范：无论被测代码结果是 `AC`/`WA`/`TLE`/`RE`/`CE`，接口始终返回 **HTTP `200` + `code: 0`**，实际结论在 `data.status`，编译/运行错误信息在 `data.stderr`。

### 2.2 容器化安全、双机网络与压测脚本

- **`services/judge-worker/Dockerfile`**：
  - 基于 `python:3.11-slim`，安装 `g++`（安装完清理 `apt` 缓存）；
  - 创建非 root 普通用户（如 `ojjudge`）运行服务（`USER ojjudge`）；
  - 只暴露 `EXPOSE 8083`，**严禁在 `docker-compose*.yml` 中对 `judge-worker` 绑定宿主机端口**（云端 ECS-2 已通过 `deploy/docker-compose.judge-node.yml` 中的 `judge-lb` Nginx 代理宿主机 `8083` 转发至多副本）。
- **压测脚本（`deploy/locust/locustfile.py`）**：
  - 编写可复用的 Locust 压测脚本，覆盖：① 题库读取缓存对比测试（配合 `CACHE_ENABLED=false|true`）；② 并发提交代码测削峰延迟与 1/2/4 副本扩容吞吐量对比（支持多用户或调高 `RATE_LIMIT_SUBMIT_PER_MIN`）。

---

## 3. 关键工程避坑提醒（务必落实）

1. **千万不要给 `judge-worker` 绑宿主机端口**：
   - 否则 `docker compose up --scale judge-worker=4` 会立刻报端口占用冲突。
2. **杀掉超时子进程要杀整个进程组**：
   - 启动子进程时用 `start_new_session=True`，超时时用 `os.killpg(os.getpgid(proc.pid), signal.SIGKILL)`，防止用户代码 fork 子进程变成孤儿僵尸进程。
3. **输出大小截断**：
   - 如果用户代码在循环里疯狂 `print("a")`，可能产生几十 MB stdout 导致题库服务 JSON 崩溃。必须对捕获的 `stdout` / `stderr` 做上限截断（例如最多保留 64KB，报错回写截断至 1KB）。

---

## 4. 必须交付的产物与自测清单

### 4.1 目录内必交文件
- `services/judge-worker/Dockerfile`
- `services/judge-worker/requirements.txt`
- `services/judge-worker/SOURCE_STRUCTURE.md`
- `services/judge-worker/DEFENSE_QA.md`
- `deploy/locust/locustfile.py`

### 4.2 自动化验收命令（AI 必须运行并汇报输出）
1. `cd services/judge-worker && pytest -v`：
   - 必须覆盖 `python` 与 `cpp` 的 `AC`、`WA`、`TLE`（含第 5 题 `time_limit_ms=1000` 死循环必须精准判为 `TLE` 而非 `RE`）、`RE`（如 `1/0`）、`CE`（C++ 语法错误）、`/internal/v1/judge/dry-run` 鉴权、缺省/空串 `expected_output` 行为，以及非法参数返回 HTTP `400` + `code: 40001`。
2. `docker build -t oj-judge-worker:test ./services/judge-worker` 构建成功。
3. 多副本扩容测试：`docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --scale judge-worker=3` 确认 3 个容器均正常启动无端口冲突。

---

## 5. 拆解执行清单（按先后顺序勾选）

- [ ] **Step 1 隔离沙箱核心逻辑**：切出 `feat/judge-lgf`，实现支持 `python` 和 `cpp`（`g++` 编译）的沙箱，落实 `prlimit`（含 `RLIMIT_CPU` 整秒兜底）、最小 `env` 白名单、文件重定向、`os.wait4` 内存测量与 `os.killpg` 超时强杀，严格区分 8 种状态并截断超长输出。
- [ ] **Step 2 内部试运行与 MQ 消费**：实现 FastAPI 全局异常处理器、`/health`、`/metrics`、`/internal/v1/judge/dry-run`，以及受 `JUDGE_CONCURRENCY` 信号量保护的后台 RabbitMQ 消费协程（`prefetch=1` + Manual Ack + 状态回写）。
- [ ] **Step 3 Nacos 注册与容器安全加固**：接入 Nacos 注册（支持 `REGISTER_IP` 与 `"public"`->`""`），编写非 root 用户 `Dockerfile`，确认 Compose 中不绑定宿主机端口。
- [ ] **Step 4 单测与本地扩容验证**：跑通 `pytest -v`（覆盖 AC/WA/TLE/RE/CE 与 `dry-run`），验证 `--scale judge-worker=3` 多副本无冲突运行，生成 `SOURCE_STRUCTURE.md` 与 `DEFENSE_QA.md` 并提 PR。
- [ ] **Step 5 华为云双机 + SWR 部署**：构建并推送镜像至华为云 SWR（配置 `IMAGE_REGISTRY`/`IMAGE_TAG`），按 `docs/05-deployment-guide.md` 在 ECS-1（设 `FRONTEND_PORT=80`、`ECS1_REGISTER_IP`、`PROMETHEUS_CONFIG=./prometheus/prometheus.cloud.yml`）与 ECS-2（同步共享密钥并配置 `judge-lb`）完成部署并保留截图撰写《Docker 部署文档》与《华为云部署文档》。
- [ ] **Step 6 压测评估报告**：编写 `deploy/locust/locustfile.py`，执行 `docs/04-evaluation-plan.md` 中的三组实验（`CACHE_ENABLED` 缓存对比、1/2/4 副本扩容吞吐量、熔断与死循环故障注入），回填实测数据与截图完成体系结构评估报告。
