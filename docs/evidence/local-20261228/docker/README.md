# 题库与提交服务的 Docker 构建、发布及回读验证

第二组在 Linux 上用 [OJ 项目 7f7b8b7](https://github.com/aCuttlefish/OJ/tree/7f7b8b7dfc826d25de26e27e2f0975a86629936c/services/problem-submission) 的题库提交服务完成了一次离线封装实验。宿主机先编译服务，隔离环境内的 Docker Engine 构建镜像并发布到本地私有仓库。移除本地镜像后，重新拉取同一个标签，核对镜像 ID、程序摘要、运行用户、容器状态与监听端口。

## 一、运行结果

| 检查项 | 2026 年 12 月 28 日 20:09 至 20:11 的结果 | 记录 |
| --- | --- | --- |
| 编译 | Go 1.22.12，linux/amd64，关闭 CGO | [编译和校验](../../../部署实拍/04-宿主机编译.png) |
| 构建上下文 | Alpine 3.19.9 根文件系统、服务可执行文件和离线 Dockerfile | [构建输入](../../../部署实拍/05-镜像构建环境.png) |
| 生成镜像 | Docker Engine 26.1.4，构建 8 个步骤，镜像 ID 前缀 `9c9c6fa366c0`。本轮 `docker image ls` 显示 27.9 MB | [镜像列表](../../../部署实拍/06-构建与镜像列表.png) |
| 发布 | `docker push` 向来宾系统内的 Docker Registry 2.8.3 写入镜像，得到清单摘要 | [推送成功](../../../部署实拍/07-推送至本地仓库.png) |
| 回读 | 移除本地标签后重新拉取，推送与拉取时的清单摘要相同，构建与拉取后的镜像 ID 相同 | [拉取和比较](../../../部署实拍/08-移除并回读镜像.png) |
| 运行 | 默认用户为 `oj`，UID 100、GID 101。容器进程正在运行，容器内 TCP 端口 8081 处于 LISTEN 状态 | [进程与端口](../../../部署实拍/09-验证程序与容器监听.png) |
| 清理 | 删除此次实验创建的 `oj-check` 临时容器，来宾系统关机，内存中的临时仓库随之释放 | [清理与退出](../../../部署实拍/10-清理实验容器.png) |

**结果边界。** 镜像只推送到来宾系统内的 `127.0.0.1:15152/oj/problem-submission:7f7b8b7`。本次没有上传到 SWR，也没有替换云端运行中的容器。题库服务以静态发现模式启动，使用随机生成的临时配置。实验不连接数据库、Redis 或 RabbitMQ。进程监听端口只能证明服务进程启动，业务可用性需结合完整环境的功能验证。

### 构建和回读校验值

| 内容 | SHA-256 |
| --- | --- |
| 编译后及容器内的可执行文件 | `1515aa7f7130c088043cee8df801790d1ef6de60f1658776531258f5a753bb92` |
| 推送及拉取时的镜像清单 | `f4e3960ab628c02b2b2fe837decbf6f0921bbefb94a2d355f9e92f114975aa3b` |
| 构建及拉取后的镜像配置 ID | `9c9c6fa366c07afcda120c6bb292b015a4796baeff1cd505b71cb6f53e1aeddc` |

实机视频和截图分别执行了相同的发布流程。视频中镜像 ID 的前缀是 `480aefd37083`，与上表不同。两次编译所得程序的 SHA-256 相同，重新构建时文件时间和构建时间等元数据会发生变化。复验应比较**同一轮实验中**的构建和回读结果。清单摘要与镜像配置 ID 分别对应不同的对象。

## 二、与仓库构建方式的差异

[项目原始 Dockerfile](evidence/Dockerfile.original) 使用两阶段构建。第一阶段在 `golang:1.22-alpine` 编译，第二阶段以 `alpine:3.19` 作为运行时镜像，创建用户并复制二进制文件。原始配置适用于常规开发和部署。

[本次离线 Dockerfile](engine/Dockerfile.offline) 将编译移到 Linux 宿主机，保留原工程的 `-mod=readonly`、`-trimpath`、`-tags=nomsgpack` 和 `-ldflags="-s -w"`，增加 `-buildvcs=false` 以避免依赖本机 Git 元数据。宿主机提前导出官方 Alpine 3.19 的 amd64 根文件系统，离线构建时用 `FROM scratch` 和 `ADD` 导入。运行阶段继续创建 `oj` 用户、设置可写目录、复制正式服务程序、声明 8081 端口和服务入口。Docker Engine 在来宾系统内执行实际的 `docker build`、`docker push`、`docker pull` 和 `docker run`，本次选用传统构建器，终端保留了相应的弃用提醒。

两种封装的基础层、元数据与编译环境存在差异，镜像体积应分开标注。仓库早期部署记录中的 39.5 MB 不用于解释本轮的 27.9 MB。该实验没有给出同条件的体积优化对照。

## 三、怎样复验

准备一台 Linux amd64 机器，建议使用 Debian 13，预留约 4 GiB 磁盘和 4 GiB 可用内存。需安装 Bash、Python 3、Git、curl、dpkg-deb、tar、gzip、GNU coreutils 和 QEMU 依赖的基础运行库。宿主机只需普通用户权限。首次准备会从 Go、Docker、Debian、Docker Hub、GitHub 和 Go 模块代理获取公开软件及项目源码。下载地址、选定版本和校验值列在 [prepare.sh](prepare.sh) 及 [Debian 包清单](engine/Packages) 中。Debian 镜像站如已替换相应版本，可按清单中的文件名和 SHA-256 检查 Debian 快照源中的对应归档。

在本说明所在的 `docs/evidence/local-20261228/docker/` 目录中执行以下命令。首次运行时让 `prepare.sh` 自动检出 `7f7b8b7`。如要复用已有源码，`repo/` 必须是该提交的干净检出。脚本会逐一校验题库服务的文件，包括 README，直接复制当前主分支会因文档路径变化而校验失败。

```bash
sha256sum --check SHA256SUMS
bash prepare.sh
bash engine/record.sh
```

`prepare.sh` 仅把运行工具解压到此目录并准备依赖。`engine/record.sh` 对应录制过程中的控制台命令，它会编译题库服务并在本机启动临时的 QEMU TCG 来宾系统。脚本输出真实控制台记录，重复执行不会另存视频。成功时会在关机前输出 `END OF OJ EXPERIMENT: PASS`，请同时查看当轮镜像摘要、程序摘要和容器输出。

- [run.sh](engine/run.sh) 封装来宾启动文件。QEMU 使用用户态 CPU 模拟，配置两个虚拟 CPU、2200 MiB 内存，不接外部网卡、不挂载宿主机目录。
- [guest-init](engine/guest-init) 启动离线 Docker Engine 与临时仓库。数据存储于来宾系统内存，关机后释放。
- [experiment.sh](engine/experiment.sh) 显示构建输入并执行构建、发布、回读、容器启动和清理。执行入口为 `engine/record.sh`，不要在已有生产环境中单独执行来宾内部脚本。
- [source.sha256](evidence/source.sha256) 是原始题库服务的文件清单和内容摘要。[terminal.txt](evidence/terminal.txt) 保留命令和结果，去除了 ANSI 控制符及反复刷新的传输进度。未整理的串口与编译输出见 [serial.raw](evidence/serial.raw)。

宿主机和来宾都不需要 SSH 私钥、真实账号密码或云服务器访问权限。
