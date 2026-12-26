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
   如需启用真实 AI 对话，在 `.env` 中填入 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`；纯离线压测或断网演示时设 `LLM_MOCK_MODE=true`。

### 1.2 分两步启动（推荐，确保 OpenGauss 先就绪）
```bash
# 第一步：启动中间件底座（OpenGauss + Redis + RabbitMQ + Nacos）
docker compose -f deploy/docker-compose.infra.yml --env-file .env up -d

# 等待约 30~40 秒，确认所有中间件状态为 healthy
docker compose -f deploy/docker-compose.infra.yml ps

# 第二步：构建并启动 4 个微服务 + 前端 + Prometheus/Grafana
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --build
```

### 1.3 验证服务访问
- 前端页面：`http://localhost:3000`（由 `.env` 中的 `FRONTEND_PORT=3000` 控制）
- 网关健康检查：`http://localhost:8080/health`
- Nacos 控制台：`http://localhost:8848/nacos`
- RabbitMQ 控制台：`http://localhost:15672`（账号密码见 `.env`）
- Prometheus / Grafana：`http://localhost:9090` / `http://localhost:3001`

### 1.4 演示判题服务横向扩容
```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --scale judge-worker=3
```

---

## 2. 华为云 400 元代金券“双机 + SWR”部署方案（刘罡甫主责）

### 2.1 资源购买与省钱关键点
1. **先查代金券规则**：登录华为云“费用中心 -> 优惠券”，确认是否支持**按需计费**的 ECS 与 SWR。
2. **开通顺序与费用控制**：建议等本地 Docker Compose 全链路联调通过后再开通按需服务器，减少闲置计费；按实际使用时长计费，400 元代金券足够覆盖测试与答辩演示。
3. **资源清单**（两台机器务必放在**同一个 VPC 和子网**下）：
   - **ECS-1（核心控制与数据节点）**：按需，4核 8G，Ubuntu 22.04，40GB 系统盘。绑定一个弹性公网 IP（EIP），**带宽务必选“按流量计费”，峰值 5M**（千万不要选“按固定带宽包月”）。
   - **ECS-2（独立判题计算节点）**：按需，2核 4G，Ubuntu 22.04，40GB 系统盘。如券余额充足可绑按流量 EIP 方便拉镜像和 SSH；也可以不绑公网 IP，通过 ECS-1 跳板机 SSH 登录。
   - **安全组与安全加固（务必遵守）**：
     - ECS-1 对公网只开放 `22`（SSH）、`80`（前端）、`8080`（网关演示，可选）；**严禁对公网 `0.0.0.0/0` 暴露 Nacos（`8848`）、RabbitMQ（`15672`）与 Redis（`6379`）**；
     - 云端 `.env` 请务必设置非空 `REDIS_PASSWORD`，并保持 `PROBLEM_SERVICE_PORT=8081`、`JUDGE_WORKER_PORT=8083` 默认值；如 ECS-1 宿主机开启了 `ufw` 防火墙，需关闭或放行 Docker 网段回环流量，避免 `ECS1_REGISTER_IP` 产生 hairpin NAT 拦截；
     - ECS-1 与 ECS-2 **同一安全组内网全放通**（确保 VPC 内可互通 `5672` RabbitMQ、`8848`/`9848` Nacos、`8081` 题库服务及 `8083` ECS-2 `judge-lb` 端口）。
   - **安全演示云端控制台（SSH 隧道转发）**：在本地电脑执行以下命令，即可通过浏览器安全访问云端 Nacos、RabbitMQ 与 Grafana 控制台而无需放开公网端口：
     ```bash
     ssh -N -L 8848:127.0.0.1:8848 -L 15672:127.0.0.1:15672 -L 3001:127.0.0.1:3001 root@<ECS1_EIP>
     ```

