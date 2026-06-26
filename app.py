"""
HZX-定时唤醒 V4.0.0
定时任务调度管理 - PYQT5 + qfluentwidgets (Fluent Design)
"""
import sys, os, json, threading, shutil, time, email
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from PyQt5.QtCore import Qt, QTimer, pyqtSignal, QObject, QUrl, QThread
from PyQt5.QtGui import QFont, QDesktopServices
from PyQt5.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QVBoxLayout, QLabel, QWidget, QFrame

from qfluentwidgets import (
    FluentWindow, NavigationItemPosition, FluentIcon as FIC,
    SimpleCardWidget, PushButton, PrimaryPushButton, TransparentToolButton,
    LineEdit, TextEdit, InfoBar, InfoBarPosition, IndeterminateProgressRing,
    setTheme, Theme, ComboBox, BodyLabel, TitleLabel,
    CaptionLabel, StrongBodyLabel, SpinBox, ScrollArea,
    setThemeColor, SwitchButton, NavigationPushButton,
)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import APP_NAME, VERSION, DEVELOPER, PHONE, LOG_DIR, load_settings, save_settings
from updater import UpdateChecker, UpdateInfo, apply_update
from pages.task_manager_page import TaskManagerPage, TaskConfigDialog
from pages.task_monitor_page import TaskMonitorPage
from pages.task_file_list_page import TaskFileListPage, TaskLogViewDialog
from pages.bot_accounts_page import BotAccountsPage
from pages.chat_config_page import ChatConfigPage
from pages.user_config_page import UserConfigPage
from task_engine import TaskScheduler, load_tasks, save_tasks, SCHEDULER_LOCK

# ========== 信号基类 ==========
class LogSignal(QObject):
    log_received = pyqtSignal(str)


# ========== 邮件工作线程 ==========
class EmailWorker(QThread):
    done = pyqtSignal(bool, str)  # success, message
    log_signal = pyqtSignal(str)

    def __init__(self, to_addr, subject, body, attachment_paths=None):
        super().__init__()
        self.to_addr = to_addr
        self.subject = subject
        self.body = body
        self.attachment_paths = attachment_paths or []

    def run(self):
        try:
            msg = MIMEMultipart()
            msg["From"] = "2787326121@qq.com"
            msg["To"] = self.to_addr
            msg["Subject"] = self.subject or f"[{APP_NAME}] 用户反馈"
            msg.attach(MIMEText(self.body, "plain", "utf-8"))

            for fp in self.attachment_paths:
                if not os.path.exists(fp): continue
                with open(fp, "rb") as f:
                    part = MIMEBase("application", "octet-stream")
                    part.set_payload(f.read())
                    encoders.encode_base64(part)
                    fn = os.path.basename(fp)
                    part.add_header("Content-Disposition", f"attachment; filename=\"{fn}\"")
                    msg.attach(part)

            _smtp_mod = None
            import zipimport
            for _p in sys.path:
                if _p.endswith('base_library.zip'):
                    try:
                        _zimp = zipimport.zipimporter(_p)
                        _smtp_mod = _zimp.load_module('smtplib')
                        break
                    except:
                        continue
            if _smtp_mod is None:
                import smtplib as _smtp_mod
            with _smtp_mod.SMTP("smtp.qq.com", 587, timeout=30) as s:
                s.starttls()
                s.login("2787326121@qq.com", "nfjrsfsqiorkdega")
                s.send_message(msg)
            self.done.emit(True, "邮件已发送")
        except Exception as e:
            import traceback
            err = f"{e}"
            self.log_signal.emit(f"[邮箱] 发送失败: {err}\n{traceback.format_exc()}")
            self.done.emit(False, err)


