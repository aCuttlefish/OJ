# ai-agent：AI Debug Agent 微服务镜像
# 构建：docker build -t oj-ai-agent:test ./services/ai-agent
# 说明：基于 python:3.11-slim，以非 root 用户运行；PIP_INDEX_URL 可用 build-arg 覆盖为国内镜像源。
FROM python:3.11-slim

ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    SERVICE_PORT=8082

WORKDIR /app

# 1) 先安装依赖，利用 Docker 层缓存（只有 requirements.txt 变化才重装）
COPY requirements.txt ./
RUN pip install --no-cache-dir -i "${PIP_INDEX_URL}" -r requirements.txt

# 2) 创建非 root 运行用户
RUN groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin appuser

# 3) 拷贝业务代码（tests 不进镜像）
COPY --chown=appuser:appuser app ./app

USER appuser

EXPOSE 8082

# 健康检查：/health 在 Redis 断开时仍返回 200（degraded），容器不会被误杀
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.getenv('SERVICE_PORT','8082'), timeout=2).read()"

# 进程内部固定监听 SERVICE_PORT（契约：绝不读取宿主机映射变量）
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${SERVICE_PORT:-8082}"]