### 2.2 推送镜像至华为云 SWR（满足录屏与文档要求）
1. 在华为云控制台打开 **容器镜像服务 SWR -> 创建组织（例如 `bit-oj`）-> 生成登录指令**。
2. 在本地构建并推送 5 个镜像（以 `gateway-auth` 为例，其它 `problem-submission`、`ai-agent`、`judge-worker`、`frontend` 同理）：
   ```bash
   docker login -u <区域>@<AK> -p <登录密钥> swr.cn-north-4.myhuaweicloud.com
   docker build -t swr.cn-north-4.myhuaweicloud.com/bit-oj/gateway-auth:v1.0 ./services/gateway-auth
   docker push swr.cn-north-4.myhuaweicloud.com/bit-oj/gateway-auth:v1.0
   ```
   推送完成后在 SWR 控制台刷新并截图，保留进《云端部署文档》。

### 2.3 双机配置与拉取启动
- **在 ECS-1 上**：
  1. 在 `.env` 中设置：
     - `IMAGE_REGISTRY=swr.cn-north-4.myhuaweicloud.com/bit-oj`、`IMAGE_TAG=v1.0`
     - `FRONTEND_PORT=80`（让前端直接对外暴露 80 端口）
     - `ECS1_REGISTER_IP=<ECS-1内网IP>`（确保 ECS-2 通过 Nacos 能发现可达的 `problem-submission`）
  2. 如需在 Prometheus 中一并监控 ECS-2 的判题指标，将 `deploy/prometheus/prometheus.cloud.yml` 中的 `<ECS2_PRIVATE_IP>` 替换为 ECS-2 内网 IP，并在 ECS-1 的 `.env` 中设置 `PROMETHEUS_CONFIG=./prometheus/prometheus.cloud.yml`（注：经 `judge-lb` 轮询抓取多副本会触发计数重置抖动，展示 Grafana 吞吐曲线时建议 ECS-2 保持 1 副本或结合 RabbitMQ 队列监控）。
  3. 拉取镜像并启动底座与核心服务（`--scale judge-worker=0` 关闭本地判题副本，完全交给 ECS-2）：
     ```bash
     docker compose -f deploy/docker-compose.infra.yml --env-file .env up -d
     docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env pull
     docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --scale judge-worker=0
     ```
- **在 ECS-2 上**：
  1. 从 ECS-1 复制基础 `.env`，并确保 `INTERNAL_API_TOKEN`、`RABBITMQ_USER`、`RABBITMQ_PASSWORD`、`RABBITMQ_VHOST`、`DISCOVERY_MODE`、`NACOS_GROUP`、`NACOS_NAMESPACE` **与 ECS-1 完全一致**；同时配置 `IMAGE_REGISTRY=swr.cn-north-4.myhuaweicloud.com/bit-oj`、`IMAGE_TAG=v1.0`、`ECS1_PRIVATE_IP=<ECS1内网IP>` 和 `ECS2_PRIVATE_IP=<ECS2内网IP>`。
  2. 执行拉取与多副本启动（会自动同时拉起 `judge-lb` Nginx 监听宿主机 `8083:8083` 转发至 2 个 `judge-worker` 副本）：
     ```bash
     docker compose -f deploy/docker-compose.judge-node.yml --env-file .env pull
     docker compose -f deploy/docker-compose.judge-node.yml --env-file .env up -d --scale judge-worker=2
     ```
- **验收完成及时释放**：现场验收完成后及时删除两台按需 ECS 和 EIP，避免继续计费。

### 2.4 华为云实际部署记录（2026-12-22 实测）

**资源（华北-北京四，按需计费，同一 VPC / 子网 / 可用区2 / 安全组 `Sys-WebServer`）**

| 节点 | 实例名 | 规格 | 镜像 | 系统盘 | 公网 EIP | 内网 IP | 部署内容 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| ECS-1 | `oj-ecs-1` | s6.xlarge.2，4 vCPU / 8 GiB（x86） | Ubuntu 22.04 server 64bit | 40 GiB 通用型SSD | `1.92.152.177`（全动态BGP，**按流量计费**） | `192.168.0.66` | gateway-auth / problem-submission / ai-agent / frontend / OpenGauss / Redis / RabbitMQ / Nacos / Prometheus / Grafana |
| ECS-2 | `oj-ecs-2` | s6.large.2，2 vCPU / 4 GiB（x86） | Ubuntu 22.04 server 64bit | 40 GiB 通用型SSD | `117.78.7.87`（全动态BGP，**按流量计费**） | `192.168.0.38` | judge-worker × 2（`--scale judge-worker=2`）+ judge-lb（Nginx :8083） |