# ========== 主窗口 ==========
class MainWindow(FluentWindow):
    _update_check_done = pyqtSignal(object)
    _manual_check_done = pyqtSignal(object)
    _pending_update_info = None

    def __init__(self):
        super().__init__()
        self.settings = load_settings()

        is_dark = self.settings.get("theme", "light") == "dark"
        if is_dark:
            setTheme(Theme.DARK)
        else:
            setTheme(Theme.LIGHT)
        setThemeColor("#0078D4")

        from PyQt5.QtGui import QColor
        self.setCustomBackgroundColor(
            QColor(243, 243, 243),
            QColor(28, 28, 28)
        )

        self.setWindowTitle(f"{APP_NAME} {VERSION}")
        self.resize(1200, 800)
        os.makedirs(LOG_DIR, exist_ok=True)

        # 更新进度信号（线程安全）
        self._update_signal = LogSignal()
        self._update_signal.log_received.connect(self._on_update_progress)
        self._update_progress = None

        # 创建页面
        self.home_page = HomePage(self)
        self.log_page = LogPage(self)
        self.settings_page = SettingsPage(self)
        self.email_page = EmailPage(self)
        self.tutorial_page = TutorialPage(self)
        self.version_page = VersionPage(self)
        self.task_manager_page = TaskManagerPage(self)
        self.task_monitor_page = TaskMonitorPage(self)
        self.task_file_list_page = TaskFileListPage(self)
        self.bot_accounts_page = BotAccountsPage(self)
        self.chat_config_page = ChatConfigPage(self)
        self.user_config_page = UserConfigPage(self)

        self.home_page.setObjectName("home")
        self.log_page.setObjectName("processLog")
        self.settings_page.setObjectName("settings")
        self.email_page.setObjectName("emailFeedback")
        self.tutorial_page.setObjectName("tutorial")
        self.version_page.setObjectName("versionInfo")
        self.task_manager_page.setObjectName("taskManager")
        self.task_monitor_page.setObjectName("taskMonitor")
        self.task_file_list_page.setObjectName("taskFileList")
        self.bot_accounts_page.setObjectName("botAccounts")
        self.chat_config_page.setObjectName("chatConfig")
        self.user_config_page.setObjectName("userConfig")

        transparent_style = "QWidget{background:transparent;} QScrollArea{background:transparent;}"
        for page in [self.home_page, self.log_page, self.settings_page,
                     self.email_page, self.tutorial_page, self.version_page,
                     self.task_manager_page, self.task_monitor_page,
                     self.task_file_list_page, self.bot_accounts_page,
                     self.chat_config_page, self.user_config_page]:
            page.setStyleSheet(transparent_style)
            if hasattr(page, 'viewport'):
                page.viewport().setStyleSheet("background:transparent;")

        ni = self.navigationInterface

        # ===== 首页 =====
        self.addSubInterface(self.home_page, FIC.HOME, "首页", isTransparent=True)

        # ===== 定时任务 =====
        self.addSubInterface(self.task_manager_page, FIC.DEVELOPER_TOOLS, "任务管理",
                             NavigationItemPosition.SCROLL, isTransparent=True)
        self.addSubInterface(self.task_monitor_page, FIC.ALBUM, "任务监控",
                             NavigationItemPosition.SCROLL, isTransparent=True)
        self.addSubInterface(self.task_file_list_page, FIC.DOCUMENT, "文件列表",
                             NavigationItemPosition.SCROLL, isTransparent=True)
        self.addSubInterface(self.bot_accounts_page, FIC.PEOPLE, "应用机器人",
                             NavigationItemPosition.SCROLL, isTransparent=True)
        self.addSubInterface(self.chat_config_page, FIC.CHAT, "群聊配置",
                             NavigationItemPosition.SCROLL, isTransparent=True)
        self.addSubInterface(self.user_config_page, FIC.PEOPLE, "用户管理",
                             NavigationItemPosition.SCROLL, isTransparent=True)

        # ===== 主功能 =====
        self.addSubInterface(self.log_page, FIC.LIBRARY, "日志", NavigationItemPosition.SCROLL, isTransparent=True)
        self.addSubInterface(self.settings_page, FIC.SETTING, "设置", NavigationItemPosition.SCROLL, isTransparent=True)
        self.addSubInterface(self.email_page, FIC.MAIL, "邮箱反馈", NavigationItemPosition.SCROLL, isTransparent=True)

        # ===== 帮助组 =====
        self._help_group = QFrame(); self._help_group.setObjectName("helpGroup"); self._help_group.setStyleSheet("background:transparent;")
        gl2 = QVBoxLayout(self._help_group)
        gl2.addWidget(TitleLabel("帮助")); gl2.addWidget(BodyLabel("选择下方功能"))
        self.addSubInterface(self._help_group, FIC.HELP, "帮助", NavigationItemPosition.SCROLL, isTransparent=True)
        self.addSubInterface(self.tutorial_page, FIC.EDUCATION, "使用教程",
                             NavigationItemPosition.SCROLL, parent=self._help_group, isTransparent=True)
        self.addSubInterface(self.version_page, FIC.INFO, "版本信息",
                             NavigationItemPosition.SCROLL, parent=self._help_group, isTransparent=True)

        # 底部 - 更新通知按钮
        ni.addSeparator()
        self._update_nav_btn = NavigationPushButton(FIC.INFO, f"{APP_NAME}  {VERSION}", False)
        self._update_nav_btn.setFixedHeight(36)
        self._update_nav_btn.clicked.connect(lambda: self._trigger_update())
        ni.addWidget("updateBtn", self._update_nav_btn, lambda: None, NavigationItemPosition.BOTTOM)
        self._update_nav_btn.setEnabled(False)

        # 更新检查
        self._update_check_done.connect(self._on_update_check_result)
        self._manual_check_done.connect(self._on_manual_check_result)
        self.log_page.add_log(f"🔍 正在检查更新 (源: {self.settings.get('update_source', 'auto')})...")
        QTimer.singleShot(2000, self._check_update_startup)

        # 启动定时任务引擎
        self._start_task_scheduler()

    def _start_task_scheduler(self):
        """启动定时任务调度器（检测锁文件，避免与独立调度器冲突）"""
        # 检查互斥锁文件
        if os.path.exists(SCHEDULER_LOCK):
            try:
                with open(SCHEDULER_LOCK, "r") as f:
                    pid = f.read().strip()
            except:
                pid = "?"
            self.log_page.add_log(f"📋 检测到独立调度器 (PID: {pid})，跳过内置调度器")
            return

        settings = load_settings()
        webhook = settings.get("feishu_webhook", "")
        secret = settings.get("feishu_secret", "")
        scheduler = TaskScheduler()
        scheduler.set_credentials(webhook, secret)
        scheduler.set_callbacks(
            on_log=lambda msg: self.log_page.add_log(f"📋 {msg}"),
        )
        scheduler.start()
        # 加载已有任务
        tasks = load_tasks()
        if tasks:
            self.log_page.add_log(f"📋 定时任务引擎已启动，已加载 {len(tasks)} 个任务")
        else:
            self.log_page.add_log("📋 定时任务引擎已启动，暂无任务")

    def _check_update_startup(self):
        if not self.settings.get("auto_update", True):
            return
        source = self.settings.get("update_source", "auto")
        sources_map = {"auto": ["github", "nas"], "github": ["github"], "nas": ["nas"]}
        sources = sources_map.get(source, ["github", "nas"])

        def _check():
            try:
                info = UpdateChecker.check(sources)
                self._update_check_done.emit(info)
            except Exception as e:
                self._update_check_done.emit(None)

        threading.Thread(target=_check, daemon=True).start()

    def _on_update_check_result(self, info, show_dialog=True):
        if info and info.version and info.download_url:
            self.log_page.add_log(f"🔔 发现新版本: {info.version} (当前: {VERSION})")
            self._pending_update_info = info
            self.settings_page.show_update_badge(info)
            self._update_nav_btn.setText(f"🔔 新版本 {info.version}")
            self._update_nav_btn.setIcon(FIC.UPDATE)
            self._update_nav_btn.setEnabled(True)
            if show_dialog:
                self._show_update_dialog(info)
        elif info and info.version:
            src = info.source.upper()
            self.log_page.add_log(f"ℹ️ {src} 远程版本: {info.version} (当前: {VERSION})")
        elif info and info.note:
            self.log_page.add_log(f"📋 检查完成: {info.note}")
        else:
            src_label = {"github": "GitHub", "nas": "NAS", "auto": "GitHub/NAS"}.get(
                self.settings.get("update_source", "auto"), "更新源")
            self.log_page.add_log(f"✅ 检查更新完成: 当前 {VERSION} 已是最新版本 ({src_label})")

    def _show_update_dialog(self, info):
        from PyQt5.QtWidgets import QMessageBox, QProgressDialog
        ver_info = f"当前版本: {VERSION}\n发现新版本: {info.version}\n更新源: {info.source.upper()}"
        if info.note:
            ver_info += f"\n\n更新说明:\n{info.note}"
        reply = QMessageBox.question(
            self, "发现新版本", ver_info + "\n\n是否立即更新?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if reply != QMessageBox.Yes:
            return

        self._update_progress = QProgressDialog("正在下载更新...", "取消", 0, 100, self)
        self._update_progress.setWindowTitle("更新中")
        self._update_progress.setWindowModality(Qt.WindowModal)
        self._update_progress.setMinimumDuration(0)
        self._update_progress.setValue(0)
        self._update_progress.show()

        def _on_progress(pct):
            """进度回调 - 通过信号线程安全更新 UI"""
            self._update_signal.emit(int(pct * 100))

        def _do_update():
            """后台执行更新"""
            try:
                ok, msg = apply_update(info.download_url, info.source, _on_progress)
                QTimer.singleShot(0, lambda: _on_done(ok, msg))
            except Exception as e:
                QTimer.singleShot(0, lambda: _on_done(False, str(e)))

        def _on_done(ok, msg):
            if self._update_progress:
                self._update_progress.close()
                self._update_progress = None
            if ok:
                QMessageBox.information(self, "更新成功", "新版本已下载完成，应用即将重启...")
                from PyQt5.QtWidgets import QApplication
                QApplication.quit()
            else:
                QMessageBox.critical(self, "更新失败", msg)

        threading.Thread(target=_do_update, daemon=True).start()

    def _on_update_progress(self, value: int):
        """主线程更新进度条"""
        if self._update_progress:
            self._update_progress.setValue(value)

    def _trigger_update(self):
        if self._pending_update_info:
            self._show_update_dialog(self._pending_update_info)

    def _on_manual_check_result(self, result):
        info, elapsed = result
        self.log_page.add_log(f"📋 [调试] 手动检查完成, 耗时 {elapsed:.1f}秒")
        if info and info.version and info.download_url:
            self.log_page.add_log(f"💡 有新版本 {info.version}，点击导航底部「🔔 新版本」或设置页标签进行更新")
            self._pending_update_info = info
            self.settings_page.show_update_badge(info)
            self._update_nav_btn.setText(f"🔔 新版本 {info.version}")
            self._update_nav_btn.setIcon(FIC.UPDATE)
            self._update_nav_btn.setEnabled(True)
        elif info and info.version:
            src = info.source.upper()
            self.log_page.add_log(f"ℹ️ {src} 远程版本: {info.version} (当前: {VERSION})")
        elif info and info.note:
            self.log_page.add_log(f"📋 检查完成: {info.note}")
        else:
            src_label = {"github": "GitHub", "nas": "NAS", "auto": "GitHub/NAS"}.get(
                self.settings.get("update_source", "auto"), "更新源")
            self.log_page.add_log(f"✅ 检查完成: 当前 {VERSION} 已是最新版本 ({src_label})")
        self.settings_page.check_update_btn.setEnabled(True)
        self.settings_page.check_update_btn.setText("检查更新")


# ========== 首页 - 仪表盘 ==========
class HomePage(ScrollArea):
    def __init__(self, parent: MainWindow):
        super().__init__()
        self.main = parent
        self.setObjectName("homePage")
        self._setup_ui()

        # 定时刷新 pinned 任务状态（每 5 秒）
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_pinned_cards)
        self._refresh_timer.start(5000)

    def _setup_ui(self):
        self._widget = QWidget()
        self._widget.setStyleSheet("background:transparent;")
        self._layout = QVBoxLayout(self._widget)
        self._layout.setSpacing(16)
        self._layout.setContentsMargins(32, 24, 32, 24)

        # 标题
        self._layout.addWidget(TitleLabel(f"欢迎使用 {APP_NAME}"))
        self._layout.addWidget(CaptionLabel(
            f"版本 {VERSION} | 开发人: {DEVELOPER} | 电话: {PHONE}"
        ))
        self._layout.addSpacing(4)

        # ===== 快捷入口区域 =====
        self._layout.addWidget(StrongBodyLabel("快捷入口"))
        shortcuts_row = QHBoxLayout()
        shortcuts_row.setSpacing(12)

        shortcuts = [
            ("📋 任务管理", "创建和管理定时任务", "task_manager_page", FIC.DEVELOPER_TOOLS),
            ("📊 任务监控", "查看运行状态和统计", "task_monitor_page", FIC.ALBUM),
            ("📁 文件列表", "查看任务日志文件", "task_file_list_page", FIC.DOCUMENT),
            ("📜 日志", "系统运行日志", "log_page", FIC.LIBRARY),
        ]
        for title, desc, attr, icon in shortcuts:
            card = SimpleCardWidget()
            card.setBorderRadius(12)
            card.setCursor(Qt.PointingHandCursor)
            cl = QVBoxLayout(card)
            cl.setContentsMargins(20, 16, 20, 16)
            cl.addWidget(StrongBodyLabel(title))
            cl.addWidget(CaptionLabel(desc))
            # 点击跳转
            card.mousePressEvent = lambda e, a=attr: self.main.switchTo(getattr(self.main, a))
            shortcuts_row.addWidget(card)
        self._layout.addLayout(shortcuts_row)

        # ===== 全局任务统计 =====
        self._stats_card = SimpleCardWidget()
        self._stats_card.setBorderRadius(12)
        stats_row = QHBoxLayout(self._stats_card)
        stats_row.setContentsMargins(24, 16, 24, 16)

        self._total_label = StrongBodyLabel("总任务: 0")
        stats_row.addWidget(self._total_label)
        stats_row.addSpacing(20)
        self._enabled_label = BodyLabel("启用: 0")
        self._enabled_label.setStyleSheet("color:#4CAF50;")
        stats_row.addWidget(self._enabled_label)
        stats_row.addSpacing(20)
        self._success_label = BodyLabel("累计成功: 0")
        self._success_label.setStyleSheet("color:#2196F3;")
        stats_row.addWidget(self._success_label)
        stats_row.addSpacing(20)
        self._fail_label = BodyLabel("累计失败: 0")
        self._fail_label.setStyleSheet("color:#F44336;")
        stats_row.addWidget(self._fail_label)
        stats_row.addSpacing(20)
        self._rate_label = BodyLabel("成功率: -")
        self._rate_label.setStyleSheet("font-weight:bold;")
        stats_row.addWidget(self._rate_label)
        stats_row.addStretch()
        self._layout.addWidget(self._stats_card)

        # ===== 首页 Pinned 任务监控区域 =====
        self._layout.addWidget(StrongBodyLabel("关注的定时任务"))
        self._pinned_container = QVBoxLayout()
        self._pinned_container.setSpacing(8)
        self._layout.addLayout(self._pinned_container)
        self._pinned_placeholder = BodyLabel("暂无关注的任务，在「任务管理」页面可将任务添加到首页")
        self._pinned_placeholder.setStyleSheet("color:#888;padding:8px 0;")
        self._layout.addWidget(self._pinned_placeholder)

        self._layout.addStretch()
        self.setWidget(self._widget)
        self.setWidgetResizable(True)

        # 首次刷新
        self._refresh_pinned_cards()
        self._refresh_stats()

    def _refresh_pinned_cards(self):
        """刷新 pinned 任务状态卡片"""
        from task_engine import load_tasks
        tasks = load_tasks()
        settings = load_settings()
        pinned_ids = settings.get("pinned_tasks", [])
        pinned_tasks = [t for t in tasks if t["id"] in pinned_ids]

        # 清空旧卡片
        while self._pinned_container.count():
            item = self._pinned_container.takeAt(0)
            if item is None:
                continue
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

        if not pinned_tasks:
            self._pinned_placeholder.setVisible(True)
            self._refresh_stats()
            return
        self._pinned_placeholder.setVisible(False)

        for task in pinned_tasks:
            stats = task.get("stats", {})
            s_total = stats.get("total_runs", 0)
            s_success = stats.get("success_count", 0)
            s_fail = stats.get("fail_count", 0)
            last_run = stats.get("last_run_time", "")
            last_status = stats.get("last_status", "")
            last_dur = stats.get("last_duration", 0)

            card = SimpleCardWidget()
            card.setBorderRadius(10)
            cl = QHBoxLayout(card)
            cl.setContentsMargins(20, 12, 20, 12)

            # 名称 + 状态
            vbox = QVBoxLayout()
            vbox.setSpacing(2)
            name_label = StrongBodyLabel(task.get("name", "未命名"))
            vbox.addWidget(name_label)
            if last_status == "success":
                status_text = "✅ 最近执行成功"
                color = "#4CAF50"
            elif last_status == "fail":
                status_text = "❌ 最近执行失败"
                color = "#F44336"
            elif last_run:
                status_text = "⏳ 等待执行"
                color = "#2196F3"
            else:
                status_text = "⏹️ 尚未执行"
                color = "#9E9E9E"
            status_label = BodyLabel(status_text)
            status_label.setStyleSheet(f"color:{color};")
            vbox.addWidget(status_label)
            cl.addLayout(vbox, 1)

            # 统计
            stats_text = f"总 {s_total} 次 | ✅ {s_success} | ❌ {s_fail}"
            if last_dur:
                stats_text += f" | 最近耗时 {last_dur:.1f}s"
            cl.addWidget(BodyLabel(stats_text))

            # 跳转按钮
            if last_run:
                cl.addWidget(BodyLabel(last_run))
            btn = PrimaryPushButton(FIC.ALBUM, "详情")
            btn.setFixedWidth(80)
            tid = task["id"]
            btn.clicked.connect(lambda checked, t=tid: self.main.switchTo(self.main.task_monitor_page))
            cl.addWidget(btn)

        # 同时刷新统计
        self._refresh_stats()

    def _refresh_stats(self):
        """刷新全局统计"""
        from task_engine import load_tasks
        tasks = load_tasks()
        total = len(tasks)
        enabled = sum(1 for t in tasks if t.get("enabled", True))
        s_total = sum(t.get("stats", {}).get("success_count", 0) for t in tasks)
        f_total = sum(t.get("stats", {}).get("fail_count", 0) for t in tasks)
        rate = (s_total / (s_total + f_total) * 100) if (s_total + f_total) > 0 else None

        self._total_label.setText(f"总任务: {total}")
        self._enabled_label.setText(f"启用: {enabled}")
        self._success_label.setText(f"累计成功: {s_total}")
        self._fail_label.setText(f"累计失败: {f_total}")
        if rate is not None:
            color = "#4CAF50" if rate >= 80 else "#FF9800" if rate >= 50 else "#F44336"
            self._rate_label.setText(f"成功率: {rate:.1f}%")
            self._rate_label.setStyleSheet(f"color:{color};font-weight:bold;")
        else:
            self._rate_label.setText("成功率: -")
            self._rate_label.setStyleSheet("font-weight:bold;")


