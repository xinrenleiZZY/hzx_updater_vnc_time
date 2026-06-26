"""
HZX-定时唤醒 配置文件
"""
import os, sys, json

# ===== 应用信息 =====
APP_NAME = "HZX-定时唤醒"
VERSION = "V4.0.0"
DEVELOPER = "IT-钟"
PHONE = "18072740843"

# ===== 路径 =====
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE_DIR, "logs")
SETTINGS_PATH = os.path.join(BASE_DIR, "settings.json")

# ===== 默认值 =====
DEFAULT_THEME = "light"  # light / dark

# ===== 设置持久化 =====
def load_settings():
    """加载持久化设置"""
    defaults = {
        "theme": DEFAULT_THEME,
        "auto_update": True,
        "update_source": "auto",
        "err_report": False,
        "err_email": "2787326121@qq.com",
        "pinned_tasks": [],  # 添加到首页的任务ID列表
        "bot_accounts": [],  # [{"id":"...","name":"...","app_id":"...","app_secret":"...","open_id":"..."}]
        "chats": [],         # [{"id":"...","name":"...","chat_id":"..."}]
        "users": [],         # [{"id":"...","name":"...","open_id":"..."}]
    }
    if os.path.exists(SETTINGS_PATH):
        try:
            with open(SETTINGS_PATH, 'r', encoding='utf-8') as f:
                saved = json.load(f)
                defaults.update(saved)
        except:
            pass
    return defaults

def save_settings(settings: dict):
    """保存持久化设置"""
    try:
        with open(SETTINGS_PATH, 'w', encoding='utf-8') as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
    except:
        pass
