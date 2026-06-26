# ============================================================
# HZX-应用框架 - Docker 容器版
# 基于 Python 3.12 slim，支持 PyQt5 GUI（通过 xvfb 虚拟显示）
# 内置 cron，方便执行 24 小时定时任务
# ============================================================
FROM python:3.12-slim

LABEL maintainer="IT-钟" \
      description="HZX-应用框架 Docker 版" \
      version="1.0.0"

# 安装系统依赖
# - PyQt5 需要 xcb、xkbcommon 等图形库
# - xvfb 提供虚拟显示器，让 GUI 在无物理显示器环境下运行
# - x11vnc + noVNC 提供浏览器远程桌面访问
# - cron 用于定时任务调度
# - procps 提供 ps/kill 等进程管理工具
RUN apt-get update && apt-get install -y --no-install-recommends \
        libxcb-xinerama0 \
        libxcb-icccm4 \
        libxcb-image0 \
        libxcb-keysyms1 \
        libxcb-randr0 \
        libxcb-render-util0 \
        libxcb-xkb1 \
        libxkbcommon-x11-0 \
        libxkbcommon0 \
        libegl1 \
        libgl1 \
        libxext6 \
        libx11-6 \
        libxcb1 \
        libxkbcommon-x11-0 \
        libdbus-1-3 \
        xvfb \
        x11vnc \
        cron \
        procps \
        tini \
        wget \
    && rm -rf /var/lib/apt/lists/*

# 下载 noVNC，提供 Web VNC 客户端（通过浏览器访问 GUI）
RUN wget -qO- https://github.com/novnc/noVNC/archive/refs/tags/v1.5.0.tar.gz | tar xz -C /opt && \
    mv /opt/noVNC-* /opt/noVNC && \
    pip install --no-cache-dir websockify

WORKDIR /app

# 复制依赖文件并安装 Python 包
COPY requirements.txt .
# 移除 Windows 独占的 PyInstaller，避免安装失败
RUN sed -i '/PyInstaller/d' requirements.txt && \
    pip install --no-cache-dir -r requirements.txt

# 复制应用代码
COPY app.py config.py updater.py ./
COPY pages/ ./pages/
COPY app_icon.ico ./

# 创建日志、缓存目录
RUN mkdir -p logs /app/config

# 配置 cron 日志
RUN touch /var/log/cron.log && chmod 0666 /var/log/cron.log

# 复制入口脚本
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# 复制定时任务配置（若有）
COPY crontab /etc/cron.d/app-cron
RUN chmod 0644 /etc/cron.d/app-cron && crontab /etc/cron.d/app-cron 2>/dev/null || true

# 环境变量
ENV DISPLAY=:99 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai

# 使用 tini 作为 init 进程，正确处理信号
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["/entrypoint.sh"]