# ========== 日志 ==========
class LogPage(ScrollArea):
    def __init__(self, parent: MainWindow):
        super().__init__(); self.main = parent; self.setObjectName("logPage"); self._setup_ui()
    def _setup_ui(self):
        widget = QWidget(); widget.setStyleSheet("background:transparent;"); layout = QVBoxLayout(widget); layout.setSpacing(12); layout.setContentsMargins(32, 24, 32, 24)
        layout.addWidget(TitleLabel("日志")); layout.addSpacing(4)
        self.log_file = os.path.join(LOG_DIR, "app.log")
        os.makedirs(LOG_DIR, exist_ok=True)
        card = SimpleCardWidget(); card.setBorderRadius(12)
        cl = QVBoxLayout(card); cl.setContentsMargins(20, 14, 20, 14)
        self.log_text = BodyLabel("暂无日志"); self.log_text.setWordWrap(True); self.log_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        cl.addWidget(self.log_text); layout.addWidget(card); layout.addStretch()
        self.setWidget(widget); self.setWidgetResizable(True)
    def add_log(self, msg):
        t = self.log_text.text()
        if t == "暂无日志": t = ""
        ts = time.strftime("%H:%M:%S")
        lines = t.split('\n'); lines.append(f"[{ts}] {msg}")
        if len(lines) > 200: lines = lines[-200:]
        self.log_text.setText('\n'.join(lines))
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())
        try:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")
            with open(self.log_file, "r", encoding="utf-8") as f:
                all_lines = f.readlines()
            if len(all_lines) > 1000:
                with open(self.log_file, "w", encoding="utf-8") as f:
                    f.writelines(all_lines[-1000:])
        except:
            pass


