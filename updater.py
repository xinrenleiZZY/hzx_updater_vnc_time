"""
HZX-定时唤醒 更新检查模块
更新源优先级：GitHub Release > NAS 文件
"""
import sys, os, json, re, shutil, subprocess, time, tempfile, threading

from config import VERSION, BASE_DIR


# ===== 更新源配置 =====
GITHUB_OWNER = "xinrenleiZZY"               # TODO: 替换
GITHUB_REPO = "hzx_updater_vnc_time"        # TODO: 替换
# ===== 代理配置 =====
# 如果局域网内有 Clash 中转 VM，在这里添加 IP（端口 7890）
# 例如: VM 的 IP 是 192.168.40.50
# 所有业务员 exe 都会自动探测这些地址
CLASH_LAN_NODES = [
    "192.168.40.32:7897",  # VM Clash 代理  
    "192.168.40.3",        # NAS
]

NAS_UPDATE_DIR = r"\\192.168.40.3\钟正洋\HZX-update-vnc-time"  # NAS 更新目录  TODO: 替换

GITHUB_API = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"


def _parse_version(v: str) -> tuple:
    """将 'V10.0.1' 转为 (10,0,1) 元组以便比较"""
    try:
        return tuple(int(x) for x in v.lstrip("Vv").split("."))
    except:
        return (0, 0, 0)


def _download_file(url: str, save_path: str, progress_cb=None):
    """下载文件，支持进度回调"""
    import requests
    proxies_list = UpdateChecker._get_proxy()
    _resp = None
    for _proxy_url in proxies_list:
        _proxies = {"http": _proxy_url, "https": _proxy_url}
        try:
            _resp = requests.get(url, stream=True, proxies=_proxies, timeout=30)
            break
        except:
            continue
    if _resp is None:
        _resp = requests.get(url, stream=True, timeout=30)
    r = _resp
    r.raise_for_status()
    total = int(r.headers.get("content-length", 0))
    downloaded = 0
    with open(save_path, "wb") as f:
        for chunk in r.iter_content(chunk_size=8192):
            if chunk:
                f.write(chunk)
                downloaded += len(chunk)
                if progress_cb and total:
                    progress_cb(downloaded / total)
    return save_path


class UpdateInfo:
    """更新信息"""
    def __init__(self, version: str, download_url: str, source: str, note: str = ""):
        self.version = version
        self.download_url = download_url
        self.source = source  # "github" / "nas"
        self.note = note

    def __bool__(self):
        return bool(self.version or self.note)