- **安全组**：`Sys-WebServer` 已放通公网 TCP 22/80/443/8080 与 ICMP；同安全组源（IPv4/IPv6 全部）全放通，因此 ECS-1 与 ECS-2 内网互访（5672 / 8848 / 8081 / 8083）无需额外规则。**Nacos 8848、RabbitMQ 15672、Prometheus 9090、Grafana 3001、judge-worker 8083 均未对公网暴露**，控制台验证通过 SSH 隧道访问。
- **环境与镜像**：两台 ECS 使用 `mirrors.huaweicloud.com/docker-ce` 源安装 Docker Engine 29.8.2 + Docker Compose v5.5.1。在 ECS-1 构建 5 个业务镜像（gateway-auth 45.2MB / problem-submission 39.4MB / ai-agent 237MB / judge-worker 577MB / frontend 74.3MB）并推送至 SWR 组织 `bit-oj`（`swr.cn-north-4.myhuaweicloud.com/bit-oj/<service>:v1.0`）。
- **ECS-1 启动**：`docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --scale judge-worker=0`；`.env` 中 `PROMETHEUS_CONFIG=./prometheus/prometheus.cloud.yml`，且已把 `prometheus.cloud.yml` 的 `<ECS2_PRIVATE_IP>` 替换为 `192.168.0.38`；`ECS1_REGISTER_IP=192.168.0.66`、`FRONTEND_PORT=80`、`LLM_MOCK_MODE=true`、`RATE_LIMIT_SUBMIT_PER_MIN=1000`（压测窗口临时调高）。
- **ECS-2 启动**：`docker compose -f deploy/docker-compose.judge-node.yml --env-file .env up -d --scale judge-worker=2`；`.env` 配置 `ECS1_PRIVATE_IP=192.168.0.66`、`ECS2_PRIVATE_IP=192.168.0.38`，`INTERNAL_API_TOKEN` 等共享密钥与 ECS-1 一致（日志/文档不写明文口令）。
- **部署基线说明**：本次部署分支为 `feat/judge-lgf`；由于 `services/problem-submission/` 尚未合入 main，部署时临时将 `feat/problem-pqc` 的该目录叠加到 ECS-1 工作区（仅部署操作，未修改契约、SQL 或他人源码，PR #4 仍只包含本人负责目录）。

**实测注意点（建议组内同步）**

