#!/bin/bash
# ============================================================
# HZX-应用框架 Docker 入口脚本
# 1. 启动虚拟显示器 (Xvfb)
# 2. 启动 cron 守护进程（支持定时任务）
# 3. 启动 x11vnc（VNC 服务，捕获 GUI 画面）
# 4. 启动 noVNC（WebSocket 桥接，浏览器访问 GUI）
# 5. 启动 HZX 应用界面
# ============================================================
set -e

echo "[Entrypoint] 启动 Xvfb 虚拟显示器 (Display :99)..."
Xvfb :99 -screen 0 1280x720x24 &
XVFB_PID=$!
sleep 1

# 验证 Xvfb 是否启动成功
if ! kill -0 $XVFB_PID 2>/dev/null; then
    echo "[Entrypoint] ERROR: Xvfb 启动失败！"
    exit 1
fi
echo "[Entrypoint] Xvfb 已启动 (PID: $XVFB_PID)"

# 启动 cron 守护进程
echo "[Entrypoint] 启动 cron 守护进程..."
cron -f &
CRON_PID=$!
echo "[Entrypoint] cron 已启动 (PID: $CRON_PID)"

# 启动 x11vnc（将 Xvfb 画面转为 VNC 服务）
echo "[Entrypoint] 启动 x11vnc (VNC :5900)..."
x11vnc -display :99 -forever -shared -nopw -quiet &
X11VNC_PID=$!
sleep 1
echo "[Entrypoint] x11vnc 已启动 (PID: $X11VNC_PID)"

# 启动 noVNC（将 VNC 桥接为 WebSocket，通过浏览器访问）
# 访问地址: http://localhost:6666/vnc.html
echo "[Entrypoint] 启动 noVNC 网页客户端 (端口 6666)..."
/opt/noVNC/utils/novnc_proxy --vnc localhost:5900 --listen 6666 --web /opt/noVNC > /dev/null 2>&1 &
NOVNC_PID=$!
sleep 1
echo "[Entrypoint] noVNC 已启动 (PID: $NOVNC_PID)"
echo "[Entrypoint] 浏览器访问: http://localhost:6666/vnc.html"

# 启动主应用
echo "[Entrypoint] 启动 HZX-应用框架..."
echo "[Entrypoint] 显示分辨率: 1280x720"
echo "[Entrypoint] 时区: $(cat /etc/timezone 2>/dev/null || echo 'Asia/Shanghai')"
echo "============================================"

cd /app
python app.py &

APP_PID=$!

# 捕获退出信号，优雅关闭
cleanup() {
    echo "[Entrypoint] 收到退出信号，正在关闭服务..."
    kill $APP_PID 2>/dev/null || true
    kill $NOVNC_PID 2>/dev/null || true
    kill $X11VNC_PID 2>/dev/null || true
    kill $CRON_PID 2>/dev/null || true
    kill $XVFB_PID 2>/dev/null || true
    wait
    echo "[Entrypoint] 所有服务已关闭。"
    exit 0
}
trap cleanup SIGTERM SIGINT

# 等待任意子进程退出
wait -n $APP_PID $NOVNC_PID $X11VNC_PID $CRON_PID $XVFB_PID

echo "[Entrypoint] 有进程退出，容器即将停止..."
cleanup
