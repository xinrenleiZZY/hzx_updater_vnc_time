"""
HZX-采购数据管家 V10.0.1
主应用窗口 - PYQT5 + qfluentwidgets (Fluent Design 精致版)
"""
import sys, os, json, threading, shutil, time, email
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from PyQt5.QtCore import Qt, QTimer, pyqtSignal, QObject, QUrl, QThread
from PyQt5.QtGui import QFont, QDesktopServices
from PyQt5.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QVBoxLayout, QLabel, QWidget, QRadioButton, QButtonGroup

from qfluentwidgets import (
    FluentWindow, NavigationItemPosition, FluentIcon as FIC,
    SimpleCardWidget, PushButton, PrimaryPushButton, TransparentToolButton,
    LineEdit, TextEdit, InfoBar, InfoBarPosition, IndeterminateProgressRing,
    setTheme, Theme, ComboBox, BodyLabel, TitleLabel,
    CaptionLabel, StrongBodyLabel, SpinBox, ScrollArea,
    setThemeColor, SwitchButton, NavigationPushButton,
)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import APP_NAME, VERSION, DEVELOPER, PHONE, SOP_DOCS_DIR, SOP_LOG_DIR, FILE_LIST_PATH, load_settings, save_settings
from main_processing import run_processing
from updater import UpdateChecker, UpdateInfo, apply_update

# ========== 信号基类 ==========
class LogSignal(QObject):
    log_received = pyqtSignal(str)

