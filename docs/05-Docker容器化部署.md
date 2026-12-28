# 05 Docker 容器化部署

我们将 OJ 系统拆分为五个可以独立构建、运行和更新的容器应用：`frontend`、`gateway-auth`、`problem-submission`、`ai-agent` 部署在华为云 ECS-1，`judge-worker` 部署在 ECS-2。本文按 2026 年 12 月 28 日晚间的真实操作顺序，记录我们如何从源码完成打包、Dockerfile 封装、镜像构建、镜像发布回读校验以及 Compose 编排启动。

云端双节点的环境分工、跨节点通信、手动扩容与公网验证见 [08 华为云双节点部署](08-华为云双节点部署.md)。

---

## 1. 项目源码打包

我们先在 VS Code 中核对了项目目录、`services/` 下的四个后端微服务、`frontend/` 前端工程、五份 `Dockerfile` 和三份 Docker Compose 编排文件。

![VS Code 中打开的工程目录与核心业务编排文件 docker-compose.app.yml](部署实拍/23-IDE工程目录与Compose配置.png)

随后在终端执行 [pack.py](../deploy/release/pack.py) 对固定源码快照（`d3c758d2`）进行打包。该打包程序只收录源码、Dockerfile、SQL、Nginx/Prometheus 配置与 Compose 文件，排除 `.env`、私钥、依赖目录与本地临时文件。

```bash
python deploy/release/pack.py
```

实际生成 `oj-d3c758d2.tar`（共 **138** 个文件，**1,505,280** 字节），SHA-256 为 `62d80f96b99e00a894096afa8bbb243c874d6fbbb1dd45033b4e0026d96401d2`。两台云主机在接收后均会按同一摘要校验文件完整性。

![终端核对五份 Dockerfile、三份编排文件并执行 pack.py 完成打包与 SHA-256 校验](部署实拍/25-源码打包与摘要校验.png)

---

## 2. 微服务 Dockerfile 设计与封装

五个自研应用分别维护独立的 `Dockerfile`，通过多阶段构建及精简基础镜像控制镜像体积。其中，四个后端微服务均配置了独立的非 root 运行用户（`ojgw`、`oj`、`appuser`、`ojjudge`），前端采用 Nginx 托管静态资源并代理 API 请求。

| 节点 | 服务与 Dockerfile | 基础镜像与封装方式 | 运行用户与端口 | 实测镜像体积 |
| :--- | :--- | :--- | :--- | ---: |
| ECS-1 | [frontend](../frontend/Dockerfile) | `node:20-alpine` 构建 `dist`，再复制到 `nginx:1.25-alpine` 托管页面与代理 `/api/` | Nginx（`:80`） | `76.0 MB` |
| ECS-1 | [gateway-auth](../services/gateway-auth/Dockerfile) | `golang:1.22-alpine` 静态编译，复制到 `alpine:3.19` | `ojgw`（`:8080`） | `45.2 MB` |
| ECS-1 | [problem-submission](../services/problem-submission/Dockerfile) | `golang:1.22-alpine` 静态编译（`-trimpath -ldflags="-s -w"`），复制到 `alpine:3.19` | `oj`（`:8081`） | `39.5 MB` |
| ECS-1 | [ai-agent](../services/ai-agent/Dockerfile) | `python:3.11-slim`，先装 `requirements.txt` 再拷 `app/`（排除 `tests/`） | `appuser`（`:8082`） | `237 MB` |
| ECS-2 | [judge-worker](../services/judge-worker/Dockerfile) | `python:3.11-slim` 安装 `g++` 与 `util-linux`（`prlimit`），再装 Python 依赖 | `ojjudge`（仅 `expose 8083`） | `577 MB` |

下图为 VS Code 中打开的 `services/judge-worker/Dockerfile`，可以看到我们显式安装了 `g++` 和 `prlimit` 用于 C++ 编译与资源限制，并在末尾切换为非 root 用户 `ojjudge`。

![VS Code 中查看 judge-worker 的 Dockerfile 封装内容](部署实拍/24-IDE判题镜像Dockerfile.png)

---

## 3. Docker 镜像构建

