# judge-worker 答辩速记（DEFENSE_QA）

> 面向现场验收：用大白话讲清楚「判题沙箱怎么工作、为什么这么设计、出了问题怎么查」。
> 本人负责模块：`services/judge-worker/`（任务 4 判题沙箱）+ 华为云双机/SWR 部署 + Locust 压测评估。

---

## 1. 一句话定位

`judge-worker` 是 OJ 系统里**唯一运行不可信用户代码**的微服务：它从 RabbitMQ 队列领判题任务，把用户提交的 Python / C++ 代码放进受限沙箱逐个跑隐藏测试用例，判出 8 种状态之一（`AC/WA/TLE/RE/CE/SE`，外加流程中的 `PENDING/JUDGING`），再把结果写回 `problem-submission`。

之所以单独拆成微服务：**隔离 + 可扩展**。死循环、爆内存、狂打输出的代码最多弄死自己这个判题容器，不影响网关和题库；判题慢了只需 `--scale judge-worker=N` 加副本，其它服务一行不改。

## 2. 核心执行流程（背下来）

**MQ 判题链路**：
1. 消费者收到消息（`oj.judge.queue`，routing key `judge.task`），`prefetch_count=1` + 手动 ack；
2. 先 `PUT /internal/v1/submissions/{id}/status` 只传 `{"status":"JUDGING"}`（不覆盖 `total_cases`）；
3. `GET /internal/v1/problems/{pid}/testcases` 拉隐藏用例和题目时间/内存限制；
4. 沙箱判题：C++ 先 `g++ -O2 -std=c++17` 编译；Python 先 `py_compile` 语法检查（语法错误判 `CE`）→ 逐用例执行 → 逐行 `rstrip` 比对；
5. `WA/TLE/RE` 在**首个失败用例处停止**并填 `failed_case`（`case_index` 从 1 开始，字段截断 500 字符）；`AC/CE/SE` 的 `failed_case` 为 `null`；
6. `PUT` 终态回写；回写成功后 `basic_ack`；临时失败重试 3 次仍失败则首次 `nack(requeue=True)` 重投一次，重投仍失败 `nack(requeue=False)` 丢弃，避免数据库挂了时消息死循环。

**dry-run 链路（给 AI Agent 用）**：
`POST /internal/v1/judge/dry-run`（校验 `X-Internal-Token`）→ 参数校验（`code` 非空且 ≤ `JUDGE_MAX_CODE_BYTES`，非法参数 400 + 40001）→ `asyncio.to_thread` 丢进线程池 → 和 MQ 消费**共用同一个 `Semaphore(JUDGE_CONCURRENCY)`** 限流 → 复用同一套沙箱函数 → 无论结果是 `AC/WA/TLE/RE/CE` 都返回 **HTTP 200 + `code: 0`**，真正结论在 `data.status`，报错在 `data.stderr`。`expected_output` 不传、`null` 或 `""` 都视为跳过输出比对（退出码 0 即 AC）。

## 3. 关键设计取舍（老师最爱问）

