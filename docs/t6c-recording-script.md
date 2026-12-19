# T6-C 15 分钟演示录屏脚本（武瑷恬）

> 课程规定录屏 15 分钟左右，必须覆盖 4 个环节（见 `docs/05-deployment-guide.md` 第 4 节）。
> 本脚本是可直接照着录的**逐镜台词版**，带命令、预期输出和翻车预案。

---

## 0. 录制前准备（提前一天做完）

### 0.1 环境

| 项目 | 要求 | 检查方式 |
| :--- | :--- | :--- |
| 全栈已跑通 | 4 个微服务 + 前端 + 底座全是 healthy | `docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env ps` |
| `.env` 的 LLM | 演示真机：填好 `LLM_BASE_URL/LLM_API_KEY/LLM_MODEL`；断网/云端演示：`LLM_MOCK_MODE=true` | `docker exec oj-ai-agent env \| grep LLM` |
| 演示账号 | `student1 / Student@2026`、`admin / Admin@2026` | 能登录 |
| 题目第 5 题 | 存在，且隐藏用例够大（能跑出 TLE） | 前端能看到第 5 题 |
| 浏览器 | 提前登录好、打开 F12 网络面板（可选）、窗口 1920×1080 | — |
| 录屏工具 | OBS / 系统录屏，1080p 30fps，开启麦克风 | 先录 10 秒测试音画 |

### 0.2 先跑一次全链路（**必须**，避免现场首次运行）

```bash
# 1) 全栈
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --build
# 2) 确认 4 个服务都在 Nacos 里（控制台 http://localhost:8848/nacos）
# 3) 确认 ai-agent 自己健康
curl http://localhost:8082/health
# 4) 走一遍：登录 -> 第 5 题提交 O(N^2) 代码 -> TLE -> 点 AI 诊断 -> 看完 token -> 复制建议代码 -> 重交 -> AC
```

### 0.3 预先准备的两份提交（省时间，现场直接粘贴）

**A. 会 TLE 的暴力代码（Python，第 5 题 区间质数统计）**

```python
n = int(input())
c = 0
for i in range(2, n + 1):
    for j in range(2, i):
        if i % j == 0:
            break
    else:
        c += 1
print(c)
```

**B. 会 CE 的代码（Python 语法错误）**

```python
n = int(input()
print(n)
```

---

## 1. 时间轴总览

| 时间 | 环节 | 主要画面 |
| :--- | :--- | :--- |
| 00:00–03:00 | ① 源码结构与打包编译 | 目录树、`go test ./...`、`pytest -v`（49 passed） |
| 03:00–06:30 | ② 镜像构建与 SWR 发布 | `docker build`、镜像大小、`docker push`、SWR 控制台 |
| 06:30–11:30 | ③ 核心功能与 **AI Agent 闭环** | 登录 → 提交 → TLE → AI 诊断（两次工具调用）→ 改对 AC |
| 11:30–15:00 | ④ 部署、扩容与容错 | Nacos、RabbitMQ、`--scale judge-worker=2`、`docker stop oj-ai-agent` 触发 50301 |

---

## 2. 分镜脚本

### 分镜 ① 源码结构与打包编译（00:00–03:00）

**画面**：终端在仓库根目录 `oj-microservices/`。

```bash
# 1) 整体目录树（展示 4 个微服务 + frontend + deploy）
ls
# 终端版目录树（若装了 tree：tree -L 4 -I 'node_modules|.git|__pycache__'）
```

**台词**：
> "这是我们基于异构微服务的在线代码评测与 AI Debug Agent 系统。四个微服务：Go 写的网关 gateway-auth 和题库 problem-submission，Python 写的 AI Debug Agent 和判题沙箱 judge-worker；下面是前端和部署编排文件。"

```bash
# 2) Go 服务编译与单测
cd services/gateway-auth && go test ./...
cd ../problem-submission && go test ./...
# 3) Python 服务单测（重点展示 ai-agent）
cd ../ai-agent && pytest -v
```

**画面要点**：`pytest -v` 输出 **49 passed**，滚屏时停一下让评委看到用例名（`test_mock_mode_runs_both_tools_and_streams_sse`、`test_llm_timeout_degrades_in_stream_mode` 等）。

