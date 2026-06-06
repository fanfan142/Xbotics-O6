# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

import mediapipe
from PyInstaller.utils.hooks import collect_submodules

project_root = Path(SPEC).resolve().parent
prompt_version_dir = project_root / "prompt_version"
mediapipe_dir = Path(mediapipe.__file__).resolve().parent


datas = [
    (str(project_root / "assets"), "assets"),
    (str(project_root / "runtime"), "runtime"),
    (str(prompt_version_dir), "prompt_version"),
    (str(mediapipe_dir), "mediapipe"),
    (str(mediapipe_dir / "tasks" / "c" / "libmediapipe.dll"), "mediapipe/tasks/c"),
]

hiddenimports = [
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "cv2",
    "mediapipe",
    "mediapipe.tasks.c",
    *collect_submodules("mediapipe.tasks.python.core"),
    *collect_submodules("mediapipe.tasks.python.vision"),
    "numpy",
    "can",
    "can.interfaces",
    *collect_submodules("can.interfaces.pcan"),
    "can.interfaces.socketcan",
    "can.interfaces.virtual",
    "linkerbot",
    *collect_submodules("linkerbot.comm"),
    *collect_submodules("linkerbot.hand.o6"),
    *collect_submodules("linkerbot.hand.l6"),
    *collect_submodules("linkerbot.hand.l20lite"),
    *collect_submodules("linkerbot.hand.l25"),
    *collect_submodules("linkerbot.arm.a7"),
    *collect_submodules("linkerbot.arm.a7_lite"),
    *collect_submodules("linkerbot.arm.common"),
    "linkerbot.exceptions",
    "linkerbot.motion_timer",
    "linkerbot.queue",
    "linkerbot.relay",
    "serial",
]

excludes = ["PyQt5", "PyQt6", "PySide2"]

block_cipher = None

a = Analysis(
    ['main.py'],
    pathex=[str(project_root)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Xbotics_O6控制台',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='Xbotics_O6控制台',
)