| 取舍点 | 我们怎么做的 | 为什么 |
| :--- | :--- | :--- |
| 沙箱限制方式 | 用 `prlimit` 命令包裹执行，**不用 `preexec_fn`** | Python 官方警告：多线程进程里 `fork()+preexec_fn` 可能永久死锁。我们的 MQ 消费者本身就是线程，所以不能用 |
| `--cpu` 限制 | `ceil(time_limit_ms / 1000) + 1` 秒 | 如果 1000ms 题直接设 1 秒，内核可能提前发 `SIGXCPU`，被误判成 RE。加 1 秒缓冲，真正的超时由 wall-clock 监控负责 |
| 超时怎么判 | wall-clock `time_limit_ms/1000 + 0.2s`，超时用 `os.killpg` 杀**整个进程组** | 用户代码可能 fork 子进程；只杀主进程会留下孤儿僵尸进程。`start_new_session=True` 让子进程自成进程组，`killpg` 一锅端。另外因 `SIGXCPU`/`SIGKILL` 退出且耗时 `>= time_limit_ms` 也判 `TLE` |
| 内存怎么量 | `os.wait4(pid, 0)` 读单次 `ru_maxrss`（KB） | 不能用 `resource.getrusage(RUSAGE_CHILDREN)`：那是所有历史子进程的最大值，会被之前 g++ 编译的 ~200MB 峰值永久污染，导致 Python 判题内存虚高 |
| 输出怎么收 | stdout/stderr 重定向到工作目录临时文件，结束后只读前 64KB；报错回写截断 1KB | 不能用 `stdout=PIPE`：死循环狂打输出的代码会在截断前先撑爆 512MB 容器（内核管道缓冲/内存堆积）。文件重定向 + 读取上限最安全，另加 `--fsize=1MB` 防爆盘 |
| 虚拟内存兜底 | Python 的 `--as = max(memory_limit_mb, 256) MB` | CPython 解释器自身 + 动态库虚拟地址空间就要占一部分，256MB 以下容易还没跑用户代码就被拒绝。C++ 也一样用 256MB 兜底 |
| 环境变量 | 编译和运行统一 `env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": workdir, "TMPDIR": workdir}` | 严禁继承容器环境变量。就算容器被误注入了密钥，用户代码 `os.environ` 也读不到（测试里专门验证 `JUDGE_WORKER_SECRET`、`INTERNAL_API_TOKEN` 拿不到） |
| 临时目录 | 每次判题 `mkdtemp(prefix="oj_judge_")` 在 `/tmp`，`finally` 里 `rmtree` | 隔离不同提交、不残留垃圾；CE/超时/异常都会清理 |
| 并发控制 | `threading.Semaphore(JUDGE_CONCURRENCY)`，MQ 线程和 dry-run 共享 | 容器 `mem_limit=512m`、`cpus=1.0`，同时跑多个 `g++` 或沙箱容易 OOM；默认并发度 1 |
| dry-run 不阻塞事件循环 | FastAPI 路由里 `await asyncio.to_thread(...)` | 同步 `subprocess` 直接放 `async def` 里会卡死整个事件循环，`/health`、`/metrics` 都响应不了 |
| 状态回写重试 | 3 次短间隔（0.2s / 0.4s），仍失败转 `RETRY` | 防止 problem-submission 短暂抖动导致丢结果；又不至于无限阻塞 `prefetch=1` 的队列 |
| 判题消费者扩容 | `prefetch_count=1` + 无状态 + 手动 ack | 每个副本一次只预取 1 条消息，新扩的副本立刻能抢到任务，负载天然均衡；`--scale judge-worker=4` 吞吐近似线性提升 |

## 4. 最容易踩的坑 / 现场排障

1. **`judge-worker` 不能绑宿主机端口**：Compose 里只能用 `expose: "8083"`。绑了 `ports` 后 `--scale judge-worker=3` 立刻端口冲突。
2. **RabbitMQ 声明参数必须与 Go 发布端完全一致**：exchange `direct/durable/auto_delete=False/arguments=None`、queue `durable/auto_delete=False/exclusive=False/arguments=None`。任何一侧多加 `x-dead-letter-exchange` 之类的参数都会 `406 PRECONDITION_FAILED`，消费者一直连不上。
3. **`/health` 返回 503 是正常的降级信号**：RabbitMQ 断开时按契约返回 HTTP 503 + `down`；Redis/数据库无关，因为 judge-worker 只依赖 RabbitMQ 和 problem-submission。
4. **Nacos 心跳报 `code: 20404`**：说明实例过期被摘了，代码会**立即重新注册**（不是等下一个 5 秒）。另外 `NACOS_NAMESPACE=public` 会被规范化为 `""`（Nacos 2.x 默认命名空间真实 id 是空串），`NACOS_DEREGISTER_ON_EXIT=false` 时退出不注销（ECS-2 多副本共享同一 IP:8083，防止单个副本退出把整组摘掉）。
5. **`time_limit_ms=1000` 死循环被判成 RE？**：检查 `--cpu` 是否写成 1 秒（必须 `ceil(ms/1000)+1`）；我们的测试 `test_python_tle_infinite_loop_1000ms_is_tle_not_re` 专门锁死这一点。
6. **C++ 编译阶段不要套 `RLIMIT_AS`**：`g++` 本身虚拟地址空间很大，套用户级内存限制会误判 CE。编译只设 10 秒超时；内存限制只在执行阶段用 `prlimit --as` 施加。
7. **dry-run 报 400/403 排查**：403 + 40301 是 `X-Internal-Token` 不对（或服务端没配 `INTERNAL_API_TOKEN`）；400 + 40001 是参数不合法（`language` 必须严格小写 `python`/`cpp`，`code` 非空且 ≤ `JUDGE_MAX_CODE_BYTES`，`time_limit_ms` 1..60000，`memory_limit_mb` 1..2048）。
8. **Python 语法错误为什么报 CE 而不是 RE？**：提交代码在编译/语法检查阶段就失败没进入运行，按编译错误语义归 `CE`（和 C++ 编译失败一致）；真正的运行期异常（除零、MemoryError、段错误）才归 `RE`。