将部署包 `oj-d3c758d2.tar` 与 [node.sh](../deploy/release/node.sh) 上传到两台云主机并完成校验解压后（详见 [08 华为云双节点部署](08-华为云双节点部署.md)），我们分别在两台节点使用本次发布标签 `ojra4854d444c59` 执行真实镜像构建。

构建过程中遇到了两个国内网络超时问题，我们按实际原因做了针对性处理：
- **PyPI 超时**：`node.sh` 默认使用空的 `build.env`，`ai-agent` 走清华源读取超时。我们在两台主机的 `build.env` 中写入华为云 PyPI 镜像（`https://mirrors.huaweicloud.com/repository/pypi/simple`）与 `GOPROXY=https://goproxy.cn,direct`。
- **npm 超时**：`frontend/Dockerfile` 的 `RUN npm install` 访问默认 `registry.npmjs.org` 超时。为不改动仓库基准源码摘要，我们在 ECS-1 的本次解压目录中临时追加 `--registry=https://registry.npmmirror.com`，顺利完成构建。

在 ECS-1 上执行 `bash node.sh 1 build` 后，四个业务镜像全部构建成功：

![ECS-1 实际构建 gateway-auth、problem-submission、ai-agent、frontend 镜像并查看 docker images](部署实拍/28-ECS1四服务镜像构建.png)

在 ECS-2 上执行 `bash node.sh 2 build` 后，`judge-worker` 镜像构建成功（`577 MB`）：

![ECS-2 实际构建 judge-worker 判题镜像并查看 docker images](部署实拍/29-ECS2判题镜像构建.png)

---

## 4. 镜像发布与验证

本次镜像发布实验采用部署于 ECS-1 的 Docker Registry 私有仓库（`registry:2`，仅绑定 `127.0.0.1:5000`）。完成五个应用镜像的构建后，我们将 ECS-1 上的四个业务镜像（`gateway-auth`、`problem-submission`、`ai-agent`、`frontend`）推送至该仓库，并选取 `problem-submission` 作为代表镜像执行删除与重新拉取回读核验；ECS-2 上的 `judge-worker` 镜像在判题节点本地构建并直接使用。

| 环节 | 涉及范围 | 核验方式 |
| :--- | :--- | :--- |
| 镜像构建 | 5 个自研应用（ECS-1 构建 4 个，ECS-2 构建 1 个） | `docker images` 查看标签、ID 与体积 |
| 私有仓库推送 | 4 个 ECS-1 业务镜像 | `docker push` + `GET /v2/_catalog` |
| 拉取回读核验 | 1 个代表镜像（`problem-submission`） | `docker rmi` 后 `docker pull`，比对 `Built ID == Pulled ID` |
| 容器切换更新 | 两台云主机上的全部 5 个应用（`judge-worker` × 2） | `node.sh 1/2 apply` 与 `check` |

1. 启动 `registry:2` 后，将四个 ECS-1 业务镜像打标签为 `127.0.0.1:5000/oj/<service>:ojra4854d444c59` 并执行 `docker push`，查询 `GET /v2/_catalog` 确认四个仓库均已写入。

![在 ECS-1 启动本地 registry:2，推送四个应用镜像并查询仓库目录清单](部署实拍/30-本地Registry镜像推送.png)

2. 随后对 `127.0.0.1:5000/oj/problem-submission:ojra4854d444c59` 执行 `docker rmi` 移除本地仓库标签，再执行 `docker pull` 重新拉取，逐位比对 `Built ID` 与 `Pulled ID`（均为 `sha256:0a99510feab33b7794d671730220c345d2e347fc063df9cc987743b1a28ce9f4`）。核验一致后清理临时标签和 `oj-registry` 容器。

![删除本地镜像标签后从本地仓库拉取回读，核验 Built ID 与 Pulled ID 完全一致并清理临时仓库](部署实拍/31-镜像回读与摘要核验.png)

---

## 5. Docker Compose 容器编排与更新流程

我们通过三份 Compose 文件划分不同职责：

