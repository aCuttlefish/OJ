# 05 部署与交付全指南（本地 / 华为云 / VMware / 录屏）

本指南覆盖课程大作业第 8~9 页和第 14 页的全部实操交付要求。

---

## 1. 本地 Docker Compose 一键运行

### 1.1 前置检查
1. 安装 Docker Desktop（或 Linux Docker Engine + Compose v2）。
2. 在仓库根目录执行：
   ```bash
   cp .env.example .env
   ```
   如需启用真实 AI 对话，在 `.env` 中填入 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`；纯离线压测时设 `LLM_MOCK_MODE=true`。

### 1.2 分两步启动（推荐，确保 OpenGauss 先就绪）
```bash
# 第一步：启动中间件底座（OpenGauss + Redis + RabbitMQ + Nacos）
docker compose -f deploy/docker-compose.infra.yml --env-file .env up -d

# 等待约 20~40 秒，确认所有中间件状态为 healthy
docker compose -f deploy/docker-compose.infra.yml ps

# 第二步：构建并启动 4 个微服务 + 前端 + Prometheus/Grafana
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --build
```

### 1.3 验证服务访问
- 前端页面：`http://localhost:3000`（或 `http://localhost`）
- 网关健康检查：`http://localhost:8080/health`
- Nacos 控制台：`http://localhost:8848/nacos`
- RabbitMQ 控制台：`http://localhost:15672`（账号见 `.env`）
- Prometheus / Grafana：`http://localhost:9090` / `http://localhost:3001`

### 1.4 演示判题服务横向扩容
```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --scale judge-worker=3
```

---

## 2. 华为云 400 元代金券“双机 + SWR”部署方案（刘罡甫主责）

### 2.1 资源购买与省钱关键点
1. **先查代金券规则**：登录华为云“费用中心 -> 优惠券”，确认是否支持**按需计费**的 ECS 与 SWR。
2. **购买节奏**：前 7 天在本地联调；**12 月 21 日左右再开按需服务器**，连续运行 9 天至 12 月 29 日答辩结束，总计约 180~240 元，400 元券完全够用。
3. **资源清单**（两台机器务必放在**同一个 VPC 和子网**下）：
   - **ECS-1（核心控制与数据节点）**：按需，4核 8G，Ubuntu 22.04，40GB 系统盘。绑定一个弹性公网 IP（EIP），**带宽务必选“按流量计费”，峰值 5M**（千万不要选“按固定带宽包月”）。
   - **ECS-2（独立判题计算节点）**：按需，2核 4G，Ubuntu 22.04，40GB 系统盘。如券余额充足可绑按流量 EIP 方便拉镜像和 SSH；也可以不绑公网 IP，通过 ECS-1 跳板机 SSH 登录。
   - **安全组规则**：
     - ECS-1 对公网只开放 `22`（SSH）、`80`（前端）、`8080`（网关演示，可选）、`3001`（Grafana 展示，答辩时可临时放开）；
     - ECS-1 与 ECS-2 **同一安全组内网全放通**（保证 ECS-2 能连 ECS-1 的 `5672`、`8848`、`8081`）。

### 2.2 推送镜像至华为云 SWR（满足录屏与文档要求）
1. 在华为云控制台打开 **容器镜像服务 SWR -> 创建组织（例如 `bit-oj`）-> 生成登录指令**。
2. 在本地构建并推送 5 个镜像（以 `gateway-auth` 为例）：
   ```bash
   docker login -u <区域>@<AK> -p <登录密钥> swr.cn-north-4.myhuaweicloud.com
   docker build -t swr.cn-north-4.myhuaweicloud.com/bit-oj/gateway-auth:v1.0 ./services/gateway-auth
   docker push swr.cn-north-4.myhuaweicloud.com/bit-oj/gateway-auth:v1.0
   ```
   （其余 `problem-submission`、`ai-agent`、`judge-worker`、`frontend` 同理推送，并截图保留进《云端部署文档》）

