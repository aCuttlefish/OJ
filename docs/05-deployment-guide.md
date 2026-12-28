# 05 Docker 容器化部署文档

本文以一台 Linux 主机为例，说明如何从源码构建镜像、启动系统、验证判题与诊断链路，并单独更新 AI 服务。默认单机部署包含 **11 个容器**，其中判题服务为 1 个副本。华为云双机部署使用单独的判题节点和负载均衡入口，详见 [08 云端部署文档](08-cloud-deployment.md)。

## 1. 环境与镜像设计

项目部署记录使用 Ubuntu 22.04 LTS、4 vCPU、8 GiB 内存、Docker Engine 29.8.2、Docker Compose v5.5.1。单机复现建议预留 20 GiB 可用磁盘，使用支持 BuildKit 的 Docker Engine 和 Compose v2 命令。下文命令在 Bash 中执行，Windows 可使用已接入 Docker Desktop 的 WSL 2。

### 1.1 五个自研镜像

| 服务 | 封装方式 | 容器端口 | 记录的镜像体积 | 设计考虑 |
| --- | --- | --- | --- | --- |
| [gateway-auth](../services/gateway-auth/Dockerfile) | Go 1.22 编译，Alpine 3.19 运行 | 8080 | 45.2 MB | 只复制编译产物到运行阶段，以普通用户运行 |
| [problem-submission](../services/problem-submission/Dockerfile) | Go 1.22 编译，Alpine 3.19 运行 | 8081 | 39.5 MB | 分离编译环境与运行环境，独立更新题库和提交逻辑 |
| [ai-agent](../services/ai-agent/Dockerfile) | Python 3.11 slim、FastAPI、Uvicorn | 8082 | 237 MB | 先安装依赖再复制应用，修改诊断策略可复用依赖层 |
| [judge-worker](../services/judge-worker/Dockerfile) | Python 3.11 slim、g++、prlimit | 8083 | 577 MB | 普通用户执行，单副本限制为 1 CPU、512 MiB 和 128 个进程，不占用固定宿主机端口 |
| [frontend](../frontend/Dockerfile) | Node 20 编译，Nginx 1.25 提供静态文件和反向代理 | 80 | 76.0 MB | 前端运行时无需 Node 开发工具 |

下图整理自云端 ECS-1 的镜像清单，用于比较五个构建产物。左侧仓库名和标签标识镜像，镜像体积衡量存储开销。各容器实际占用内存要在运行时另行观察。

![ECS-1 镜像列表与五个应用镜像的体积对比](images/docker-deploy/01_docker_images_build.png)

### 1.2 六个依赖组件

[基础设施编排](../deploy/docker-compose.infra.yml)定义 openGauss、Redis、RabbitMQ 和 Nacos。[应用编排](../deploy/docker-compose.app.yml)定义五个自研服务和两个监控组件。单机各容器加入 `oj-net`，使用服务名和容器端口互通。两份文件合并后，Compose 才能解析应用对基础设施的依赖。

| 组件 | 镜像 | 默认宿主机端口 | 用途 |
| --- | --- | --- | --- |
| openGauss | `opengauss/opengauss:5.0.0` | 5432 | 持久化用户、题目及提交记录 |
| Redis | `redis:7-alpine` | 6379 | 缓存、限流、幂等控制 |
| RabbitMQ | `rabbitmq:3.13-management-alpine` | 5672、15672 | 判题任务队列、管理控制台 |
| Nacos | `nacos/nacos-server:v2.3.2` | 8848、9848 | 服务注册发现、模型配置 |
| Prometheus | `prom/prometheus:v2.53.0` | 9090 | 采集服务的 `/metrics` |
| Grafana | `grafana/grafana:11.1.0` | 3001 | 宿主机 3001 映射至容器 3000，供浏览器查看监控 |

## 2. 准备源码和运行配置

### 2.1 确认版本与源码归档

首次获取仓库时执行以下命令。已有工作副本时从仓库根目录开始，先检查工作区和提交号。

```bash
git clone --branch main https://github.com/aCuttlefish/OJ.git
cd OJ
git status --short
git rev-parse HEAD
git archive --format=zip --prefix=OJ/ -o "../OJ-$(git rev-parse --short HEAD).zip" HEAD
```

归档仅包含当前提交中受 Git 跟踪的文件。Docker 构建读取工作目录，因此要确认构建所用源码和归档一致。将运行环境使用的密钥保留在归档外。解压归档复现时进入其中的 `OJ/` 目录，跳过 Git 操作。

