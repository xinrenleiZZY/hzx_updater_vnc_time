"""
HZX 定时任务引擎
- 支持 interval（间隔秒数）和 cron（min hour day month weekday）两种调度模式
- 任务持久化到 tasks.json
- 每个任务独立日志文件
- 后台线程轮询调度
"""
import os
import json
import time
import uuid
import threading
import logging
from datetime import datetime
from typing import Optional

from feishu_bot import send_text as webhook_send_text, DEFAULT_WEBHOOK_URL, DEFAULT_SECRET
from feishu_api_bot import send_text as api_send_text
from config import load_settings

# ===== 配置 =====
TASKS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tasks.json")
TASK_LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "tasks")
SCHEDULER_LOCK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scheduler.lock")

logger = logging.getLogger("task_engine")


# ===== 数据结构 =====
def new_task_id() -> str:
    return uuid.uuid4().hex[:12]


def default_task(name: str = "新任务") -> dict:
    return {
        "id": new_task_id(),
        "name": name,
        "enabled": True,
        "schedule_type": "interval",       # "interval" | "cron"
        "interval_seconds": 86400,         # 默认 24 小时
        "cron_expr": "0 9 * * *",          # cron: 分 时 日 月 周
        "webhook_url": "",                 # 为空则用默认（旧方式）
        "secret": "",                      # 为空则用默认
        "send_type": "webhook",            # "webhook" | "api"
        "bot_id": "",                      # 应用机器人 ID（api 方式）
        "chat_id": "",                     # 群聊/用户 ID（api 方式）
        "chat_type": "chat",               # "chat" | "user"
        "message": "定时任务提醒",
        "at_user_ids": [],                   # @ 的用户 user_id（账号ID）
        "at_user_names": [],                 # @ 用户时附带的显示名
        "at_all": False,                   # 是否 @所有人
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "stats": {
            "total_runs": 0,
            "success_count": 0,
            "fail_count": 0,
            "last_run_time": "",
            "last_duration": 0.0,
            "last_status": "",             # "success" | "fail"
            "last_error": "",
        }
    }


