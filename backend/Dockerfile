# GB28181 Analyzer 后端镜像
# 只装运行时依赖；tshark/ffmpeg 是分析链路的硬依赖，必须进镜像。
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8788 \
    DATA_DIR=/app/data \
    # N-P0-1：与 docker-compose.yml 同步。镜像默认只接受容器内前端代理透传的
    # Host（backend/localhost/127.0.0.1），HOST=0.0.0.0 时启动守卫据此放行。
    # 对外开放前必须显式配置：运行时用 -e ALLOWED_HOSTS=<自己的域名> 覆盖本行，
    # 并配好认证与 TLS，不要把本行改回 '*'。
    ALLOWED_HOSTS=backend,localhost,127.0.0.1

RUN echo "wireshark-common wireshark-common/install-setuid boolean true" \
      | debconf-set-selections \
 && apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ca-certificates ffmpeg tshark \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app
RUN mkdir -p /app/data

EXPOSE 8788

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8788/api/v1/health')" || exit 1

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8788"]