# ========== 设置 ==========
class SettingsPage(ScrollArea):
    def __init__(self, parent: MainWindow):
        super().__init__(); self.main = parent; self.setObjectName("settingsPage"); self._setup_ui()
    def _setup_ui(self):
        widget = QWidget(); widget.setStyleSheet("background:transparent;"); layout = QVBoxLayout(widget); layout.setSpacing(12); layout.setContentsMargins(32, 24, 32, 24)
        layout.addWidget(TitleLabel("设置")); layout.addSpacing(4)

        # 外观
        card_theme = SimpleCardWidget(); card_theme.setBorderRadius(12)
        ct = QVBoxLayout(card_theme); ct.setContentsMargins(24, 16, 24, 16)
        ct.addWidget(StrongBodyLabel("外观"))
        tr = QHBoxLayout(); tr.addWidget(BodyLabel("深色模式"))
        self.theme_switch = SwitchButton()
        self.theme_switch.setChecked(self.main.settings.get("theme", "light") == "dark")
        self.theme_switch.checkedChanged.connect(self._on_theme)
        tr.addWidget(self.theme_switch); tr.addStretch(); ct.addLayout(tr)
        layout.addWidget(card_theme)

        # 更新设置
        card_upd = SimpleCardWidget(); card_upd.setBorderRadius(12)
        cu = QVBoxLayout(card_upd); cu.setContentsMargins(24, 16, 24, 16)
        cu.addWidget(StrongBodyLabel("自动更新"))
        ur1 = QHBoxLayout(); ur1.addWidget(BodyLabel("启动时检查新版本:"))
        self.auto_update_switch = SwitchButton()
        self.auto_update_switch.setChecked(self.main.settings.get("auto_update", True))
        ur1.addWidget(self.auto_update_switch); ur1.addStretch(); cu.addLayout(ur1)
        ur2 = QHBoxLayout(); ur2.addWidget(BodyLabel("更新源:"))
        self.update_source_combo = ComboBox()
        self.update_source_combo.addItems(["自动（GitHub + NAS）", "GitHub", "NAS"])
        src = self.main.settings.get("update_source", "auto")
        idx = {"auto": 0, "github": 1, "nas": 2}.get(src, 0)
        self.update_source_combo.setCurrentIndex(idx)
        ur2.addWidget(self.update_source_combo, 1); cu.addLayout(ur2)
        btn_save_upd = PrimaryPushButton("保存"); btn_save_upd.clicked.connect(self._save_update_settings)
        cu.addWidget(btn_save_upd)
        ur3 = QHBoxLayout()
        self.check_update_btn = PushButton("检查更新")
        self.check_update_btn.clicked.connect(self._on_manual_check_update)
        ur3.addStretch(); ur3.addWidget(self.check_update_btn)
        cu.addLayout(ur3)
        layout.addWidget(card_upd)

        # 错误报告
        card_err = SimpleCardWidget(); card_err.setBorderRadius(12)
        ce = QVBoxLayout(card_err); ce.setContentsMargins(24, 16, 24, 16)
        ce.addWidget(StrongBodyLabel("错误报告"))
        er1 = QHBoxLayout(); er1.addWidget(BodyLabel("错误时自动发送报告:"))
        self.err_report_switch = SwitchButton()
        self.err_report_switch.setChecked(self.main.settings.get("err_report", False))
        er1.addWidget(self.err_report_switch); er1.addStretch(); ce.addLayout(er1)
        er2 = QHBoxLayout(); er2.addWidget(BodyLabel("收件邮箱:"))
        self.err_email_edit = LineEdit()
        self.err_email_edit.setText(self.main.settings.get("err_email", "2787326121@qq.com"))
        self.err_email_edit.setPlaceholderText("receipt@example.com")
        er2.addWidget(self.err_email_edit, 1)
        btn_save_err = PrimaryPushButton("保存"); btn_save_err.clicked.connect(self._save_err_report)
        er2.addWidget(btn_save_err); ce.addLayout(er2)
        layout.addWidget(card_err)

        # 应用信息
        card1 = SimpleCardWidget(); card1.setBorderRadius(12)
        c1 = QVBoxLayout(card1); c1.setContentsMargins(24, 16, 24, 16)
        c1.addWidget(StrongBodyLabel("应用信息"))
        for k,v in [("应用名称", APP_NAME),("开发人", DEVELOPER),("联系电话", PHONE)]:
            r = QHBoxLayout(); r.addWidget(BodyLabel(f"{k}:")); lbl = BodyLabel(v); lbl.setStyleSheet("color:#666;"); r.addWidget(lbl); r.addStretch(); c1.addLayout(r)
        r_ver = QHBoxLayout()
        r_ver.addWidget(BodyLabel("版本:"))
        self._ver_label = BodyLabel(VERSION); self._ver_label.setStyleSheet("color:#666;"); r_ver.addWidget(self._ver_label); r_ver.addStretch()
        self._update_badge = BodyLabel("🔔 有新版本")
        self._update_badge.setStyleSheet("color:#E65100;font-weight:bold;padding:2px 8px;border-radius:4px;background:#FFF3E0;")
        self._update_badge.mousePressEvent = lambda e: self.main._show_update_dialog(self.main._pending_update_info)
        self._update_badge.setCursor(Qt.PointingHandCursor)
        self._update_badge.setVisible(False)
        r_ver.addWidget(self._update_badge)
        c1.addLayout(r_ver)
        layout.addWidget(card1)

        # 关于
        card3 = SimpleCardWidget(); card3.setBorderRadius(12)
        c3 = QVBoxLayout(card3); c3.setContentsMargins(24, 16, 24, 16)
        c3.addWidget(StrongBodyLabel("关于"))
        c3.addWidget(BodyLabel(f"{APP_NAME} {VERSION}"))
        l = BodyLabel(f"开发人: {DEVELOPER} | 联系电话: {PHONE}"); l.setStyleSheet("color:#888;"); c3.addWidget(l)
        layout.addWidget(card3); layout.addStretch(); self.setWidget(widget); self.setWidgetResizable(True)

    def _on_theme(self, is_dark):
        setTheme(Theme.DARK if is_dark else Theme.LIGHT)
        self.main.settings["theme"] = "dark" if is_dark else "light"
        save_settings(self.main.settings)
        # 强制刷新导航和所有页面样式
        self.main.navigationInterface.widget().update()
        for p in [self.main.home_page, self.main.log_page, self.main.task_manager_page,
                  self.main.task_monitor_page, self.main.task_file_list_page,
                  self.main.bot_accounts_page, self.main.chat_config_page,
                  self.main.user_config_page]:
            p.update()

    def show_update_badge(self, info):
        self._ver_label.setText(VERSION)
        self._update_badge.setText(f"🔔 {info.version}")
        self._update_badge.setVisible(True)

    def _on_manual_check_update(self):
        self.main.log_page.add_log("🔍 手动检查更新中...")
        self.check_update_btn.setEnabled(False)
        self.check_update_btn.setText("检查中...")
        threading.Thread(target=self._do_manual_check_thread, daemon=True).start()

    def _do_manual_check_thread(self):
        from updater import UpdateChecker
        source = self.main.settings.get("update_source", "auto")
        sources_map = {"auto": ["github", "nas"], "github": ["github"], "nas": ["nas"]}
        sources = sources_map.get(source, ["github", "nas"])
        import time as _t; _t0 = _t.time()
        try:
            info = UpdateChecker.check(sources)
        except Exception as e:
            info = None
        _elapsed = _t.time() - _t0
        self.main._manual_check_done.emit((info, _elapsed))

    def _save_update_settings(self):
        idx = self.update_source_combo.currentIndex()
        src_map = {0: "auto", 1: "github", 2: "nas"}
        self.main.settings["auto_update"] = self.auto_update_switch.isChecked()
        self.main.settings["update_source"] = src_map.get(idx, "auto")
        save_settings(self.main.settings)
        InfoBar.success("已保存", "更新配置已保存", orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self)

    def _save_err_report(self):
        self.main.settings["err_report"] = self.err_report_switch.isChecked()
        self.main.settings["err_email"] = self.err_email_edit.text().strip()
        save_settings(self.main.settings)
        InfoBar.success("已保存", "错误报告配置已保存", orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self)