### 2.2 选择诊断模式

```bash
test -f .env || cp .env.example .env
chmod 600 .env
docker --version
docker compose version
```

在 `.env` 中设置数据库、Redis、RabbitMQ 和 Grafana 的密码，以及 `JWT_SECRET`、`INTERNAL_API_TOKEN`。本地单机沿用 `DISCOVERY_MODE=nacos`、`PROMETHEUS_CONFIG=./prometheus/prometheus.yml`，注册 IP 留空。下列模式任选其一。

| 模式 | 配置 | 可验证的功能 |
| --- | --- | --- |
| 无外部模型 | `LLM_MOCK_MODE=true` | Mock 生成确定性响应，未命中缓存时仍调用实际判题沙箱。首次下载镜像与软件包仍需网络或离线资源。 |
| DeepSeek | `LLM_MOCK_MODE=false`、`LLM_DEFAULT_PROVIDER=deepseek`、`LLM_API_KEY` | 使用模板中的 `LLM_BASE_URL` 和 `LLM_MODEL` 请求模型 |
| 通义千问 | `LLM_MOCK_MODE=false`、`LLM_DEFAULT_PROVIDER=qwen`、`QWEN_API_KEY` | 使用 `QWEN_BASE_URL` 和 `QWEN_MODEL` 请求模型 |

启用 Nacos 动态配置后，以登录用户通过网关获取的 `GET /api/v1/ai/models` 为准，核对配置来源、可用模型与默认提供方。录屏和截图中不展示密钥、登录令牌或完整展开的 Compose 配置。

## 3. 构建镜像并启动

### 3.1 检查编排与生成镜像

以下命令假设 `IMAGE_REGISTRY` 为空、`IMAGE_TAG=v1.0`。所有命令均从仓库根目录执行。

```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env config --services
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env build
docker image ls --format '{{.Repository}}:{{.Tag}}  {{.ID}}  {{.Size}}'
```

第一条列出 11 项服务，第二条为五个自研服务分别执行对应的 Dockerfile。第三条查看本机生成的镜像标签、ID 和体积。若需将镜像发布给其他节点，可按 [08 的镜像交付步骤](08-cloud-deployment.md) 推送至仓库或离线传输。

### 3.2 先启动基础设施，再启动应用

```bash
docker compose -f deploy/docker-compose.infra.yml --env-file .env up -d
docker compose -f deploy/docker-compose.infra.yml --env-file .env ps
```

检查四个基础组件是否均为 `healthy`。openGauss 首次启动会创建 PG 兼容业务库并导入初始化数据。若组件仍在启动，等待后再次检查。确认就绪后执行以下命令，使用已生成的自研镜像启动系统。

```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --no-build
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env ps -a
```

默认单机的 11 个容器由 4 个基础组件、5 个自研应用和 2 个监控组件组成。容器显示运行中只能说明主进程尚在运行，业务是否就绪还要结合接口和功能检查。

## 4. 验证服务与监控

### 4.1 分别检查四个后端

```bash
curl -fsS http://127.0.0.1:8080/health
curl -fsS http://127.0.0.1:8081/health
curl -fsS http://127.0.0.1:8082/health
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env exec -T judge-worker python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8083/health',timeout=3).read().decode())"
```

| 检查对象 | 检查项 | 解释 |
| --- | --- | --- |
| 8080 网关 | openGauss、Redis | 只反映网关自身依赖 |
| 8081 题库提交 | openGauss、RabbitMQ、Redis | 数据库或消息通道异常需排查提交链路 |
| 8082 AI 诊断 | Redis、Nacos 注册状态（启用时） | 需另发诊断请求验证模型可用性 |
| 8083 判题 | RabbitMQ 消费者连接 | 仅在容器网络暴露，最后一条在一个副本内执行 |

正常时逐项检查 `service`、`status: ok` 与 `dependencies`。部分服务在依赖降级时仍返回 HTTP 200，此时正文中的 `status` 为 `degraded`。多副本可在 `exec` 后加 `--index 2` 等参数检查对应实例。双机环境的容器与健康检查记录见 [08 第 5 节](08-cloud-deployment.md)。

### 4.2 验证业务与手动扩容

