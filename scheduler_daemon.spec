# -*- mode: python ; coding: utf-8 -*-
"""
HZX-定时唤醒 - 独立调度器守护进程 打包配置
无窗口后台运行
"""
import os, sys

block_cipher = None

app_dir = os.path.dirname(os.path.abspath(sys.argv[0]))

a = Analysis(
    ['scheduler_daemon.py'],
    pathex=[app_dir],
    binaries=[],
    datas=[
        ('config.py', '.'),
        ('task_engine.py', '.'),
        ('feishu_bot.py', '.'),
    ],
    hiddenimports=[
        'requests',
        'logging',
        'json',
        'threading',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='HZX-定时唤醒-调度器',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,          # 无窗口模式
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