# ========== 邮箱反馈 ==========
class EmailPage(ScrollArea):
    def __init__(self, parent: MainWindow):
        super().__init__(); self.main = parent; self.setObjectName("emailPage"); self._setup_ui()
    def _setup_ui(self):
        widget = QWidget(); widget.setStyleSheet("background:transparent;"); layout = QVBoxLayout(widget); layout.setSpacing(12); layout.setContentsMargins(32, 24, 32, 24)
        layout.addWidget(TitleLabel("邮箱反馈")); layout.addSpacing(4)
        card = SimpleCardWidget(); card.setBorderRadius(12)
        cl = QVBoxLayout(card); cl.setContentsMargins(24, 16, 24, 16)
        cl.addWidget(StrongBodyLabel("发送邮件反馈"))
        r1 = QHBoxLayout(); r1.addWidget(BodyLabel("收件人:"))
        self.to_edit = LineEdit(); self.to_edit.setPlaceholderText("收件人邮箱"); self.to_edit.setText("2787326121@qq.com"); r1.addWidget(self.to_edit, 1); cl.addLayout(r1)
        r2 = QHBoxLayout(); r2.addWidget(BodyLabel("主题:"))
        self.subject_edit = LineEdit(); self.subject_edit.setPlaceholderText("反馈主题"); r2.addWidget(self.subject_edit, 1); cl.addLayout(r2)
        cl.addWidget(BodyLabel("内容:"))
        self.body_edit = TextEdit(); self.body_edit.setPlaceholderText("请描述您的问题或建议..."); self.body_edit.setMinimumHeight(130); cl.addWidget(self.body_edit)
        af = QHBoxLayout()
        self.attach_btn = PushButton(FIC.ADD, "添加附件")
        self.attach_btn.clicked.connect(self._browse_attachment)
        af.addWidget(self.attach_btn)
        self.attach_label = BodyLabel(""); af.addWidget(self.attach_label, 1); cl.addLayout(af)
        br = QHBoxLayout()
        self.btn_send = PrimaryPushButton(FIC.SEND, "发送反馈"); self.btn_send.clicked.connect(self.send); br.addWidget(self.btn_send); br.addStretch(); cl.addLayout(br)
        layout.addWidget(card)
        ic = SimpleCardWidget(); ic.setBorderRadius(12)
        il = QVBoxLayout(ic); il.setContentsMargins(24, 16, 24, 16)
        il.addWidget(StrongBodyLabel("邮箱配置"))
        il.addWidget(BodyLabel("服务器: smtp.qq.com (SSL: 465)"))
        il.addWidget(BodyLabel("发件人: 2787326121@qq.com"))
        il.addWidget(BodyLabel("授权码: nfjrsfsqiorkdega"))
        layout.addWidget(ic); layout.addStretch(); self.setWidget(widget); self.setWidgetResizable(True)
        self._attach_files = []
    def _browse_attachment(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "选择附件", "", "所有文件 (*.*)")
        if paths:
            self._attach_files = paths
            names = "; ".join(os.path.basename(p) for p in paths)
            self.attach_label.setText(f"已选: {names}")
            self.attach_label.setStyleSheet("color:#4CAF50;")
    def send(self):
        to = self.to_edit.text().strip(); sub = self.subject_edit.text().strip(); body = self.body_edit.toPlainText().strip()
        if not to or not body:
            InfoBar.warning("提示", "请填写收件人和内容", orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self); return
        self.btn_send.setEnabled(False); self.btn_send.setText("发送中...")

        self._email_worker = EmailWorker(to, sub, body, self._attach_files)
        self._email_worker.log_signal.connect(lambda m: self.main.log_page.add_log(m))
        self._email_worker.done.connect(self._on_email_done)
        self._email_worker.start()

    def _on_email_done(self, success, msg):
        self.btn_send.setEnabled(True); self.btn_send.setText("发送反馈")
        if success:
            InfoBar.success("成功", msg, orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self)
            self.body_edit.clear()
        else:
            InfoBar.error("发送失败", msg, orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self)