## 5. 老师高频提问与标准答法

**Q1：为什么非要把判题拆成一个独立微服务？**
答：因为判题要执行完全不可信的用户代码，是资源消耗和风险最高的环节。拆出来后：① 容器级隔离（`mem_limit=512m`、`cpus=1.0`、`pids_limit=128`、`no-new-privileges`、非 root 用户 `ojjudge`），死循环/爆内存最多影响判题容器；② 可以独立横向扩容 `--scale judge-worker=N`，1/2/4 副本吞吐对比实验证明扩容近乎线性；③ 网关、题库、AI Agent 不跟着判题负载波动。

**Q2：沙箱具体做了哪些隔离？会不会被用户代码逃逸或偷密钥？**
答：分层：① 容器层：非 root、内存/CPU/pids 限额、`no-new-privileges`、最小权限环境变量注入（Compose 不挂全量 env，judge-worker 容器里根本没有 `LLM_API_KEY`、`JWT_SECRET`、`OPENGAUSS_PASSWORD`）；② 进程层：`prlimit --cpu --as --fsize` 限制 CPU/虚拟内存/文件大小；③ 环境：子进程 `env` 白名单只有 `PATH/HOME/TMPDIR`，不继承容器环境变量；④ 文件：工作目录独立、`finally` 清理；⑤ 进程组：超时 `killpg` 杀整组防孤儿进程；⑥ 内核能力：容器内没有 docker.sock，不能横向控制其它容器。答辩里可以如实说：进程级隔离不是强安全边界（同 UID 的 `/proc`、内网可达），生产环境可换 `nsjail`/`isolate` + `--network=none`。

**Q3：为什么不用 Docker-in-Docker，每个提交单独起容器？**
答：课程场景每次判题 20~50ms 启动开销是关键；DinD 要暴露 `docker.sock`（高危，等于把宿主机 root 给判题服务），而且每次拉容器/建命名空间慢、内存开销大。我们用「受限容器 + prlimit + 干净 env + 文件重定向」把启动开销压到毫秒级；安全边界靠容器限额 + 非 root + 最小权限注入满足课程要求，并在 `docs/04-evaluation-plan.md` 权衡点 T2 写清了代价与演进边界。

**Q4：死循环、爆内存、狂打输出分别怎么处理？**
答：① 死循环 `while True: pass`：`prlimit --cpu=ceil(ms/1000)+1` 兜底，同时 wall-clock `limit+0.2s` 到点 `killpg(SIGKILL)` 判 `TLE`；② 爆内存 `a=[1]*(10**9)`：`prlimit --as`（Python 至少 256MB）触发 `MemoryError`，非零退出判 `RE`；③ 狂打输出：stdout/stderr 重定向到文件、`--fsize=1MB` 防爆盘、只读前 64KB 回传/比对；④ 超时/失败用例的输出 `actual` 截断 500 字符，`error_output` 截断 1KB，避免撑爆题库服务 JSON。

**Q5：判题结果怎么保证不丢、不重复消费？**
答：RabbitMQ 持久化消息 + `durable` 队列 + 手动 ack。拿到消息先把提交状态置 `JUDGING`，判完回写终态成功后才 `basic_ack`；如果 problem-submission 临时失败，`Processor` 重试 3 次，仍失败让 Consumer `nack(requeue=True)` 重投一次；重投仍失败 `nack(requeue=False)` 丢弃避免死循环堵死 `prefetch=1` 队列。终态更新是幂等的（按提交 ID 覆盖写），重复消费不会造成错误状态。扩容时多个副本竞争消费但每条消息只投递给一个消费者，不会重复判。