# ===== 持久化 =====
def load_tasks() -> list:
    """从 tasks.json 加载所有任务"""
    if not os.path.exists(TASKS_FILE):
        return []
    try:
        with open(TASKS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
            return []
    except (json.JSONDecodeError, IOError) as e:
        logger.error(f"加载任务失败: {e}")
        return []


def save_tasks(tasks: list):
    """保存任务到 tasks.json"""
    os.makedirs(os.path.dirname(TASKS_FILE), exist_ok=True)
    try:
        with open(TASKS_FILE, "w", encoding="utf-8") as f:
            json.dump(tasks, f, ensure_ascii=False, indent=2)
    except IOError as e:
        logger.error(f"保存任务失败: {e}")


def find_task(tasks: list, task_id: str) -> Optional[dict]:
    for t in tasks:
        if t["id"] == task_id:
            return t
    return None


# ===== 任务日志 =====
def write_task_log(task_id: str, message: str):
    """写入单个任务的日志文件"""
    os.makedirs(TASK_LOG_DIR, exist_ok=True)
    log_file = os.path.join(TASK_LOG_DIR, f"{task_id}.log")
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {message}\n")
        # 控制单个日志文件行数
        with open(log_file, "r", encoding="utf-8") as f:
            lines = f.readlines()
        if len(lines) > 2000:
            with open(log_file, "w", encoding="utf-8") as f:
                f.writelines(lines[-1000:])
    except IOError:
        pass


def get_task_log_content(task_id: str) -> str:
    """获取任务的日志内容"""
    log_file = os.path.join(TASK_LOG_DIR, f"{task_id}.log")
    if not os.path.exists(log_file):
        return "暂无日志"
    try:
        with open(log_file, "r", encoding="utf-8") as f:
            return f.read()
    except:
        return "读取日志失败"


# ===== Cron 匹配 =====
def _cron_match(expr: str, now: datetime) -> bool:
    """简易 cron 匹配器，支持 'min hour day month weekday'
    每项支持 * 或具体数字（暂不支持 */2 等复杂表达式）
    """
    parts = expr.strip().split()
    if len(parts) != 5:
        return False

    fields = [
        (int(parts[0]), now.minute),
        (int(parts[1]), now.hour),
        (int(parts[2]), now.day),
        (int(parts[3]), now.month),
        (int(parts[4]), now.weekday()),
    ]

    for expr_val, current_val in fields:
        if expr_val != -1 and expr_val != current_val:
            return False
    return True


def _parse_cron_part(part: str) -> int:
    """解析 cron 单项，* 返回 -1，数字返回 int"""
    part = part.strip()
    if part == "*":
        return -1
    try:
        return int(part)
    except ValueError:
        return -1


def parse_cron_expr(expr: str) -> tuple:
    """解析 cron 表达式为 tuple of ints，* 转为 -1"""
    parts = expr.strip().split()
    if len(parts) != 5:
        return (-1, -1, -1, -1, -1)
    return tuple(_parse_cron_part(p) for p in parts)


def matches_cron(expr: str, now: datetime = None) -> bool:
    """检查当前时间是否匹配 cron 表达式"""
    if now is None:
        now = datetime.now()
    parsed = parse_cron_expr(expr)
    fields = [
        (parsed[0], now.minute),
        (parsed[1], now.hour),
        (parsed[2], now.day),
        (parsed[3], now.month),
        (parsed[4], now.weekday()),
    ]
    for expr_val, current_val in fields:
        if expr_val != -1 and expr_val != current_val:
            return False
    return True


# ===== 调度器 =====
class TaskScheduler:
    """定时任务调度器（单例）"""

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if hasattr(self, "_initialized") and self._initialized:
            return
        self._initialized = True
        self._running = False
        self._thread = None
        self._last_checked = {}  # task_id -> last check timestamp
        self._on_log = None      # 回调：日志输出
        self._on_stats_update = None  # 回调：统计更新
        self._webhook_url = ""   # 当前 Webhook URL
        self._secret = ""        # 当前 Secret

    def set_callbacks(self, on_log=None, on_stats_update=None):
        """设置回调函数（由 UI 页面注册）"""
        self._on_log = on_log
        self._on_stats_update = on_stats_update

    def set_credentials(self, webhook_url: str, secret: str):
        """设置飞书凭证"""
        self._webhook_url = webhook_url
        self._secret = secret

    def start(self):
        """启动调度器后台线程"""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="TaskScheduler")
        self._thread.start()
        self._log("调度器已启动")

    def stop(self):
        """停止调度器"""
        self._running = False
        self._log("调度器已停止")

    def _log(self, msg):
        if self._on_log:
            self._on_log(msg)
        logger.info(msg)

    def _loop(self):
        """调度主循环，每 10 秒检查一次"""
        while self._running:
            try:
                tasks = load_tasks()
                now = datetime.now()
                for task in tasks:
                    if not task.get("enabled", False):
                        continue
                    self._check_and_run(task, now)
            except Exception as e:
                self._log(f"调度循环异常: {e}")
            time.sleep(10)

    def _check_and_run(self, task: dict, now: datetime):
        """检查任务是否需要执行"""
        task_id = task["id"]
        last_check = self._last_checked.get(task_id, 0)
        schedule_type = task.get("schedule_type", "interval")

        # 避免 10 秒间隔内重复触发
        now_ts = time.time()
        if now_ts - last_check < 9:
            return

        should_run = False

        if schedule_type == "interval":
            interval = task.get("interval_seconds", 86400)
            # 首次运行 / 距离上次运行超过间隔
            last_run = task.get("stats", {}).get("last_run_time", "")
            if not last_run:
                should_run = True
            else:
                try:
                    last_ts = datetime.strptime(last_run, "%Y-%m-%d %H:%M:%S").timestamp()
                    if now_ts - last_ts >= interval:
                        should_run = True
                except:
                    should_run = True
        else:
            # cron 模式：每分钟检查一次（精确到分钟）
            if matches_cron(task.get("cron_expr", "0 9 * * *"), now):
                last_run = task.get("stats", {}).get("last_run_time", "")
                if not last_run or not last_run.startswith(now.strftime("%Y-%m-%d %H:%M")):
                    should_run = True

        if should_run:
            self._last_checked[task_id] = now_ts
            self._execute_task(task)

    def _execute_task(self, task: dict):
        """执行单个任务，在新线程中发送飞书消息（同时支持 Webhook 和 API 方式）"""
        task_id = task["id"]
        task_name = task.get("name", "未命名")
        send_type = task.get("send_type", "webhook")

        def _run():
            start_ts = time.time()
            text = task.get("message", "定时任务提醒")
            at_ids = task.get("at_user_ids", [])

            if send_type == "api":
                # ===== API 方式（应用机器人）=====
                settings = load_settings()
                bot_id = task.get("bot_id", "")
                chat_ref = task.get("chat_id", "")
                chat_type = task.get("chat_type", "chat")

                # 查找机器人配置
                bots = settings.get("bot_accounts", [])
                bot = next((b for b in bots if b["id"] == bot_id), None) if bot_id else None

                if not bot:
                    self._log(f"[{task_name}] 执行失败: 未找到应用机器人配置")
                    self._update_stats(task_id, "fail", 0, "未找到应用机器人配置")
                    return

                # 查找群聊/用户配置
                target_id = chat_ref
                if chat_type == "chat":
                    chats = settings.get("chats", [])
                    chat_obj = next((c for c in chats if c["id"] == chat_ref), None) if chat_ref else None
                    if chat_obj:
                        target_id = chat_obj.get("chat_id", "")
                else:
                    users = settings.get("users", [])
                    user_obj = next((u for u in users if u["id"] == chat_ref), None) if chat_ref else None
                    if user_obj:
                        target_id = user_obj.get("open_id", "")

                if not target_id:
                    self._log(f"[{task_name}] 执行失败: 未配置目标群聊/用户")
                    self._update_stats(task_id, "fail", 0, "未配置目标群聊/用户")
                    return

                ok, msg = api_send_text(
                    chat_id=target_id,
                    text=text,
                    at_user_ids=at_ids,
                    app_id=bot.get("app_id"),
                    app_secret=bot.get("app_secret"),
                )
            else:
                # ===== Webhook 方式（旧方式）=====
                webhook = task.get("webhook_url") or self._webhook_url or DEFAULT_WEBHOOK_URL
                secret_k = task.get("secret") or self._secret or DEFAULT_SECRET

                if not webhook or not secret_k:
                    self._log(f"[{task_name}] 执行失败: 未配置 Webhook 或 Secret")
                    self._update_stats(task_id, "fail", 0, "未配置 Webhook 或 Secret")
                    return

                ok, msg = webhook_send_text(webhook, secret_k, text, at_ids)

            duration = time.time() - start_ts
            if ok:
                self._log(f"[{task_name}] 执行成功（{duration:.1f}s）")
                self._update_stats(task_id, "success", duration, "")
                write_task_log(task_id, f"✅ 执行成功 | 耗时 {duration:.1f}s | 消息: {text[:50]}")
            else:
                self._log(f"[{task_name}] 执行失败: {msg}")
                self._update_stats(task_id, "fail", duration, msg)
                write_task_log(task_id, f"❌ 执行失败 | 耗时 {duration:.1f}s | 错误: {msg}")

        threading.Thread(target=_run, daemon=True, name=f"TaskExec-{task_id}").start()

    def _update_stats(self, task_id: str, status: str, duration: float, error: str = ""):
        """更新任务统计信息"""
        tasks = load_tasks()
        task = find_task(tasks, task_id)
        if not task:
            return
        stats = task.setdefault("stats", {})
        stats["total_runs"] = stats.get("total_runs", 0) + 1
        if status == "success":
            stats["success_count"] = stats.get("success_count", 0) + 1
        else:
            stats["fail_count"] = stats.get("fail_count", 0) + 1
        stats["last_run_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        stats["last_duration"] = round(duration, 2)
        stats["last_status"] = status
        if error:
            stats["last_error"] = error
        save_tasks(tasks)

        if self._on_stats_update:
            self._on_stats_update(task_id, stats)

    @staticmethod
    def run_now(task_id: str):
        """立即执行指定任务"""
        tasks = load_tasks()
        task = find_task(tasks, task_id)
        if not task:
            return False, "任务不存在"
        scheduler = TaskScheduler()
        scheduler._execute_task(task)
        return True, "任务已触发"


# ===== 独立运行测试 =====
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    s = TaskScheduler()
    s.set_credentials(
        "https://open.feishu.cn/open-apis/bot/v2/hook/a33e0c5b-93b5-48f8-9846-32287b65e9f4",
        "FGum57mBkK3ZMKxUxiTRuc"
    )
    s._log("测试模式 - 任务引擎加载正常")
    print(f"任务文件: {TASKS_FILE}")
    print(f"当前任务数: {len(load_tasks())}")