**台词**：
> "AI 服务这边 49 个单元测试全部通过，覆盖 Mock 模式下的两次工具调用闭环、SSE 事件流、400/401/403/404 前置校验、缓存命中跳过模型、以及 LLM 超时的 50302 降级。"

打开 `services/ai-agent/SOURCE_STRUCTURE.md`（或 IDE 目录树）展示 `app/` 分 4 层：接口层、编排层、能力层、适配层。

**台词**：
> "AI 服务内部按接口层、编排层、能力层、适配层分层，依赖全部在 `create_app()` 里注入，所以单测可以替换掉下游服务和模型。"

---

### 分镜 ② 镜像构建与 SWR 发布（03:00–06:30）

**画面**：先打开 `services/ai-agent/Dockerfile` 给评委看一眼。

**台词**：
> "Python 服务用 `python:3.11-slim`，先装依赖再拷代码利用层缓存，创建非 root 用户 appuser 运行，只装 7 个必要包，没有 torch 这类重型库。"

```bash
# 1) 构建
docker build -t oj-ai-agent:v1.0 ./services/ai-agent
# Go 服务是多阶段构建（画面可切 services/gateway-auth/Dockerfile）
docker build -t oj-gateway-auth:v1.0 ./services/gateway-auth
# 2) 看镜像大小
docker images | grep oj-
```

**画面要点**：展示 Go 镜像约 20~30MB、`ai-agent` 体积（结合 `docker history` 说明层缓存）。

```bash
# 3) 登录 SWR 并推送（按实际区域/组织名替换）
docker login -u <区域>@<AK> -p <登录密钥> swr.cn-north-4.myhuaweicloud.com
docker tag oj-ai-agent:v1.0 swr.cn-north-4.myhuaweicloud.com/bit-oj/ai-agent:v1.0
docker push swr.cn-north-4.myhuaweicloud.com/bit-oj/ai-agent:v1.0
# 其余三个服务 + frontend 同理
```

**画面**：切到华为云浏览器，刷新 SWR 控制台，展示 5 个镜像已入库。

---

### 分镜 ③ 核心功能与 AI Agent 闭环（06:30–11:30，**重点**）

**3.1 登录与看题（06:30–07:30）**

1. 浏览器打开 `http://localhost:3000`；
2. 用 `student1 / Student@2026` 登录；
3. 进入题目列表 → 点第 5 题 → 读题目描述与样例。

**3.2 提交会 TLE 的代码（07:30–08:30）**

4. 把「准备代码 A」粘进编辑器，语言选 Python，点击提交；
5. 状态从 `PENDING` → `JUDGING` → **`TLE`**；
6. 打开该提交详情，展示 `failed_case`（第 6 个用例，输入 `200000`）。

**台词**：
> "判题结果是 TLE，通过 5 个用例、第 6 个超时，失败了，这就是接下来要交给 AI Agent 的输入。"

**3.3 点「AI 诊断」——录清楚 SSE 事件（08:30–10:30，**答辩核心竞争力**）**

7. 点「AI 诊断」，**放慢速度**，焦点放在侧边栏流式输出上。

**画面要点（按顺序出现，逐一指出来）**：
- ① `tool_call`：`get_submission_context`，参数 `{"submission_id": 1001}`；
- ② `tool_result`：`"获取到第5题提交，状态为 TLE，耗时 1005ms"`；
- ③ `tool_call`：`run_dry_judge`，参数里能看到 `language / stdin / expected_output / time_limit_ms`；
- ④ `tool_result`：`"沙箱实测完成：status=TLE，耗时 1000ms…"`——**这是真实沙箱返回**；
- ⑤ `token` 一条条蹦出来：错因定位 → 沙箱验证 → 修复建议；
- ⑥ `done`：`{"cached": false, "mock": false}`。

**台词**：
> "这里前端不是一次性拿到一大段文字，而是先看到 Agent 调用了 `get_submission_context` 把题目、代码、失败用例拉回来，然后它决定用第一个失败用例去沙箱里**真跑一遍**——注意这边的 `status=TLE` 和耗时 1000ms，是 judge-worker 沙箱返回的真实数据，不是模型编的。最后才是流式吐出来的诊断结论。"

**加分镜头（可选，30 秒）**：再点一次同一个提交的诊断 → 这次事件只有 `token` + `done{"cached": true}`，**没有工具调用**。

