# judge-worker：弹性判题沙箱微服务镜像
# 构建：docker build -t oj-judge-worker:test ./services/judge-worker
# 说明：基于 python:3.11-slim；安装 g++（编译 C++ 提交）与 util-linux（提供 prlimit 沙箱限制）；
#       显式创建非 root 用户 ojjudge 运行；PIP_INDEX_URL / APT_MIRROR 可用 build-arg 覆盖。
FROM python:3.11-slim

ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ARG APT_MIRROR=mirrors.huaweicloud.com

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    SERVICE_PORT=8083

WORKDIR /app

# 1) 安装 g++ 与 prlimit（util-linux），并清理 apt 缓存；可选替换 Debian 镜像源加速国内构建
RUN if [ -n "${APT_MIRROR}" ]; then \
      sed -i "s|deb.debian.org|${APT_MIRROR}|g" /etc/apt/sources.list.d/debian.sources 2>/dev/null \
        || sed -i "s|deb.debian.org|${APT_MIRROR}|g" /etc/apt/sources.list 2>/dev/null || true; \
    fi \
    && apt-get update \
    && apt-get install -y --no-install-recommends g++ util-linux \
    && rm -rf /var/lib/apt/lists/*

# 2) 先安装 Python 依赖，利用 Docker 层缓存
COPY requirements.txt ./
RUN pip install --no-cache-dir -i "${PIP_INDEX_URL}" -r requirements.txt

# 3) 创建非 root 运行用户
RUN groupadd --gid 10001 ojjudge \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin ojjudge \
    && chmod 1777 /tmp

# 4) 拷贝业务代码（tests 不进镜像）
COPY --chown=ojjudge:ojjudge app ./app

USER ojjudge

# 注意：严禁在 compose 中给本容器绑定宿主机端口（否则 --scale judge-worker=N 会端口冲突）
EXPOSE 8083

# 进程内部固定监听 SERVICE_PORT（契约：绝不读取宿主机映射变量）
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${SERVICE_PORT:-8083}"]