1. **Docker Hub 直连不可达**：ECS 使用账号专属 SWR 加速器（`https://<account-id>.mirror.swr.myhuaweicloud.com`）与 `https://docker.m.daocloud.io` 作为 registry mirror；`opengauss/opengauss`、`nacos/nacos-server` 等冷门镜像经 `docker.1ms.run` 等镜像源拉取后 `docker tag` 回官方名称（digest 与 Docker Hub 一致）。
2. **`opengauss/opengauss:5.0.0` 与 `OTHER_PG_CONF` 不兼容**：Docker Hub 的 `opengauss/opengauss:5.0.0` 镜像中 `gaussdb` 二进制不支持 `behavior_compat_options = 'accept_empty_str'`（启动报 `invalid behavior compat option "accept_empty_str"`，容器反复重启）。本次在 ECS-1 将本地 `opengauss/opengauss:5.0.0` 标签指向 `enmotech/opengauss:5.0.3`（5.0 补丁线，支持 `accept_empty_str`，entrypoint 同样兼容 `GS_*`、`OTHER_PG_CONF`、`/docker-entrypoint-initdb.d` 与 gosu/omm 用户），初始化 SQL 与种子题全部成功。**建议组内统一修正 `docker-compose.infra.yml` 的镜像 tag（如 `enmotech/opengauss:5.0.3`）后再全组使用。**
3. **OpenGauss 健康检查适配**：`enmotech/opengauss` 镜像的 `/home/omm/.bashrc` 对非交互 shell 提前 `return` 且默认未带 `gsql` 路径，compose 健康检查中的 `source /home/omm/.bashrc && PGPASSWORD=... gsql ...` 会找不到 `gsql`（且该版本 `gsql` 不读取 `PGPASSWORD`，需 `-W`）。本次在容器内前置 PATH/LD_LIBRARY_PATH，并加了一个仅当 `PGPASSWORD` 存在时自动追加 `-W` 的 `gsql` 包装脚本，健康检查随即变为 `healthy`；容器重建需重做该一次性适配。
4. **验证结果**：ECS-1 上 gateway-auth、problem-submission、ai-agent `/health` 全部 `ok`；ECS-2 经 `judge-lb` 访问 `http://192.168.0.38:8083/health` 返回 `{"status":"ok","service":"judge-worker","dependencies":{"rabbitmq":"ok"}}`；Nacos 服务列表 4 个服务均注册健康（judge-worker 实例 `192.168.0.38:8083`）；RabbitMQ `oj.judge.queue` Consumers=2；Prometheus 4 个抓取目标全部 UP（`judge-worker-cloud` 指向 `192.168.0.38:8083`）。
5. **端到端联调**：经网关完成登录 → 看题 → 提交判题（Python AC/WA/CE/TLE、筛法 AC、C++ AC）→ AI Debug 诊断（`LLM_MOCK_MODE=true`，`tool_trace` 含 `get_submission_context` 与真实 `run_dry_judge` 1386ms）；`POST /internal/v1/judge/dry-run` 经 ECS-2 `judge-lb` 返回 `{"status":"AC",...}`。压测与故障注入实测数据见 [04-evaluation-plan.md](04-evaluation-plan.md) 第 4 节。

**截图证据（位于 `docs/images/cloud-20261222/`）**

| 截图 | 说明 |
| :--- | :--- |
| `ecs_list.png` | 华为云弹性云服务器列表：oj-ecs-1（4C8G）/ oj-ecs-2（2C4G）均运行中 |
| `swr_images.png` | SWR 组织 `bit-oj` 下 5 个镜像仓库（gateway-auth、problem-submission、ai-agent、judge-worker、frontend） |
| `nacos_services.png` | Nacos 服务列表：gateway-auth、problem-submission、ai-agent、judge-worker 全部健康注册 |
| `rabbitmq_queue_consumers.png` | RabbitMQ `oj.judge.queue` 详情：`durable=true`、Consumers=2（ECS-2 两个判题副本） |
| `prometheus_targets.png` | Prometheus Targets：本地 3 个服务 + `judge-worker-cloud`（192.168.0.38:8083）全部 UP |

### 2.5 最终生产双机部署记录（2026-12-26，双 4C8G FlexusX + DeepSeek）

答辩前最终生产集群已迁移至两台华为云 FlexusX（华北-北京四 可用区 7，按需计费，Ubuntu 22.04）：

| 节点 | 实例名 | 规格 | 公网 EIP | 内网 IP | 部署内容 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| ECS-1 | `ecs-23cd-0001` | FlexusX 4 vCPU / 8 GiB | `124.70.82.110` | `192.168.11.39` | `frontend`、`gateway-auth`、`problem-submission`、`ai-agent`（接入真实 DeepSeek）、OpenGauss、Redis、RabbitMQ、Nacos、Prometheus、Grafana（10 容器） |
| ECS-2 | `ecs-23cd-0002` | FlexusX 4 vCPU / 8 GiB | `120.46.200.69` | `192.168.4.73` | `judge-lb`（Nginx :8083）+ `judge-worker` × 2（3 容器） |

- **线上镜像实测体积**：`problem-submission:v1.0` `39.5 MB`、`gateway-auth:v1.0` `45.2 MB`、`frontend:v1.0` `76.0 MB`、`ai-agent:v1.0` `237 MB`、`judge-worker:v1.0` `577 MB`。
- **关键线上能力**：`ai-agent` 已通过 `.env`（`chmod 640`）注入 DeepSeek 密钥并关闭 Mock 模式（`LLM_MOCK_MODE=false`、`LLM_MODEL=deepseek-chat`）；题库已预置 106 道题（含 Hot 100）并建复合索引 `idx_problems_difficulty_id`；`judge-worker` 已启用编译/运行期分离 `prlimit` 与 `MLE` 判定。
- **访问入口**：公网仅开放 HTTP `80`（`http://124.70.82.110/`），管理控制台（Nacos `8848`、RabbitMQ `15672`、Prometheus `9090`、Grafana `3001`）统一经 SSH 隧道访问。