**Q6：为什么 `prefetch_count=1`？多副本扩容怎么验证有效？**
答：如果预取很多（比如 100），一个副本会囤积任务，新扩容的副本抢不到，负载不均；`prefetch=1` 保证每次只拿一条，扩容出来的空闲副本立刻参与竞争。验证：`docker compose ... up -d --scale judge-worker=1/2/4`，向第 5 题连续提交 60 份耗时约 300ms 的任务，用 Locust 统计提交接口 P99 和 60 份全部判完总耗时，1→2→4 副本吞吐应近似线性提升（实验数据回填在 `docs/04-evaluation-plan.md` 实验二）。

**Q7：`/metrics` 里都有什么？怎么证明判题没卡死？**
答：契约要求的三类：`http_requests_total{method,path,status}`、`http_request_duration_seconds{method,path}`（path 用路由模板，防 Prometheus 基数爆炸）、`oj_judge_tasks_total{status="AC|WA|TLE|RE|CE|SE"}`（每次判题/DryRun 终态计数）。Prometheus 抓取 `judge-worker:8083/metrics`（本地 `dns_sd_configs`，云端经 `judge-lb` 或直连）。`/health` 返回 RabbitMQ 连接状态：断开时 503 `down`。

**Q8：Nacos 注册和心跳怎么实现的？为什么不用 SDK？**
答：Python 端统一走 Nacos HTTP v1（8848），不引入 Go SDK / gRPC 依赖，体积小且与 Go 服务在 Nacos 2.3.2 下实测互通。注意细节：注册传裸服务名 `judge-worker`、`groupName=DEFAULT_GROUP`、`ephemeral=true`，空 namespace 不传；心跳 `PUT /nacos/v1/ns/instance/beat` 的 `beat` JSON 必须包含 `ip`、`port`、`"cluster":"DEFAULT"`（不能写 `clusterName`）、`"serviceName":"DEFAULT_GROUP@@judge-worker"`、`weight:1`、`scheduled:true`；返回 `20404` 或非 200 立即重新注册；启动失败指数退避重试，绝不只打一行日志就放弃；`REGISTER_IP` 用于华为云 ECS-2 注册宿主机内网 IP（经 judge-lb 8083 暴露）；`NACOS_DEREGISTER_ON_EXIT=false` 避免多副本单节点退出误摘除整组。

**Q9：state 枚举 8 种分别什么场景？`PENDING`/`JUDGING` 谁写的？**
答：`PENDING` 是提交入库默认值（problem-submission 写）；`JUDGING` 是 judge-worker 领到任务先写；终态 6 种由 judge-worker 判题得出：`AC` 全部用例通过、`WA` 输出不一致、`TLE` 超时、`RE` 运行错误（非零退出/信号/MemoryError）、`CE` 编译或 Python 语法错误、`SE` 系统内部错误（拉不到测试用例/沙箱异常）。AI Agent 的 dry-run 不写数据库，只把 `data.status` 返回给 Agent 工具。

**Q10：为什么 `dry-run` 和 MQ 判题共用一套沙箱函数和信号量？**
答：避免「两套判题逻辑结果不一致」和「dry-run 与 MQ 任务同时编译争抢 CPU/内存导致 512MB 容器 OOM」。`JUDGE_CONCURRENCY=1` 时同一时刻容器内最多只有 1 个编译/运行进程。实验二里 60 份任务 + AI dry-run 混跑也不会雪崩。

## 6. 现场演示可复现命令（备用）

```bash
# 容器内构建与单元测试（Linux）
cd services/judge-worker && pytest -v

# 镜像构建（非 root 用户 ojjudge，含 g++ 与 prlimit）
docker build -t oj-judge-worker:test ./services/judge-worker

# 多副本扩容（严禁给 judge-worker 绑定宿主机端口）
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml \
  --env-file .env up -d --scale judge-worker=3

# 直接验证 dry-run
curl -s -X POST http://127.0.0.1:8083/internal/v1/judge/dry-run \
  -H "X-Internal-Token: <INTERNAL_API_TOKEN>" -H "Content-Type: application/json" \
  -d '{"language":"python","code":"a,b=map(int,input().split())\nprint(a+b)\n","stdin":"1 2\n","expected_output":"3\n"}'
# 预期: HTTP 200 {"code":0,"message":"ok","data":{"status":"AC","stdout":"3\n","stderr":"","time_ms":...,"memory_kb":...}}
```
