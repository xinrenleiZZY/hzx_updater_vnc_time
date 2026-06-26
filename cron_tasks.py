"""
HZX-应用框架 - 定时任务脚本
由 cron 调度，每 24 小时执行一次

使用方式（在 crontab 中添加）:
    0 2 * * * root cd /app && python /app/cron_tasks.py >> /var/log/cron.log 2>&1

可在此文件中添加各种定时任务逻辑:
    - 数据清理
    - 报表生成
    - 远程同步
    - 日志归档
    - 健康检查
"""
import os
import sys
import time
import logging

# 日志配置
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger("cron_tasks")


def cleanup_logs():
    """清理 30 天前的旧日志"""
    log_dir = os.path.join(os.path.dirname(__file__), "logs")
    if not os.path.exists(log_dir):
        return
    now = time.time()
    cutoff = 30 * 86400  # 30 天
    for fname in os.listdir(log_dir):
        fpath = os.path.join(log_dir, fname)
        if os.path.isfile(fpath) and fname.endswith(".log"):
            if now - os.path.getmtime(fpath) > cutoff:
                os.remove(fpath)
                logger.info(f"已清理旧日志: {fname}")


def health_check():
    """检查应用进程是否在运行，异常时记录日志"""
    import subprocess
    try:
        result = subprocess.run(
            ["pgrep", "-f", "python app.py"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            pids = result.stdout.strip().split()
            logger.info(f"应用运行正常，PID: {', '.join(pids)}")
        else:
            logger.warning("应用进程未运行！")
    except Exception as e:
        logger.error(f"健康检查失败: {e}")


def main():
    logger.info("=" * 50)
    logger.info("定时任务开始执行")
    logger.info(f"Python 版本: {sys.version}")
    logger.info(f"工作目录: {os.getcwd()}")

    # 执行各项任务
    cleanup_logs()
    health_check()

    logger.info("定时任务执行完毕")
    logger.info("=" * 50)


if __name__ == "__main__":
    main()