# ========== 使用教程 ==========
class TutorialPage(ScrollArea):
    def __init__(self, parent: MainWindow):
        super().__init__()
        self.main = parent
        self.setObjectName("tutorialPage")
        self._setup_ui()

    def _setup_ui(self):
        widget = QWidget()
        widget.setStyleSheet("background:transparent;")
        layout = QVBoxLayout(widget)
        layout.setSpacing(14)
        layout.setContentsMargins(32, 24, 32, 24)

        layout.addWidget(TitleLabel("使用教程"))
        layout.addWidget(CaptionLabel("定时任务系统 + Cron 表达式指南"))
        layout.addSpacing(4)

        # ===== 一、快速入门 =====
        c1 = SimpleCardWidget(); c1.setBorderRadius(12)
        l1 = QVBoxLayout(c1); l1.setContentsMargins(24, 20, 24, 20)
        l1.addWidget(StrongBodyLabel("📌 一、快速入门"))
        l1.addWidget(BodyLabel("1. 进入「任务管理」页面，点击「新建任务」创建定时任务"))
        l1.addWidget(BodyLabel("2. 填写任务名称、消息内容（发送到飞群的消息）"))
        l1.addWidget(BodyLabel("3. 选择调度方式：「间隔执行」或「Cron 表达式」"))
        l1.addWidget(BodyLabel("4. 如需 @ 指定人员，填写用户的 user_id（飞书账号ID，多个用逗号分隔）"))
        l1.addWidget(BodyLabel("5. 保存后任务自动启用，调度器后台按计划执行"))
        l1.addSpacing(8)
        l1.addWidget(BodyLabel("💡 提示：在「飞书配置」中可修改 Webhook 地址和签名密钥"))
        l1.addWidget(BodyLabel("💡 提示：在「任务管理」中点击📌可将任务添加到首页监控"))
        layout.addWidget(c1)

        # ===== 二、调度方式说明 =====
        c2 = SimpleCardWidget(); c2.setBorderRadius(12)
        l2 = QVBoxLayout(c2); l2.setContentsMargins(24, 20, 24, 20)
        l2.addWidget(StrongBodyLabel("⏱️ 二、调度方式选择"))

        l2.addWidget(StrongBodyLabel("方式1：间隔执行（推荐简单场景）"))
        l2.addWidget(BodyLabel("  • 每 N 秒/分钟/小时执行一次"))
        l2.addWidget(BodyLabel("  • 适用：固定周期任务（如每 24 小时发送一次提醒）"))
        l2.addWidget(BodyLabel("  • 示例：每 24 小时 → 选择「间隔执行」→ 输入「24」→ 选择「小时」"))

        l2.addSpacing(8)
        l2.addWidget(StrongBodyLabel("方式2：Cron 表达式（推荐精确时间场景）"))
        l2.addWidget(BodyLabel("  • 精确到分钟，格式：分 时 日 月 周"))
        l2.addWidget(BodyLabel("  • 适用：需要在特定时刻执行（如每天上午 9:00）"))
        layout.addWidget(c2)

        # ===== 三、Cron 表达式详解 =====
        c3 = SimpleCardWidget(); c3.setBorderRadius(12)
        l3 = QVBoxLayout(c3); l3.setContentsMargins(24, 20, 24, 20)
        l3.addWidget(StrongBodyLabel("🔧 三、Cron 表达式详解"))

        l3.addWidget(BodyLabel("格式："))
        code1 = BodyLabel("    分  时  日  月  周")
        code1.setStyleSheet("font-family:monospace;background:#f5f5f5;padding:4px 8px;border-radius:4px;")
        l3.addWidget(code1)

        l3.addWidget(BodyLabel("每个字段的取值范围："))
        l3.addWidget(BodyLabel("  • 分（0-59）：第几分钟执行"))
        l3.addWidget(BodyLabel("  • 时（0-23）：第几小时执行"))
        l3.addWidget(BodyLabel("  • 日（1-31）：第几天执行"))
        l3.addWidget(BodyLabel("  • 月（1-12）：第几月执行"))
        l3.addWidget(BodyLabel("  • 周（0-6）：星期几执行（0=周日, 1=周一...6=周六）"))
        l3.addWidget(BodyLabel("  • * 号表示「任意/每」，即不限制"))

        l3.addSpacing(10)
        l3.addWidget(StrongBodyLabel("常用 Cron 示例："))

        examples = [
            ("0 9 * * *", "每天 09:00 执行一次"),
            ("0 9,18 * * *", "每天 09:00 和 18:00 各执行一次"),
            ("30 8 * * 1-5", "工作日（周一到周五）08:30 执行"),
            ("0 0 * * *", "每天午夜 00:00 执行"),
            ("*/15 * * * *", "每 15 分钟执行一次"),
            ("0 3 * * 0", "每周日凌晨 03:00 执行"),
            ("30 23 * * 6", "每周六 23:30 执行"),
            ("0 2 1 * *", "每月 1 号 02:00 执行"),
        ]
        for expr, desc in examples:
            row = QHBoxLayout()
            code = BodyLabel(f"  {expr}")
            code.setStyleSheet("font-family:monospace;background:#f0f4ff;padding:2px 8px;border-radius:4px;color:#0078D4;")
            row.addWidget(code)
            row.addWidget(BodyLabel(f"  → {desc}"))
            row.addStretch()
            l3.addLayout(row)

        l3.addSpacing(8)
        note = BodyLabel("⚠️ 注意：当前版本仅支持 * 和具体数字，暂不支持 */n 或 1-5 范围表达式")
        note.setStyleSheet("color:#E65100;")
        l3.addWidget(note)
        layout.addWidget(c3)

        # ===== 四、飞书机器人配置 =====
        c4 = SimpleCardWidget(); c4.setBorderRadius(12)
        l4 = QVBoxLayout(c4); l4.setContentsMargins(24, 20, 24, 20)
        l4.addWidget(StrongBodyLabel("🤖 四、飞书机器人配置指南"))

        l4.addWidget(BodyLabel("1. 打开「任务管理」页面，点击顶部的「飞书配置」按钮"))
        l4.addWidget(BodyLabel("2. Webhook 地址：从飞书群机器人设置中复制"))
        l4.addWidget(BodyLabel("3. 签名校验 Secret：从飞书机器人安全设置中复制"))
        l4.addWidget(BodyLabel("4. 点击「确定」保存配置"))

        l4.addSpacing(8)
        l4.addWidget(BodyLabel("💡 如何获取 Webhook 和 Secret？"))
        l4.addWidget(BodyLabel("  1. 在飞书群中点击「设置」→「群机器人」→「添加机器人」"))
        l4.addWidget(BodyLabel("  2. 选择「自定义机器人」，设置名称和头像"))
        l4.addWidget(BodyLabel("  3. 安全设置中勾选「签名校验」，将 Secret 复制到应用中"))
        l4.addWidget(BodyLabel("  4. 复制 Webhook 地址到应用中"))
        l4.addWidget(BodyLabel("  参考文档：https://open.feishu.cn/document/client-docs/bot-v3/add-custom-bot"))
        l4.addSpacing(8)
        l4.addWidget(BodyLabel("⚠️ 创建任务时如果未单独配置 Webhook，将使用全局默认配置"))
        layout.addWidget(c4)

        # ===== 五、任务监控 =====
        c5 = SimpleCardWidget(); c5.setBorderRadius(12)
        l5 = QVBoxLayout(c5); l5.setContentsMargins(24, 20, 24, 20)
        l5.addWidget(StrongBodyLabel("📊 五、任务监控说明"))
        l5.addWidget(BodyLabel("• 「任务监控」页面：查看所有任务的详细运行状态"))
        l5.addWidget(BodyLabel("• 「首页」快捷区：快速跳转到各功能页面"))
        l5.addWidget(BodyLabel("• 「首页」关注区：展示添加到首页的任务状态卡片"))
        l5.addWidget(BodyLabel("• 「文件列表」页面：查看每个任务的日志文件"))
        l5.addWidget(BodyLabel("• 「日志」页面：系统运行总日志，包含所有任务调度记录"))
        l5.addSpacing(8)
        l5.addWidget(BodyLabel("💡 在「任务管理」表格中点击📌按钮，可将任务添加到首页监控"))
        layout.addWidget(c5)

        layout.addStretch()
        self.setWidget(widget)
        self.setWidgetResizable(True)


