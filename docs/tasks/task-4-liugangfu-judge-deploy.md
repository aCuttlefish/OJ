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
  - `docs/04-evaluation-plan.md`（回填实测压测数据）、`docs/05-deployment-guide.md`（补充华为云实际截图说明）
- **禁止修改的文件**：`docs/03-api-contract.md`、`deploy/sql/*`、其他三人的 `services/*` 目录。

---

## 2. 需要实现的模块与功能

### 2.1 `services/judge-worker`（Python 3.11 + FastAPI + RabbitMQ Consumer，内部端口 `8083`）

1. **双入口架构（同进程运行 FastAPI + 后台 RabbitMQ 消费线程/协程）**：
   - FastAPI 提供 `GET /health`、`GET /metrics`（额外统计 `oj_judge_tasks_total{status="..."}`）和内部试运行接口 `POST /internal/v1/judge/dry-run`（必须校验 `X-Internal-Token`）。
   - 后台 Consumer 连接 RabbitMQ，声明/订阅 `oj.judge.exchange` -> `oj.judge.queue`（RoutingKey `judge.task`），**必须设置 `prefetch_count = 1`** 和 **Manual Ack**，保证多副本横向扩容时负载均衡且任务不丢。
2. **Nacos 服务注册与发现**：
   - 支持 `DISCOVERY_MODE=nacos|static`；
   - 在 `nacos` 模式下注册 `judge-worker`（端口 `8083`），在华为云 ECS-2 独立节点部署时支持通过环境变量 `REGISTER_IP`（或 `ECS2_PRIVATE_IP`）注册正确可达的内网 IP，并按需发现 `problem-submission` 地址。
3. **代码判题与安全隔离沙箱（支持 `python` 和 `cpp`）**：
   - 为每次判题在 `/tmp` 下创建唯一临时目录（用完 `finally` 彻底清理）。
   - **编译阶段**（针对 `cpp`）：使用 `g++ -O2 -std=c++17 main.cpp -o main` 编译，设置编译超时（如 10 秒）；若编译失败，直接回写状态 `CE` 及截断后的编译报错信息。
   - **执行阶段（逐个运行测试用例）**：
     - 通过 `subprocess.run` / `Popen` 启动受限子进程，使用 `preexec_fn` 设置 `resource.setrlimit`：
       - `RLIMIT_CPU`：限制 CPU 时间；
       - `RLIMIT_AS`：限制虚拟内存，**务必对 Python 设置最低兜底 `max(memory_limit_mb, 256) * 1024 * 1024`**（防止解释器启动就误报 `RE`）；
       - `RLIMIT_FSIZE`：限制输出文件大小（防爆盘）；
     - 同时配置 wall-clock `timeout = time_limit_ms / 1000.0 + 0.2`，超时强杀进程组（`os.killpg`）并判定 `TLE`。
     - 输出比对：去除每行末尾空格及文末多余换行（`rstrip` 按行比对）后与期望输出比对，不一致则立刻停止后续用例并判定 `WA`，记录 `failed_case`（`case_index`、`input`、`expected`、`actual`，过长字符串截断至 500 字符）。
     - 全部通过判定 `AC`，记录最大单个用例耗时 `time_ms` 和估计内存 `memory_kb`。
4. **完整状态机回写**：
   - 收到 MQ 消息后，先调 `PUT /internal/v1/submissions/{id}/status` 更新为 `JUDGING`；
   - 调 `GET /internal/v1/problems/{pid}/testcases` 获取测试用例；
   - 判完后再调 `PUT /internal/v1/submissions/{id}/status` 更新终态；回写成功后执行 `basic_ack`（回写异常时重试 2~3 次，避免阻塞队列）。
5. **内部接口 `POST /internal/v1/judge/dry-run`**：
   - 供武瑷恬的 AI Agent 实时验证生成的边界用例或修复代码，复用同一套沙箱执行函数，支持单组 `stdin` 和可选 `expected_output`。

### 2.2 容器化安全与可扩容配置

- **`services/judge-worker/Dockerfile`**：
  - 基于 `python:3.11-slim`，安装 `g++`（用于 C++ 判题，安装完清理 `apt` 缓存）；
  - 创建非 root 普通用户（如 `ojjudge`）运行服务（`USER ojjudge`）；
  - 只暴露 `EXPOSE 8083`，**严禁在 `docker-compose*.yml` 中绑定宿主机端口**。
- **压测脚本（`deploy/locust/locustfile.py`）**：
  - 编写可复用的 Locust 压测脚本，覆盖：① 题库读取缓存对比测试；② 并发提交代码测削峰延迟与 1/2/4 副本扩容吞吐量对比。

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
   - 必须覆盖 `python` 与 `cpp` 的 `AC`、`WA`、`TLE`（真实跑一段 `while True: pass` 验证能在 ~2s 内强杀返回 `TLE`）、`RE`（如 `1/0`）、`CE`（C++ 语法错误）和 `/internal/v1/judge/dry-run` 接口鉴权与返回。
2. `docker build -t oj-judge-worker:test ./services/judge-worker` 构建成功。
3. 多副本扩容测试：`docker compose ... up -d --scale judge-worker=3` 确认 3 个容器均正常启动无端口冲突。

---

## 5. 拆解执行清单（按先后顺序勾选）

- [ ] **Step 1 隔离沙箱核心逻辑**：切出 `feat/judge-lgf`，实现支持 `python` 和 `cpp`（`g++` 编译）的子进程沙箱、`resource.setrlimit` 限制与 `os.killpg` 超时强杀，严格区分 8 种状态并截断超长输出。
- [ ] **Step 2 内部试运行与 MQ 消费**：实现 FastAPI `/health`、`/metrics`、`/internal/v1/judge/dry-run`，以及后台 RabbitMQ 消费协程（`prefetch=1` + Manual Ack + 状态回写 `problem-submission`）。
- [ ] **Step 3 Nacos 注册与容器安全加固**：接入 Nacos 注册（支持 `REGISTER_IP` 供双机部署），编写非 root 用户 `Dockerfile`，确认 Compose 中不绑定宿主机端口。
- [ ] **Step 4 单测与本地扩容验证**：跑通 `pytest -v`（覆盖 AC/WA/TLE/RE/CE 与 `dry-run`），验证 `--scale judge-worker=3` 多副本无冲突运行，生成 `SOURCE_STRUCTURE.md` 与 `DEFENSE_QA.md` 并提 PR。
- [ ] **Step 5 华为云双机 + SWR 部署**：构建并推送镜像至华为云 SWR，按 `docs/05-deployment-guide.md` 完成 ECS-1 与 ECS-2 VPC 内网部署并保留截图撰写《Docker 部署文档》与《华为云部署文档》。
- [ ] **Step 6 压测评估报告**：编写 `deploy/locust/locustfile.py`，执行 `docs/04-evaluation-plan.md` 中的三组实验（Redis 缓存对比、1/2/4 副本扩容吞吐量、熔断与死循环故障注入），回填实测数据与截图完成体系结构评估报告。