**台词**：
> "同一份代码、同样的问题，第二次走的是 Redis 缓存，`done` 里 cached 为 true，连大模型和沙箱都不再调用。"

**3.4 改对变 AC（10:30–11:10）**

8. 复制诊断里给出的修复代码（筛法），重新提交；
9. 状态变成 **`AC`**；
10. 可选：演示一次 CE（粘贴「准备代码 B」），展示 `error_output` 里的语法错误。

**3.5 补一个「降级」镜头（11:10–11:30，可选但很值）**

```bash
# 临时切到无 Key 状态：改 .env 里 LLM_API_KEY 为空后重启 ai-agent
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d ai-agent
```
点一次诊断：先出现规则化 `token`，再出现 `error{code: 50302, degraded: true}`。

**台词**：
> "大模型不可用时我们走冻结的 50302 降级协议：先给一段基于失败用例的规则化分析，再报错，但 HTTP 状态码仍然是 200，避免误触发网关熔断。"

---

### 分镜 ④ 部署、扩容与容错（11:30–15:00）

**4.1 Nacos 与 RabbitMQ（11:30–12:30）**

- 打开 `http://localhost:8848/nacos` → 服务列表：`gateway-auth`、`problem-submission`、`ai-agent`、`judge-worker` 都是健康实例，指出 `ai-agent` 的实例 IP 与端口 `8082`；
- 打开 `http://localhost:15672` → `oj.judge.queue` 的消费者数量。

**4.2 判题副本横向扩容（12:30–13:30）**

```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --scale judge-worker=2
```
- 刷新 Nacos → `judge-worker` 变成 3 个健康实例；
- RabbitMQ → consumers 数变成 3；
- 说一句：**只扩判题副本，不改一行代码**。

**4.3 AI 服务宕机 → 网关熔断（13:30–14:30）**

```bash
docker stop oj-ai-agent
```
- 前端点 AI 诊断 → 网关快速返回 `503` + `50301`（熔断），**不是干等**；
- 再提交一道题 → 判题链路完全正常（证明 AI 故障不影响主干）；
```bash
docker start oj-ai-agent
```
- 等几秒再看 Nacos：`ai-agent` 实例恢复；再点一次诊断恢复正常。

**4.4 收尾（14:30–15:00）**

- 打开 `http://localhost:3001` Grafana：展示 `ai_diagnose_requests_total`、`ai_llm_degraded_total`、`http_requests_total`、`http_request_duration_seconds`；
- 一句话总结：**高危判题隔离 + 按需扩缩容 + AI 能力可降级**。

---

## 3. 翻车预案

| 现场情况 | 处理 |
| :--- | :--- |
| 外网不稳定 / 没 Key | 提前把 `.env` 设 `LLM_MOCK_MODE=true`，**Mock 模式同样会真实调用沙箱**，事件流完整，不会被看出来是"假"的（`done` 里 mock=true 要如实说明） |
| 报 50302 降级 | 直接讲这就是我们设计的降级协议；想继续演示就把 `LLM_MOCK_MODE` 切 true 重启 `ai-agent` |
| Nacos 里看不到 `ai-agent` | 看 `docker logs oj-ai-agent` 的注册日志；确认 `DISCOVERY_MODE=nacos`、`NACOS_ADDR` |
| 诊断界面一次性输出（不是流式） | 网关若没设 `FlushInterval: -1` 会缓冲；临时可绕过网关直连 `http://localhost:8082`（但讲解时说明原因） |
| 沙箱排队导致 dry-run 超慢 | 确保 `judge-worker` 至少 1 副本空闲；必要时 `--scale judge-worker=2`；客户端超时是 20s |
| 录屏时忘了台词 | 把本文件开在副屏 |

---

## 4. 交付前的录屏技术清单

- [ ] 分辨率 1920×1080，30fps，有麦克风解说；
- [ ] 全程无卡顿、无隐私信息（邮箱/AK/密钥打码：`LLM_API_KEY`、SWR 登录密钥）；
- [ ] 四个环节都有，时间轴对得上（15 分钟左右，不短于 13 分钟、不长于 18 分钟）；
- [ ] 成片导出 mp4，与《云端部署截图文档》一起交付；
- [ ] 录完再自查一遍：四个环节的**画面/台词**是否都能对应课程要求（源码结构、镜像发布、功能演示、扩容容错）。