### 2.3 双机分别启动
- **在 ECS-1 上**：拉取基础设施 + 除 `judge-worker` 外的核心服务（可通过 `--scale judge-worker=0` 或独立执行服务启动），保证 `8080`、`8081`、`8082`、`5672`、`8848` 运行。
- **在 ECS-2 上**：配置 `.env` 中的 `ECS1_PRIVATE_IP=<ECS1内网IP>` 和 `ECS2_PRIVATE_IP=<ECS2内网IP>`，执行：
  ```bash
  docker compose -f deploy/docker-compose.judge-node.yml --env-file .env up -d --scale judge-worker=2
  ```
- **答辩结束立刻释放**：12 月 29 日答辩完成后**当天删除两台按需 ECS 和 EIP**，避免超额扣费。

---

## 3. VMware 虚拟机交付规范（彭启诚主责，对应第 8 页硬性要求）

课程要求提交 VMware 虚拟机，内部必须包含：
1. **登录密码统一设为 `123456`**（系统用户和 root 建议一致，并在《Docker 部署文档》首页注明账号密码）。
2. **建议分配配置**：Ubuntu 22.04 Desktop（或 Server + 轻量桌面），分配 **4 核 CPU + 8GB 内存（若宿主机支持建议给 10~12GB） + 50GB 动态磁盘**；虚拟机导出前清理 `docker system prune` 悬空层与 `apt clean` 以缩小体积。
3. **内部必须预装并验证打开**：
   - IDE（VS Code 或 GoLand，直接打开 `/home/user/oj-microservices` 项目目录）；
   - Go 1.22+、Python 3.11+、Git；
   - Docker Engine & Docker Compose，且**提前把所有镜像 `build` / `pull` 进本地镜像缓存**（保证离线或断网演示时 `docker compose up -d` 1 分钟内就能拉起）；
   - 桌面或项目根目录放好一份 `云端部署配置与截图文档.pdf/.md`。

---

## 4. 15 分钟演示录屏脚本（武瑷恬主责，对应第 8 页与第 14 页要求）

课程规定录屏必须控制在 **15 分钟左右**，且**必须覆盖以下 4 个环节**（建议按时间分配提前排练）：

1. **【00:00 - 03:00】源代码结构与打包编译**：
   - 展示 `oj-microservices` 整体目录树及 Go/Python 四大微服务源码包结构；
   - 终端演示 Go 服务编译（`go build` / `go test ./...`）和 Python 单元测试（`pytest`）。
2. **【03:00 - 06:30】Docker 镜像生成与 SWR 发布**：
   - 展示各微服务的 `Dockerfile`（突出多阶段构建与非 root 安全配置）；
   - 现场执行 `docker build` 构建镜像，展示镜像大小，并执行 `docker push` 推送到华为云 SWR，打开华为云 SWR 网页刷新确认镜像已入库。
3. **【06:30 - 11:30】核心功能与 AI Agent 闭环操作**：
   - 登录前端（`admin` 或 `student1`） -> 浏览第 5 题（质数统计） -> 提交一个 $O(N^2)$ 暴力 Python 代码 -> 观察状态从 `PENDING` 变为 `TLE`；
   - 点击 **AI Debug 诊断**：录下前端实时流式显示 Agent 调用 `get_submission_context` 拿错因、生成筛法代码并调用 `run_dry_judge` 在沙箱实测耗时，最后复制优化代码重新提交变成 `AC`；
   - 演示死循环/编译错误（`CE`）的正确识别。
4. **【11:30 - 15:00】本地/云端部署、扩容与容错管理**：
   - 打开 Nacos 控制台展示 4 个异构服务均健康在线；打开 RabbitMQ 控制台展示队列消息；
   - 终端执行 `--scale judge-worker=3`（或在华为云 ECS-2 展示多副本运行），刷新 Nacos 看到 `judge-worker` 变为 3 个实例；
   - 执行 `docker stop oj-ai-agent`，在前端点 AI 诊断展示网关快速熔断提示，同时重新提交一道题证明主判题链路完全正常（最后 `docker start oj-ai-agent` 恢复）。