---

## 3. VMware 虚拟机交付规范（彭启诚主责，对应第 8 页硬性要求）

课程要求提交 VMware 虚拟机，内部必须包含：
1. **登录密码统一设为 `123456`**（系统用户和 root 建议一致，并在《Docker 部署文档》首页注明账号密码）。
2. **建议分配配置**：Ubuntu 22.04 Desktop（或 Server + 轻量桌面），分配 **4 核 CPU + 8GB 内存（若宿主机支持建议给 10~12GB） + 50GB 动态磁盘**；虚拟机导出前清理 `docker system prune` 悬空层与 `apt clean` 以缩小体积。
3. **内部必须预装并验证**：
   - IDE（VS Code 或 GoLand，直接打开项目目录 `oj-microservices`）；
   - Go 1.22+、Python 3.11+、Git；
   - Docker Engine & Docker Compose，且**提前把所有镜像 `build` / `pull` 进本地缓存**；
   - 将虚拟机 `.env` 中的 `LLM_MOCK_MODE=true`（保证断网评估环境下演示 AI Agent 不报错），并验证离线执行完整启动命令可一键拉起：
     ```bash
     docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d
     ```
   - 桌面或项目根目录放好一份《云端部署配置与截图文档》。

---

## 4. 15 分钟演示录屏脚本（武瑷恬主责，对应第 8 页与第 14 页要求）

课程规定录屏时长控制在 **15 分钟左右**，且**必须覆盖以下 4 个环节**：

1. **【00:00 - 03:00】源代码结构与打包编译**：
   - 展示 `oj-microservices` 整体目录树及 Go/Python 四大微服务源码包结构；
   - 终端演示 Go 服务编译（`go test ./...`）和 Python 单元测试（`pytest -v`）。
2. **【03:00 - 06:30】Docker 镜像生成与 SWR 发布**：
   - 展示各微服务的 `Dockerfile`（突出多阶段构建与非 root 安全配置）；
   - 现场执行 `docker build` 构建镜像，展示镜像大小，并执行 `docker push` 推送到华为云 SWR，打开华为云 SWR 网页刷新确认镜像已入库。
3. **【06:30 - 11:30】核心功能与 AI Agent 闭环操作**：
   - 登录前端（`admin` 或 `student1`） -> 浏览第 5 题（质数统计） -> 提交一个 $O(N^2)$ 暴力 Python 代码 -> 观察状态从 `PENDING` 变为 `TLE`；
   - 点击 **AI Debug 诊断**：录下前端实时流式显示 Agent 调用 `get_submission_context` 拿错因、生成筛法代码并调用 `run_dry_judge` 在沙箱实测耗时，最后复制优化代码重新提交变成 `AC`；
   - 演示死循环/编译错误（`CE`）的正确识别。
4. **【11:30 - 15:00】本地/云端部署、扩容与容错管理**：
   - 打开 Nacos 控制台（云端环境通过 SSH 隧道 `http://localhost:8848/nacos` 打开）展示 4 个异构服务均健康在线；打开 RabbitMQ 控制台（`http://localhost:15672`）展示队列与消费者数量；
   - 终端执行 `--scale judge-worker=3`（本地网络 Nacos 可直接看到 3 个独立实例；云端双机模式下可在 `docker compose ps` 和 RabbitMQ Consumers 页看到 3 个并发消费者，Nacos 中由 `judge-lb` 对外暴露 `ECS2_PRIVATE_IP:8083`）；
   - 执行 `docker stop oj-ai-agent`，在前端点 AI 诊断展示网关快速熔断提示（`50301`），同时重新提交一道题证明主判题链路完全正常（最后 `docker start oj-ai-agent` 恢复）。