class UpdateChecker:
    """检查更新"""

    @staticmethod
    def _get_proxy():
        """获取代理列表（按优先级排序），不测试连通性"""
        proxies = []
        # 1. 环境变量（最高优先级）
        env_proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY")
        if env_proxy:
            proxies.append(env_proxy)
        # 2. 本地 Clash 端口
        for port in [7890]:
            proxies.append(f"http://127.0.0.1:{port}")
        # 3. 局域网 Clash 中转
        for _entry in CLASH_LAN_NODES:
            if ':' in _entry:
                proxies.append(f"http://{_entry}")
            else:
                proxies.append(f"http://{_entry}:7890")
        return proxies

    @staticmethod
    def _get_github_headers() -> dict:
        """获取 GitHub API 请求头，优先使用环境变量中的 token"""
        headers = {"Accept": "application/vnd.github.v3+json"}
        token = os.environ.get("GITHUB_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    @staticmethod
    def check_github() -> UpdateInfo:
        """检查 GitHub Release"""
        import requests
        headers = UpdateChecker._get_github_headers()
        proxies_list = UpdateChecker._get_proxy()

        print(f"[Updater] GitHub check: {len(proxies_list)} proxies to try: {proxies_list}")

        # 逐个代理尝试，直到成功（每个最多等 5 秒）
        _exceptions = []
        for i, _proxy_url in enumerate(proxies_list):
            _proxies = {"http": _proxy_url, "https": _proxy_url}
            try:
                print(f"[Updater] Trying proxy [{i}]: {_proxy_url}")
                r = requests.get(GITHUB_API, proxies=_proxies, headers=headers, timeout=5)
                print(f"[Updater] Proxy [{i}] success: status={r.status_code}")
                break
            except Exception as e:
                print(f"[Updater] Proxy [{i}] failed: {e}")
                _exceptions.append(e)
                continue
        else:
            # 所有代理都失败，尝试直连
            print(f"[Updater] All proxies failed, trying direct connection...")
            try:
                r = requests.get(GITHUB_API, headers=headers, timeout=5)
                print(f"[Updater] Direct success: status={r.status_code}")
            except requests.exceptions.ConnectionError:
                print(f"[Updater] Direct failed: ConnectionError")
                return UpdateInfo("", "", "github", "⚠️ 网络连接失败 (请检查代理或网络)")
            except Exception as e:
                print(f"[Updater] Direct failed: {e}")
                return UpdateInfo("", "", "github", f"⚠️ 直连也失败，请检查网络")

        if r.status_code == 403 and "rate limit" in r.text:
            print(f"[Updater] Rate limited")
            return UpdateInfo("", "", "github", "⚠️ GitHub 连接成功但 API 限流 (请设置 GITHUB_TOKEN)")
        if r.status_code != 200:
            print(f"[Updater] Bad status: {r.status_code}")
            return UpdateInfo("", "", "github", f"⚠️ GitHub 返回状态码 {r.status_code}")

        data = r.json()
        remote_ver = data.get("tag_name", "")
        if not remote_ver:
            print(f"[Updater] No tag_name in response")
            return UpdateInfo("", "", "github", "⚠️ GitHub Release 未找到版本号")

        download_url = ""
        for asset in data.get("assets", []):
            name = asset.get("name", "")
            if name.endswith(".exe") and ("HZX" in name.upper()):
                download_url = asset.get("browser_download_url", "")
                break

        note = data.get("body", "")[:200] if data.get("body") else ""
        print(f"[Updater] Success: ver={remote_ver}, has_download={bool(download_url)}")
        return UpdateInfo(remote_ver, download_url, "github", note)

    @staticmethod
    def check_nas() -> UpdateInfo:
        """检查 NAS 更新目录（带超时，防止 SMB 路径卡死）"""
        print(f"[Updater] NAS check start: {NAS_UPDATE_DIR}")
        result = [UpdateInfo("", "", "nas")]

        def _do_check():
            try:
                ver_file = os.path.join(NAS_UPDATE_DIR, "version.txt")
                exe_file = os.path.join(NAS_UPDATE_DIR, "HZX-定时唤醒.exe")
                print(f"[Updater] NAS checking: ver_file={ver_file}")
                if not os.path.exists(ver_file):
                    print(f"[Updater] NAS: version.txt not found")
                    return
                if not os.path.exists(exe_file):
                    print(f"[Updater] NAS: exe not found")
                    return
                with open(ver_file, "r", encoding="utf-8") as f:
                    remote_ver = f.read().strip()
                print(f"[Updater] NAS success: ver={remote_ver}, exe exists")
                result[0] = UpdateInfo(remote_ver, exe_file, "nas")
            except Exception as e:
                print(f"[Updater] NAS check exception: {e}")

        t = threading.Thread(target=_do_check, daemon=True)
        t.start()
        t.join(timeout=5)  # 最多等 5 秒
        print(f"[Updater] NAS check done, result: ver={result[0].version!r}")
        return result[0]

    @staticmethod
    def has_update(current_ver: str, remote_ver: str) -> bool:
        """比较版本号"""
        if not remote_ver:
            return False
        try:
            return _parse_version(remote_ver) > _parse_version(current_ver)
        except:
            return remote_ver != current_ver

    @classmethod
    def check(cls, sources: list = None) -> UpdateInfo:
        """按优先级检查多个源，返回第一个有效的更新"""
        if sources is None:
            sources = ["github", "nas"]

        first_error = None  # 记录第一个源的错误提示
        remote_info = None
        for src in sources:
            if src == "github":
                info = cls.check_github()
            elif src == "nas":
                info = cls.check_nas()
            else:
                continue

            if not info:
                continue

            if info.version and remote_info is None:
                remote_info = info

            if cls.has_update(VERSION, info.version):
                return info

            # 记录第一个有 note 的信息（错误提示）
            if info.note and first_error is None:
                first_error = info

        # 无更新但有远程版本 → 返回版本信息（清空下载地址，防止 UI 误判为可更新）
        if remote_info:
            remote_info.note = f"远程版本: {remote_info.version} (当前: {VERSION})"
            remote_info.download_url = ""
            return remote_info

        # 无更新且无远程版本 → 返回错误提示
        if first_error:
            return first_error

        return UpdateInfo("", "", "", "未检测到更新源")


def apply_update(download_url: str, source: str, progress_cb=None) -> tuple:
    """应用更新，返回 (success, message)

    - 下载新 exe → app.exe.new
    - 写 batch 脚本 → kill 旧进程 → 覆盖 → 启动新版本
    """
    if not download_url:
        return False, "无下载地址"

    current_exe = sys.executable if getattr(sys, 'frozen', False) else None
    if not current_exe:
        return False, "仅 exe 模式支持自更新"

    new_exe = current_exe + ".new"

    try:
        if source == "nas":
            # NAS 直接复制
            shutil.copy2(download_url, new_exe)
        else:
            # GitHub 下载（带进度回调）
            _download_file(download_url, new_exe, progress_cb)

        if not os.path.exists(new_exe):
            return False, "下载失败"

        # 校验新 exe 大小（至少 1MB）
        if os.path.getsize(new_exe) < 1024 * 1024:
            os.remove(new_exe)
            return False, "下载文件不完整"

        exe_name = os.path.basename(current_exe)
        exe_dir = os.path.dirname(current_exe)

        # 写 batch 脚本
        bat_path = os.path.join(BASE_DIR, "_update.bat")
        bat_content = f"""@echo off
chcp 65001 >nul
title HZX-定时唤醒 - 更新中...

:: 等旧进程完全退出（最多等 10 秒）
set RETRY=0
:wait_exit
taskkill /f /im "{exe_name}" >nul 2>&1
timeout /t 1 /nobreak >nul
set /a RETRY+=1
if %RETRY% lss 10 (
    tasklist /fi "imagename eq {exe_name}" 2>nul | find /i "{exe_name}" >nul
    if not errorlevel 1 goto wait_exit
)

:: 确保原 exe 已删除
:retry_del
del /f /q "{current_exe}" >nul 2>&1
if exist "{current_exe}" (
    timeout /t 1 /nobreak >nul
    goto retry_del
)

:: 移动新 exe 到原位置
move /y "{new_exe}" "{current_exe}" >nul 2>&1
if not exist "{current_exe}" (
    echo 更新文件移动失败
    pause
    exit /b 1
)

:: 启动新版本
start "" /D "{exe_dir}" "{current_exe}"

:: 清理自己
del /f /q "%~f0" >nul 2>&1
"""
        with open(bat_path, "w", encoding="utf-8") as f:
            f.write(bat_content)

        # 启动 batch，退出当前进程
        subprocess.Popen([bat_path], shell=True, creationflags=subprocess.CREATE_NO_WINDOW)
        return True, "更新完成，正在重启..."

    except Exception as e:
        import traceback
        return False, f"更新失败: {e}\n{traceback.format_exc()}"