# ========== 版本信息 ==========
class VersionPage(ScrollArea):
    def __init__(self, parent: MainWindow):
        super().__init__(); self.main = parent; self.setObjectName("versionPage"); self._setup_ui()
    def _setup_ui(self):
        widget = QWidget(); widget.setStyleSheet("background:transparent;"); layout = QVBoxLayout(widget); layout.setSpacing(12); layout.setContentsMargins(32, 24, 32, 24)
        layout.addWidget(TitleLabel("版本信息")); layout.addSpacing(4)
        card = SimpleCardWidget(); card.setBorderRadius(12)
        cl = QVBoxLayout(card); cl.setContentsMargins(24, 20, 24, 20)
        for k,v in [("应用", f"{APP_NAME} {VERSION}"),("开发人", DEVELOPER),("联系电话", PHONE)]:
            r = QHBoxLayout(); r.addWidget(BodyLabel(f"{k}:")); lbl = BodyLabel(v); lbl.setStyleSheet("color:#666;"); r.addWidget(lbl); r.addStretch(); cl.addLayout(r)
        layout.addWidget(card)
        card2 = SimpleCardWidget(); card2.setBorderRadius(12)
        c2 = QVBoxLayout(card2); c2.setContentsMargins(24, 20, 24, 20)
        c2.addWidget(StrongBodyLabel("版权信息"))
        c2.addWidget(BodyLabel(f"{APP_NAME} {VERSION}"))
        lbl = BodyLabel(f"© {DEVELOPER} | 电话: {PHONE}"); lbl.setStyleSheet("color:#888;"); c2.addWidget(lbl)
        layout.addWidget(card2); layout.addStretch(); self.setWidget(widget); self.setWidgetResizable(True)


# ========== 启动 ==========
if __name__ == "__main__":
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv); app.setFont(QFont("微软雅黑", 9))
    w = MainWindow(); w.show(); sys.exit(app.exec_())
