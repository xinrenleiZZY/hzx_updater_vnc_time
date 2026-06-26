"""
HZX-定时唤醒 - 独立调度器守护进程
无窗口后台运行，与 GUI 共享 tasks.json 和日志文件
GUI 关闭后调度器不受影响，继续执行定时任务

使用方式：
    直接双击运行（无窗口），或在计划任务中配置开机自启
    通过任务管理器结束进程来停止
"""
import os
import sys
import time
import logging
import threading

# 确保路径正确
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _BASE_DIR)

from task_engine import TaskScheduler, load_tasks, SCHEDULER_LOCK
from feishu_bot import DEFAULT_WEBHOOK_URL, DEFAULT_SECRET
from config import load_settings, LOG_DIR, APP_NAME


def setup_logging():
    """配置日志到文件（非控制台，避免弹窗）"""
    os.makedirs(LOG_DIR, exist_ok=True)
    log_file = os.path.join(LOG_DIR, "scheduler_daemon.log")

    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s] %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stderr) if sys.stderr else logging.NullHandler(),
        ],
    )

    return logging.getLogger("scheduler_daemon")


def main():
    logger = setup_logging()
    logger.info("=" * 50)
    logger.info(f"{APP_NAME} 独立调度器启动")
    logger.info(f"工作目录: {_BASE_DIR}")

    # 加载飞书凭证
    settings = load_settings()
    webhook = settings.get("feishu_webhook", "") or DEFAULT_WEBHOOK_URL
    secret = settings.get("feishu_secret", "") or DEFAULT_SECRET
    logger.info(f"Webhook: {'已配置' if webhook else '未配置'}")

    # 初始化调度器
    scheduler = TaskScheduler()
    scheduler.set_credentials(webhook, secret)
    scheduler.set_callbacks(
        on_log=lambda msg: logger.info(msg),
    )

    # 创建互斥锁文件，防止 GUI 重复调度
    try:
        with open(SCHEDULER_LOCK, "w") as f:
            f.write(str(os.getpid()))
        logger.info(f"锁文件已创建 (PID: {os.getpid()})")
    except Exception as e:
        logger.warning(f"无法创建锁文件: {e}")

    # 启动调度
    scheduler.start()
    tasks = load_tasks()
    logger.info(f"已加载 {len(tasks)} 个任务")

    # 保持进程存活
    logger.info("调度器运行中，按 Ctrl+C 可停止...")
    try:
        while True:
            time.sleep(10)
    except KeyboardInterrupt:
        logger.info("收到停止信号，正在关闭...")
    except SystemExit:
        pass
    finally:
        scheduler.stop()
        # 删除锁文件
        try:
            if os.path.exists(SCHEDULER_LOCK):
                os.remove(SCHEDULER_LOCK)
                logger.info("锁文件已删除")
        except Exception as e:
            logger.warning(f"删除锁文件失败: {e}")
        logger.info("调度器已停止")
        return 0


if __name__ == "__main__":
    # 隐藏控制台窗口（仅在 Windows 上有效）
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.ShowWindow(ctypes.windll.kernel32.GetConsoleWindow(), 0)
        except:
            pass
    sys.exit(main())