1. 打开 [本地题库](http://localhost:3000)，登录测试账号，提交一份可以判定结果的程序。浏览器中检查提交接口先返回 202 和提交编号，随后轮询得到终态。
2. 打开一条错误提交，发起 AI 诊断，核对所选模式、工具记录与输出。真实模型根据需要调用沙箱。缓存命中会复用诊断结果。
3. 在 [Nacos](http://localhost:8848/nacos) 检查四项服务的注册，在 [RabbitMQ](http://localhost:15672) 检查 `oj.judge.queue` 的消费者数量。运行以下命令将本地判题服务从 1 个副本手动调至 3 个。

```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --no-recreate --scale judge-worker=3 judge-worker
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env ps judge-worker
```

同一队列只有这些副本消费时，全部连接成功后应显示 3 个消费者。新副本通过 RabbitMQ 竞争消费正式任务，无需更改题库服务。将上述副本数改为 1 可恢复默认规模。

下图为[云端双机部署](08-cloud-deployment.md)中 ECS-2 扩容后的 RabbitMQ 控制台截图。图中 Consumers 为 3，可作为在单机环境核对该字段的参照。云端起始规模为 2 个副本。

![云端 ECS-2 扩容后判题队列有三个消费者](images/cloud-20261228/rabbitmq_scale3.png)

### 4.3 配置 Grafana

1. 打开 [Prometheus Targets](http://localhost:9090/targets)。检查四类后端的抓取状态。本地配置通过 Docker DNS 发现判题容器地址，扩容后等待发现与采集周期完成。
2. 登录 [Grafana](http://localhost:3001)。全新数据卷仅提供初始管理入口，项目没有预置看板。管理员初始密码来自 `GRAFANA_PASSWORD`。
3. 在 **Connections → Data sources** 添加 Prometheus，服务地址填 `http://prometheus:9090`。Grafana 在容器内发起连接，使用 Compose 服务名。选择 **Save & test** 验证。
4. 在 **Dashboards** 新建看板，添加以 Prometheus 为数据源的面板，用 `up` 查看抓取状态，用 `sum by (job) (rate(http_requests_total[5m]))` 查看请求速率，保存看板。若已有配套 JSON，也可选 **Import** 并映射至该数据源。

## 5. 单独更新 AI 服务

以下为本地演练方法，适用于诊断接口兼容、仅修改 AI 服务内部逻辑的情况。先记录各服务的容器 ID 和镜像 ID。在本地工作副本完成诊断策略修改后，使用临时标签构建，保留原有 `v1.0` 镜像以便恢复。

```bash
docker ps --format '{{.Names}} {{.ID}} {{.Image}}'
docker inspect --format '{{.Image}}' oj-ai-agent
IMAGE_TAG=diagnose-trial docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env build ai-agent
IMAGE_TAG=diagnose-trial docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --no-deps --no-build --pull never ai-agent
docker ps --format '{{.Names}} {{.ID}} {{.Image}}'
docker inspect --format '{{.Image}}' oj-ai-agent
curl -fsS http://127.0.0.1:8082/health
```

验收时，比较两次输出，确认 AI 服务使用了新镜像，其他服务的容器 ID 保持不变。再执行一次普通读题、提交和未命中缓存的诊断，确认主流程正常且诊断体现新策略。该演练验证独立更新能力。单副本替换期间诊断可能短暂不可用。临时标签只作用于上述两条命令，恢复默认镜像时执行以下命令并复查接口。

```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --no-deps --no-build --pull never ai-agent
```

## 6. 排错与停止

| 现象 | 处理 |
| --- | --- |
| 构建阶段拉取超时 | 根据失败步骤区分基础镜像、Go 模块、APT 或 Python 包，检查网络和对应源的可达性 |
| 网关重建后短暂 502 | 检查网关健康并等待 Nginx 刷新容器地址。必要时用两份编排文件执行 `restart frontend` |
| openGauss 初始化失败 | 核对启动日志、内存配额和 PG 兼容库配置。旧卷不会重跑初始化脚本，迁移或重建前先备份数据 |
| RabbitMQ 返回 406 | 对照发布端和消费端的交换机、队列及持久化参数，保证一致 |
| 修改 `.env` 后 AI 模式未变 | 用下方命令重新创建 AI 容器，检查 Nacos 动态配置是否覆盖默认值 |

```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env up -d --no-deps --force-recreate ai-agent
```

演示结束后，以下命令移除单机容器和编排网络，保留命名数据卷。

```bash
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml --env-file .env down
```