| 编排文件 | 运行节点 | 包含组件 | 关键配置 |
| :--- | :--- | :--- | :--- |
| [docker-compose.infra.yml](../deploy/docker-compose.infra.yml) | ECS-1 | `opengauss`、`redis`、`rabbitmq`、`nacos` | 配置持久化数据卷与健康检查；openGauss 限制 `mem_limit: 3g`、`shared_buffers: 256MB` |
| [docker-compose.app.yml](../deploy/docker-compose.app.yml) | ECS-1 | `frontend`、`gateway-auth`、`problem-submission`、`ai-agent`、`prometheus`、`grafana` | 按最小权限逐项注入环境变量，不向 `judge-worker` 传入数据库密码与 API Key |
| [docker-compose.judge-node.yml](../deploy/docker-compose.judge-node.yml) | ECS-2 | `judge-worker` × N、`judge-lb` | `judge-worker` 仅 `expose: ["8083"]`、`mem_limit: 512m`、`pids_limit: 128`、`no-new-privileges:true` |

### 5.1 本次实际更新流程（`deploy/release/node.sh`）

对于已经运行的双节点环境，本次更新没有使用 `up -d --build`，而是将“镜像构建”与“容器切换”分离，仅重建应用容器并保留全部基础设施与数据卷：

1. **提前构建带发布标签的镜像**：两台主机分别在独立解压目录中构建 `<service>:ojra4854d444c59` 并记录镜像 ID。
2. **备份原有镜像**：`apply` 阶段先快照当前运行状态，把原有镜像打上备份标签 `<service>:before-ojra4854d444c59`，以便失败时自动回滚。
3. **切换至现有 Compose 标签**：将新构建镜像重新标记为现有 Compose 编排引用的 `<service>:v1.0`。
4. **仅重建应用容器**：沿用原有项目名、`.env`、端口映射与副本数，执行：
   ```bash
   docker compose -p <project> <compose-files> --env-file .env \
     up -d --no-deps --no-build --pull never --force-recreate <app-services>
   ```
   参数 `--no-deps --no-build --pull never --force-recreate` 确保不重建数据库、Redis、RabbitMQ、Nacos、Prometheus、Grafana 与 `oj-judge-lb`，也不触发二次构建或远程拉取。
5. **部署后健康检查**：脚本核对应用容器均已切换为新镜像 ID 且基础设施容器未重启，并逐一验证 `/health`、首页题库接口及 ECS-1 到 ECS-2 的跨节点连通性。

### 5.2 首次初始化部署参考

系统首次从空环境上线时，先启动基础设施，待全部变为 `healthy` 后再构建并启动应用：

```bash
# ECS-1 首次部署（本机判题副本数设为 0）
docker compose -f deploy/docker-compose.infra.yml --env-file .env up -d
docker compose -f deploy/docker-compose.infra.yml -f deploy/docker-compose.app.yml \
  --env-file .env up -d --build --scale judge-worker=0

# ECS-2 首次部署（启动 2 个判题副本与前置代理）
docker compose -f deploy/docker-compose.judge-node.yml \
  --env-file .env up -d --build --scale judge-worker=2
```

---

## 6. 容器启动与运行结果

在两台主机分别执行 `bash node.sh 1 apply` 与 `bash node.sh 2 apply` 完成本次镜像切换后，所有新容器均按最新构建的镜像 ID 启动，基础设施容器与数据卷保持 `Up 4 days (healthy)` 未被重建。

- **ECS-1**：10 个容器正常运行，`gateway-auth`（`:8080`）、`problem-submission`（`:8081`）、`ai-agent`（`:8082`）健康检查均为 `ok`，通过 `http://127.0.0.1:80/api/v1/problems` 正常返回 106 道题目。
- **ECS-2**：2 个 `judge-worker` 副本与 1 个 `oj-judge-lb` 正常运行，跨节点访问 `192.168.4.73:8083/health` 返回 `200 ok`。

![ECS-1 与 ECS-2 更新后的容器状态、镜像 ID 与四服务健康检查结果](部署实拍/34-双节点容器与健康检查.png)

> 注：此前另在本地隔离环境中做过一次单服务镜像构建与回读实验，原始记录保留在 [docs/evidence/local-20261228/docker/](evidence/local-20261228/docker/README.md)，与本文记录的华为云双节点操作相互独立。