# ========== 处理工作线程 ==========
class ProcessWorker(QThread):
    finished = pyqtSignal(bool, str)  # success, output_path
    log_signal = pyqtSignal(str)

    def __init__(self, source, output, year1, year2):
        super().__init__()
        self.source = source
        self.output = output
        self.year1 = year1
        self.year2 = year2

    def run(self):
        def log_cb(msg):
            self.log_signal.emit(msg)
        try:
            ok = run_processing(self.source, self.output, self.year1, self.year2,
                                enable_border=False, log=log_cb)
            self.finished.emit(ok, self.output)
        except Exception as e:
            import traceback
            self.log_signal.emit(f"❌ 异常: {e}\n{traceback.format_exc()}")
            self.finished.emit(False, self.output)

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

            # 添加附件（支持图片等任何文件）
            for fp in self.attachment_paths:
                if not os.path.exists(fp): continue
                with open(fp, "rb") as f:
                    part = MIMEBase("application", "octet-stream")
                    part.set_payload(f.read())
                    encoders.encode_base64(part)
                    fn = os.path.basename(fp)
                    part.add_header("Content-Disposition", f"attachment; filename=\"{fn}\"")
                    msg.attach(part)

            # 从 base_library.zip 加载标准库 smtplib，绕过 _MEI 的阴影文件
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
    _update_check_done = pyqtSignal(object)  # UpdateInfo or None
    _manual_check_done = pyqtSignal(object)  # 手动检查结果（线程安全）
    _pending_update_info = None

    def __init__(self):
        super().__init__()
        self.settings = load_settings()

        # 应用保存的主题
        is_dark = self.settings.get("theme", "light") == "dark"
        if is_dark:
            setTheme(Theme.DARK)
        else:
            setTheme(Theme.LIGHT)
        setThemeColor("#0078D4")

        # 设置右侧内容区背景色（修复深色模式白色背景问题）
        from PyQt5.QtGui import QColor
        self.setCustomBackgroundColor(
            QColor(243, 243, 243),   # 浅色模式背景
            QColor(28, 28, 28)       # 深色模式背景
        )

        self.setWindowTitle(f"{APP_NAME} {VERSION}")
        self.resize(1200, 800)
        os.makedirs(SOP_DOCS_DIR, exist_ok=True)
        os.makedirs(SOP_LOG_DIR, exist_ok=True)
        self.file_list = self.load_file_list()
        self.current_source_file = ""
        self.current_output_file = ""
        self.year1_val = self.settings.get("year1", 25)
        self.year2_val = self.settings.get("year2", 26)

        # 创建页面
        self.home_page = HomePage(self)
        self.sop_page = SOPPage(self)
        self.file_list_page = FileListPage(self)
        self.log_page = LogPage(self)
        self.settings_page = SettingsPage(self)
        self.email_page = EmailPage(self)
        self.tutorial_page = TutorialPage(self)
        self.version_page = VersionPage(self)

        # objectName
        self.home_page.setObjectName("home")
        self.sop_page.setObjectName("sopProcess")
        self.file_list_page.setObjectName("fileList")
        self.log_page.setObjectName("processLog")
        self.settings_page.setObjectName("settings")
        self.email_page.setObjectName("emailFeedback")
        self.tutorial_page.setObjectName("tutorial")
        self.version_page.setObjectName("versionInfo")

        # 所有页面容器设置透明背景，适配深色模式
        transparent_style = "QWidget{background:transparent;} QScrollArea{background:transparent;}"
        for page in [self.home_page, self.sop_page, self.file_list_page, self.log_page,
                     self.settings_page, self.email_page, self.tutorial_page, self.version_page]:
            page.setStyleSheet(transparent_style)
            if hasattr(page, 'viewport'):
                page.viewport().setStyleSheet("background:transparent;")

        ni = self.navigationInterface

        # ===== 首页（仪表盘）=====
        self.addSubInterface(self.home_page, FIC.HOME, "首页", isTransparent=True)

        # ===== 工具管理组（可展开，后续扩展）=====
        from PyQt5.QtWidgets import QFrame, QVBoxLayout
        self._tools_group = QFrame(); self._tools_group.setObjectName("toolsGroup"); self._tools_group.setStyleSheet("background:transparent;")
        gl = QVBoxLayout(self._tools_group)
        gl.addWidget(TitleLabel("工具管理")); gl.addWidget(BodyLabel("选择下方功能"))
        self.addSubInterface(self._tools_group, FIC.DEVELOPER_TOOLS, "工具管理", NavigationItemPosition.SCROLL, isTransparent=True)

        self.addSubInterface(self.sop_page, FIC.ALBUM, "月度数据对比SOP",
                             NavigationItemPosition.SCROLL, parent=self._tools_group, isTransparent=True)

        # ===== 主功能（一级导航）=====
        self.addSubInterface(self.file_list_page, FIC.DOCUMENT, "文件列表", NavigationItemPosition.SCROLL, isTransparent=True)
        self.addSubInterface(self.log_page, FIC.LIBRARY, "处理日志", NavigationItemPosition.SCROLL, isTransparent=True)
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
        self._update_nav_btn.setEnabled(False)  # 默认灰色，有更新才可点击

        # 延迟启动更新检查（等 UI 完全加载）
        self._update_check_done.connect(self._on_update_check_result)
        self._manual_check_done.connect(self._on_manual_check_result)
        # 先写一条日志证明 LogPage 工作
        self.log_page.add_log(f"🔍 正在检查更新 (源: {self.settings.get('update_source', 'auto')})...")
        QTimer.singleShot(2000, self._check_update_startup)

    def load_file_list(self):
        if os.path.exists(FILE_LIST_PATH):
            try: return json.load(open(FILE_LIST_PATH, 'r', encoding='utf-8'))
            except: pass
        return []

    def save_file_list(self):
        json.dump(self.file_list, open(FILE_LIST_PATH, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)

    def add_to_file_list(self, path):
        if path and path not in self.file_list:
            self.file_list.append(path); self.save_file_list()

    def _check_update_startup(self):
        """启动时检查更新（异步线程）"""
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

        import threading
        threading.Thread(target=_check, daemon=True).start()

    def _on_update_check_result(self, info, show_dialog=True):
        """主线程处理更新检查结果"""
        if info and info.version and info.download_url:
            self.log_page.add_log(f"🔔 发现新版本: {info.version} (当前: {VERSION})")
            self._pending_update_info = info
            self.settings_page.show_update_badge(info)
            # 更新导航底部按钮
            self._update_nav_btn.setText(f"🔔 新版本 {info.version}")
            self._update_nav_btn.setIcon(FIC.UPDATE)
            self._update_nav_btn.setEnabled(True)
            # 手动检查不弹窗，避免模态框挡住用户操作
            if show_dialog:
                self._show_update_dialog(info)
        elif info and info.version:
            # 有远程版本但无下载地址或无更新（同版本）
            src = info.source.upper()
            self.log_page.add_log(f"ℹ️ {src} 远程版本: {info.version} (当前: {VERSION})")
        elif info and info.note:
            # 有错误/状态提示
            self.log_page.add_log(f"📋 检查完成: {info.note}")
        else:
            src_label = {"github": "GitHub", "nas": "NAS", "auto": "GitHub/NAS"}.get(
                self.settings.get("update_source", "auto"), "更新源")
            self.log_page.add_log(f"✅ 检查更新完成: 当前 {VERSION} 已是最新版本 ({src_label})")

    def _show_update_dialog(self, info):
        """主线程弹更新窗"""
        from PyQt5.QtWidgets import QMessageBox, QProgressDialog
        from PyQt5.QtCore import Qt, QTimer
        ver_info = f"当前版本: {VERSION}\n发现新版本: {info.version}\n更新源: {info.source.upper()}"
        if info.note:
            ver_info += f"\n\n更新说明:\n{info.note}"
        reply = QMessageBox.question(
            self, "发现新版本", ver_info + "\n\n是否立即更新?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if reply != QMessageBox.Yes:
            return

        # 进度对话框
        progress = QProgressDialog("正在下载更新...", "取消", 0, 100, self)
        progress.setWindowTitle("更新中")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setValue(0)
        progress.show()

        def _on_progress(pct):
            """更新进度条（线程安全）"""
            QTimer.singleShot(0, lambda: progress.setValue(int(pct * 100)))

        def _do_update():
            """后台执行更新"""
            try:
                ok, msg = apply_update(info.download_url, info.source, _on_progress)
                QTimer.singleShot(0, lambda: _on_done(ok, msg))
            except Exception as e:
                QTimer.singleShot(0, lambda: _on_done(False, str(e)))

        def _on_done(ok, msg):
            progress.close()
            if ok:
                QMessageBox.information(self, "更新成功",
                    "新版本已下载完成，应用即将重启...")
                # 让 batch 脚本接管重启，直接退出
                from PyQt5.QtWidgets import QApplication
                QApplication.quit()
            else:
                QMessageBox.critical(self, "更新失败", msg)

        import threading
        threading.Thread(target=_do_update, daemon=True).start()

    def _trigger_update(self):
        """导航底部按钮点击：触发更新"""
        if self._pending_update_info:
            self._show_update_dialog(self._pending_update_info)

    def _on_manual_check_result(self, result):
        """主线程：处理手动检查结果（来自 SettingsPage）"""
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
        # 恢复设置页的按钮
        self.settings_page.check_update_btn.setEnabled(True)
        self.settings_page.check_update_btn.setText("检查更新")


# ========== 首页 - 仪表盘 ==========
class HomePage(ScrollArea):
    def __init__(self, parent: MainWindow):
        super().__init__(); self.main = parent; self.setObjectName("homePage"); self._setup_ui()
    def _setup_ui(self):
        widget = QWidget(); widget.setStyleSheet("background:transparent;"); layout = QVBoxLayout(widget); layout.setSpacing(16); layout.setContentsMargins(32, 24, 32, 24)
        layout.addWidget(TitleLabel(f"欢迎使用 {APP_NAME}"))
        layout.addWidget(CaptionLabel(f"版本 {VERSION} | 开发人: {DEVELOPER} | 电话: {PHONE}"))
        layout.addSpacing(8)

        # 核心数据概览卡片行
        row1 = QHBoxLayout(); row1.setSpacing(16)
        cards_data = [
            ("📂 已上传文件", str(len([f for f in self.main.file_list if os.path.exists(f)])) + " 个", FIC.DOCUMENT),
            ("📊 输出文件", str(len([f for f in os.listdir(SOP_DOCS_DIR) if f.endswith('.xlsx')])) + " 个" if os.path.exists(SOP_DOCS_DIR) else "0 个", FIC.LIBRARY),
            ("⚙️ 任务配置", "6 个处理任务", FIC.SETTING),
        ]
        for title, val, icon in cards_data:
            card = SimpleCardWidget(); card.setBorderRadius(12)
            cl = QVBoxLayout(card); cl.setContentsMargins(20, 16, 20, 16)
            cl.addWidget(StrongBodyLabel(title)); cl.addSpacing(4)
            v = TitleLabel(val); cl.addWidget(v); row1.addWidget(card)
        layout.addLayout(row1)

        # 快速跳转区块
        layout.addWidget(StrongBodyLabel("快速跳转"))
        row2 = QHBoxLayout(); row2.setSpacing(12)
        jumps = [
            ("🚀 月度数据对比SOP", "打开处理工具", "sopProcess", FIC.ALBUM),
            ("📄 文件列表", "查看上传和输出文件", "fileList", FIC.DOCUMENT),
            ("📋 处理日志", "查看处理记录", "processLog", FIC.LIBRARY),
            ("✉ 邮箱反馈", "反馈问题", "emailFeedback", FIC.MAIL),
        ]
        for title, desc, route, icon in jumps:
            card = SimpleCardWidget(); card.setBorderRadius(12)
            card.setCursor(Qt.PointingHandCursor)
            cl = QVBoxLayout(card); cl.setContentsMargins(20, 16, 20, 16)
            cl.addWidget(StrongBodyLabel(title)); cl.addWidget(CaptionLabel(desc))
            # 点击切换
            def make_handler(r=route):
                return lambda: self.main.switchTo(getattr(self.main, f"{r if r != 'sopProcess' else 'sop' if r == 'sopProcess' else r}_page" if r != 'sopProcess' else 'sop_page'))
            # 用widget名称映射
            route_map = {"sopProcess": "sop_page", "fileList": "file_list_page",
                         "processLog": "log_page", "emailFeedback": "email_page"}
            handler_route = route_map.get(route, route + "_page")
            card.mousePressEvent = lambda e, r=handler_route: self.main.switchTo(getattr(self.main, r))
            row2.addWidget(card)
        layout.addLayout(row2)

        layout.addStretch()
        self.setWidget(widget); self.setWidgetResizable(True)


MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB
ALLOWED_EXT = ('.xlsx', '.xlsm')

def _validate_file(path):
    """校验文件：后缀 + 大小"""
    if not os.path.exists(path):
        return False, "文件不存在"
    ext = os.path.splitext(path)[1].lower()
    if ext not in ALLOWED_EXT:
        return False, f"不支持的文件类型: {ext}，仅支持 {', '.join(ALLOWED_EXT)}"
    size = os.path.getsize(path)
    if size > MAX_FILE_SIZE:
        return False, f"文件过大: {size/1024/1024:.1f}MB，最大支持 10MB"
    if size == 0:
        return False, "文件为空"
    return True, ""


# ========== 月度数据对比SOP（原处理页面）===========
class SOPPage(ScrollArea):
    def __init__(self, parent: MainWindow):
        super().__init__(); self.main = parent; self.setObjectName("sopPage")
        self.processing = False
        self._worker = None
        self._err_worker = None  # 错误报告工作线程引用，防止提前销毁
        self._ripple_anim = None  # 水波纹动画
        self._setup_ui()
    # 按钮样式常量
    BTN_NORMAL_STYLE = "PushButton{border-radius:90px;font-size:20px;font-weight:bold;border:none;color:white;background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #0078D4,stop:1 #005A9E);}PushButton:hover{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #1E88E5,stop:1 #006DB3);}PushButton:pressed{padding:2px 0 0 2px;background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #005A9E,stop:1 #00457E);}PushButton:disabled{background:#B0BEC5;color:#ECEFF1;}"
    BTN_PROCESSING_STYLE = "PushButton{border-radius:90px;font-size:20px;font-weight:bold;border:none;color:white;background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #FF9800,stop:1 #E65100);}"
    def _apply_btn_style(self, style):
        self.btn_process.setStyleSheet(style)
    def _ripple_tick(self):
        """脉冲波纹：交替边框颜色"""
        self._ripple_on = not self._ripple_on
        color = "#FFB74D" if self._ripple_on else "#FF9800"
        self.btn_process.setStyleSheet(
            f"PushButton{{border-radius:90px;font-size:20px;font-weight:bold;border:4px solid {color};color:white;background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #FF9800,stop:1 #E65100);}}")
    def _add_log(self, msg):
        if hasattr(self.main, 'log_page') and self.main.log_page:
            self.main.log_page.add_log(msg)
    def _setup_ui(self):
        widget = QWidget(); widget.setStyleSheet("background:transparent;"); layout = QVBoxLayout(widget); layout.setSpacing(12); layout.setContentsMargins(32, 20, 32, 20)
        layout.addWidget(TitleLabel("月度采购数据对比SOP"))
        layout.addWidget(CaptionLabel("上传源文件，一键完成全部数据处理任务"))
        layout.addSpacing(4)

        # 大按钮（标题下方，源文件上方）
        btn_row = QHBoxLayout(); btn_row.setAlignment(Qt.AlignCenter)
        self.btn_process = PushButton("▶  一键处理")
        self.btn_process.setCursor(Qt.PointingHandCursor)
        self.btn_process.setMinimumSize(180, 180); self.btn_process.setMaximumSize(180, 180)
        self.btn_process.clicked.connect(self.start_processing)
        btn_row.addWidget(self.btn_process)
        layout.addLayout(btn_row)

        # 加载动画 + 状态标签（单独一行，居中，不影响按钮位置）
        status_row = QHBoxLayout(); status_row.setAlignment(Qt.AlignCenter)
        self.progress_ring = IndeterminateProgressRing()
        self.progress_ring.setFixedSize(36, 36); self.progress_ring.setVisible(False)
        status_row.addWidget(self.progress_ring)
        self.status_label = BodyLabel(""); self.status_label.setAlignment(Qt.AlignCenter)
        status_row.addWidget(self.status_label)
        layout.addLayout(status_row)

        # 源文件卡片
        card1 = SimpleCardWidget(); card1.setBorderRadius(12)
        c1 = QVBoxLayout(card1); c1.setContentsMargins(24, 16, 24, 16)
        c1.addWidget(StrongBodyLabel("源文件"))
        r1 = QHBoxLayout()
        self.file_path_edit = LineEdit(); self.file_path_edit.setPlaceholderText("选择Excel文件..."); self.file_path_edit.setReadOnly(True)
        r1.addWidget(self.file_path_edit, 1)
        self.btn_browse = PushButton(FIC.FOLDER, "浏览文件"); self.btn_browse.clicked.connect(self.browse_file); r1.addWidget(self.btn_browse)
        self.file_combo = ComboBox(); self.file_combo.setMinimumWidth(200); self.file_combo.setPlaceholderText("最近使用...")
        self.file_combo.currentTextChanged.connect(self._on_combo)
        r1.addWidget(self.file_combo)
        c1.addLayout(r1); layout.addWidget(card1)

        # 目标文件卡片
        card_t = SimpleCardWidget(); card_t.setBorderRadius(12)
        ct = QVBoxLayout(card_t); ct.setContentsMargins(24, 16, 24, 16)
        ct.addWidget(StrongBodyLabel("目标文件"))
        mr = QHBoxLayout()
        self.rb_default = QRadioButton("默认"); self.rb_custom = QRadioButton("自定义"); self.rb_default.setChecked(True)
        self.mode_group = QButtonGroup(); self.mode_group.addButton(self.rb_default, 0); self.mode_group.addButton(self.rb_custom, 1)
        self.mode_group.buttonClicked.connect(lambda b: self.output_path_edit.setEnabled(self.mode_group.id(b) == 1))
        mr.addWidget(self.rb_default); mr.addWidget(self.rb_custom); mr.addStretch()
        ct.addLayout(mr)
        self.output_path_edit = LineEdit(); self.output_path_edit.setPlaceholderText("自定义保存路径..."); self.output_path_edit.setEnabled(False)
        ct.addWidget(self.output_path_edit)
        self.btn_download = PrimaryPushButton("📥 下载结果文件"); self.btn_download.clicked.connect(self.download_result); self.btn_download.setEnabled(False)
        ct.addWidget(self.btn_download); layout.addWidget(card_t)

        # 参数卡片
        card2 = SimpleCardWidget(); card2.setBorderRadius(12)
        c2 = QVBoxLayout(card2); c2.setContentsMargins(24, 16, 24, 16)
        c2.addWidget(StrongBodyLabel("处理参数"))
        pr = QHBoxLayout()
        pr.addWidget(BodyLabel("年份1:"))
        self.year1_spin = SpinBox(); self.year1_spin.setValue(25); self.year1_spin.setRange(20, 99); pr.addWidget(self.year1_spin)
        pr.addSpacing(30)
        pr.addWidget(BodyLabel("年份2:"))
        self.year2_spin = SpinBox(); self.year2_spin.setValue(26); self.year2_spin.setRange(20, 99); pr.addWidget(self.year2_spin); pr.addStretch()
        c2.addLayout(pr); layout.addWidget(card2); layout.addStretch()
        self.setWidget(widget); self.setWidgetResizable(True); self._refresh()
        # 应用按钮样式（适配主题）
        self._apply_btn_style(self.BTN_NORMAL_STYLE)
        # 水波纹脉冲定时器
        self._ripple_timer = QTimer()
        self._ripple_timer.timeout.connect(self._ripple_tick)
        self._ripple_on = False

    def _refresh(self):
        self.file_combo.clear(); self.file_combo.addItem("")
        for fp in self.main.file_list:
            if os.path.exists(fp): self.file_combo.addItem(fp)
    def _on_combo(self, text):
        if text and os.path.exists(text):
            self.file_path_edit.setText(text); self.main.current_source_file = text
    def browse_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择Excel文件", "", "Excel文件 (*.xlsx *.xlsm)")
        if path:
            ok, err = _validate_file(path)
            if not ok:
                InfoBar.error("文件校验失败", err, orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self)
                return
            self.file_path_edit.setText(path); self.main.current_source_file = path
            self.main.add_to_file_list(path); self._refresh()

    def _get_output(self, source):
        base = os.path.basename(source); name = os.path.splitext(base)[0]
        ts = time.strftime("_%Y%m%d_%H%M%S")
        default = os.path.join(SOP_DOCS_DIR, f"{name}{ts}-整合输出.xlsx")
        if self.rb_custom.isChecked() and self.output_path_edit.text(): return self.output_path_edit.text()
        return default

    def start_processing(self):
        if self.processing: return
        source = self.file_path_edit.text()
        if not source or not os.path.exists(source):
            InfoBar.error("错误", "请选择有效的Excel文件", orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self); return
        ok, err = _validate_file(source)
        if not ok:
            InfoBar.error("文件校验失败", err, orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self); return
        output = self._get_output(source)
        if self.rb_custom.isChecked() and not self.output_path_edit.text():
            InfoBar.warning("提示", "请填写自定义路径", orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self); return
        self.main.current_source_file = source; self.main.current_output_file = output
        self.processing = True
        # 处理中按钮
        self.btn_process.setEnabled(False); self.btn_process.setText("⏳  处理中...")
        self._apply_btn_style(self.BTN_PROCESSING_STYLE)
        self.progress_ring.setVisible(True); self.status_label.setText("正在处理...")
        self.main.log_page.log_text.setText("等待处理...")
        # 启动水波纹脉冲
        self._ripple_timer.start(500)
        y1 = self.year1_spin.value(); y2 = self.year2_spin.value()
        self.main.year1_val = y1; self.main.year2_val = y2

        self._worker = ProcessWorker(source, output, y1, y2)
        self._worker.log_signal.connect(self._add_log)
        self._worker.finished.connect(self._done)
        self._worker.start()

    def _restore_btn(self):
        self.btn_process.setEnabled(True); self.btn_process.setText("▶  一键处理")
        self.progress_ring.setVisible(False)
        # 停止水波纹
        self._ripple_timer.stop()
        self._apply_btn_style(self.BTN_NORMAL_STYLE)

    def _send_error_email(self):
        """处理失败时自动发送错误报告"""
        to_addr = self.main.settings.get("err_email", "2787326121@qq.com")
        log_text = self.main.log_page.log_text.text()
        if log_text == "暂无处理记录":
            log_text = "无日志记录"
        subject = f"[{APP_NAME}] 处理异常报告 - {time.strftime('%Y-%m-%d %H:%M')}"
        body = f"处理时间: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
        body += f"源文件: {self.main.current_source_file}\n"
        body += f"输出文件: {self.main.current_output_file}\n"
        body += f"年份: {self.main.year1_val}/{self.main.year2_val}\n\n"
        body += f"--- 日志 ---\n{log_text}"
        self._err_worker = EmailWorker(to_addr, subject, body)
        self._err_worker.log_signal.connect(lambda m: self._add_log(f"[错误报告] {m}"))
        self._err_worker.done.connect(self._on_err_report_done)
        self._err_worker.start()

    def _on_err_report_done(self, ok, msg):
        if ok:
            InfoBar.success("错误报告已发送", msg, orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self)
        else:
            InfoBar.error("错误报告发送失败", msg, orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self)

    def _done(self, ok, output):
        self.processing = False; self._restore_btn()
        if ok:
            self.btn_download.setEnabled(True); self.status_label.setText("✅ 处理完成！")
            self.status_label.setStyleSheet("color:#4CAF50;font-size:16px;font-weight:bold;")
            self._add_log("✅ 处理完成！")
            InfoBar.success("完成", "结果文件已生成", orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self)
        else:
            self.status_label.setText("❌ 处理失败"); self.status_label.setStyleSheet("color:#E53935;font-size:16px;")
            self._add_log("❌ 处理失败，请查看上方日志")
            InfoBar.error("失败", "请检查日志", orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self)
            # 自动发送错误报告
            if self.main.settings.get("err_report", False):
                self._send_error_email()

    def download_result(self):
        if not self.main.current_output_file or not os.path.exists(self.main.current_output_file):
            InfoBar.warning("提示", "请先完成处理", orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self); return
        p, _ = QFileDialog.getSaveFileName(self, "保存结果文件", os.path.basename(self.main.current_output_file), "Excel文件 (*.xlsx)")
        if p: shutil.copy2(self.main.current_output_file, p); InfoBar.success("成功", f"已保存到: {p}", orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self)


# ========== 处理日志 ==========
class LogPage(ScrollArea):
    def __init__(self, parent: MainWindow):
        super().__init__(); self.main = parent; self.setObjectName("logPage"); self._setup_ui()
    def _setup_ui(self):
        widget = QWidget(); widget.setStyleSheet("background:transparent;"); layout = QVBoxLayout(widget); layout.setSpacing(12); layout.setContentsMargins(32, 24, 32, 24)
        layout.addWidget(TitleLabel("处理日志")); layout.addSpacing(4)
        # 日志文件路径
        self.log_file = os.path.join(SOP_LOG_DIR, "processing.log")
        os.makedirs(SOP_LOG_DIR, exist_ok=True)
        card = SimpleCardWidget(); card.setBorderRadius(12)
        cl = QVBoxLayout(card); cl.setContentsMargins(20, 14, 20, 14)
        self.log_text = BodyLabel("暂无处理记录"); self.log_text.setWordWrap(True); self.log_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        cl.addWidget(self.log_text); layout.addWidget(card); layout.addStretch()
        self.setWidget(widget); self.setWidgetResizable(True)
    def add_log(self, msg):
        t = self.log_text.text()
        if t == "暂无处理记录": t = ""
        ts = time.strftime("%H:%M:%S")
        lines = t.split('\n'); lines.append(f"[{ts}] {msg}")
        if len(lines) > 200: lines = lines[-200:]
        self.log_text.setText('\n'.join(lines))
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())
        # 落盘
        try:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")
            # 保留 1000 行
            with open(self.log_file, "r", encoding="utf-8") as f:
                all_lines = f.readlines()
            if len(all_lines) > 1000:
                with open(self.log_file, "w", encoding="utf-8") as f:
                    f.writelines(all_lines[-1000:])
        except:
            pass


# ========== 文件列表 ==========
class FileListPage(ScrollArea):
    def __init__(self, parent: MainWindow):
        super().__init__(); self.main = parent; self.setObjectName("fileListPage"); self._setup_ui()
    def _setup_ui(self):
        widget = QWidget(); widget.setStyleSheet("background:transparent;"); layout = QVBoxLayout(widget); layout.setSpacing(12); layout.setContentsMargins(32, 24, 32, 24)
        layout.addWidget(TitleLabel("文件列表")); layout.addSpacing(4)
        card1 = SimpleCardWidget(); card1.setBorderRadius(12)
        c1 = QVBoxLayout(card1); c1.setContentsMargins(24, 16, 24, 16)
        c1.addWidget(StrongBodyLabel("已上传的文件"))
        self.files_label = BodyLabel("暂无文件记录"); self.files_label.setStyleSheet("color:#888;"); c1.addWidget(self.files_label)
        layout.addWidget(card1)
        br = QHBoxLayout()
        self._btn_refresh = PushButton(FIC.UPDATE, "刷新列表")
        self._btn_refresh.clicked.connect(self.refresh_list)
        br.addWidget(self._btn_refresh)
        self._btn_clear = PushButton(FIC.DELETE, "清空列表")
        self._btn_clear.clicked.connect(self.clear_list)
        br.addWidget(self._btn_clear)
        self._btn_open = PrimaryPushButton(FIC.FOLDER, "📂 打开输出目录")
        self._btn_open.clicked.connect(self._open_output_dir)
        br.addWidget(self._btn_open)
        br.addStretch(); layout.addLayout(br)
        layout.addWidget(StrongBodyLabel("输出文件目录"))
        card2 = SimpleCardWidget(); card2.setBorderRadius(12)
        c2 = QVBoxLayout(card2); c2.setContentsMargins(24, 16, 24, 16)
        self.output_label = BodyLabel("暂无输出文件"); self.output_label.setStyleSheet("color:#888;"); c2.addWidget(self.output_label)
        layout.addWidget(card2); layout.addStretch()
        self.setWidget(widget); self.setWidgetResizable(True); self.refresh_list()
    def refresh_list(self):
        files = [f for f in self.main.file_list if os.path.exists(f)]
        self.files_label.setText('\n'.join([f"  📄 {i+1}. {f}" for i,f in enumerate(files)]) if files else "暂无文件记录")
        if os.path.exists(SOP_DOCS_DIR):
            out = [f for f in os.listdir(SOP_DOCS_DIR) if f.endswith('.xlsx')]
            self.output_label.setText('\n'.join([f"  📊 {f}" for f in out]) if out else "暂无输出文件")
    def clear_list(self):
        self.main.file_list = []; self.main.save_file_list(); self.refresh_list()
        InfoBar.info("已清空", "文件列表已清空", orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self)

    def _open_output_dir(self):
        if os.path.exists(SOP_DOCS_DIR):
            QDesktopServices.openUrl(QUrl.fromLocalFile(SOP_DOCS_DIR))
            InfoBar.success("已打开", f"目录: {SOP_DOCS_DIR}", orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self)
        else:
            InfoBar.warning("提示", "输出目录不存在", orient=Qt.Horizontal, isClosable=True, position=InfoBarPosition.TOP, parent=self)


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
        # 版本行（带新版本提醒标签）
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
        c3.addWidget(BodyLabel(f"{APP_NAME} {VERSION} - 专为采购数据月度对比SOP设计"))
        l = BodyLabel(f"开发人: {DEVELOPER} | 联系电话: {PHONE}"); l.setStyleSheet("color:#888;"); c3.addWidget(l)
        layout.addWidget(card3); layout.addStretch(); self.setWidget(widget); self.setWidgetResizable(True)

    def _on_theme(self, is_dark):
        setTheme(Theme.DARK if is_dark else Theme.LIGHT)
        self.main.settings["theme"] = "dark" if is_dark else "light"
        save_settings(self.main.settings)
        # 重新应用 SOP 页面按钮样式（主题切换会重置 stylesheet）
        if hasattr(self.main, 'sop_page'):
            self.main.sop_page._apply_btn_style(self.main.sop_page.BTN_NORMAL_STYLE)

    def show_update_badge(self, info):
        """显示有新版本提醒标签"""
        self._ver_label.setText(VERSION)
        self._update_badge.setText(f"🔔 {info.version}")
        self._update_badge.setVisible(True)

    def _on_manual_check_update(self):
        """手动检查更新"""
        self.main.log_page.add_log("🔍 手动检查更新中...")
        self.check_update_btn.setEnabled(False)
        self.check_update_btn.setText("检查中...")
        import threading
        threading.Thread(target=self._do_manual_check_thread, daemon=True).start()

    def _do_manual_check_thread(self):
        """后台线程：执行手动检查，通过信号返回结果"""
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
        # 附件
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
        super().__init__(); self.main = parent; self.setObjectName("tutorialPage"); self._setup_ui()
    def _setup_ui(self):
        widget = QWidget(); widget.setStyleSheet("background:transparent;"); layout = QVBoxLayout(widget); layout.setSpacing(10); layout.setContentsMargins(32, 24, 32, 24)
        layout.addWidget(TitleLabel("使用教程")); layout.addSpacing(4)
        steps = [("① 上传文件", "点击「浏览文件」选择Excel文件，或从下拉列表选最近使用的。"),
                 ("② 设置参数", "确认年份1/年份2，默认为25/26。"),
                 ("③ 一键处理", "点击圆形大按钮「▶ 一键处理」，自动完成全部任务。"),
                 ("④ 查看日志", "处理日志可在「处理日志」中查看。"),
                 ("⑤ 下载结果", "处理完成后点击「📥 下载结果文件」。"),
                 ("⑥ 输出目录", "结果自动保存在应用目录下 SOP_docs 文件夹。")]
        for t,d in steps:
            c = SimpleCardWidget(); c.setBorderRadius(12); cl = QVBoxLayout(c); cl.setContentsMargins(24, 12, 24, 12)
            cl.addWidget(StrongBodyLabel(t)); cl.addWidget(BodyLabel(d)); layout.addWidget(c)
        layout.addStretch(); self.setWidget(widget); self.setWidgetResizable(True)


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
        c2.addWidget(BodyLabel(f"{APP_NAME} {VERSION} - 专为采购数据月度对比SOP设计"))
        lbl = BodyLabel(f"© {DEVELOPER} | 电话: {PHONE}"); lbl.setStyleSheet("color:#888;"); c2.addWidget(lbl)
        layout.addWidget(card2); layout.addStretch(); self.setWidget(widget); self.setWidgetResizable(True)


# ========== 启动 ==========
if __name__ == "__main__":
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv); app.setFont(QFont("微软雅黑", 9))
    w = MainWindow(); w.show(); sys.exit(app.exec_())
