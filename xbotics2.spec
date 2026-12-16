# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

import mediapipe
from PyInstaller.utils.hooks import collect_submodules

project_root = Path(SPEC).resolve().parent
prompt_version_dir = project_root / "prompt_version"
vendor_dir = prompt_version_dir / "vendor"
mediapipe_dir = Path(mediapipe.__file__).resolve().parent


def bundle_files(source_dir, target_dir):
    """Yield datas entries for files under source_dir, skipping Python bytecode caches."""
    target_root = Path(target_dir)
    for path in sorted(source_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(source_dir)
        if "__pycache__" in rel.parts or path.suffix in {".pyc", ".pyo"}:
            continue
        dest = target_root.joinpath(*rel.parent.parts).as_posix() if rel.parent.parts else target_dir
        yield (str(path), dest)


datas = [
    (str(project_root / "assets"), "assets"),
    (str(project_root / "runtime"), "runtime"),
    # Traverse explicitly so __pycache__/*.pyc from the build machine are not shipped.
    # mediapipe_dir already contains tasks/c/libmediapipe.dll, so no extra entry is needed.
    *bundle_files(prompt_version_dir, "prompt_version"),
    *bundle_files(mediapipe_dir, "mediapipe"),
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
    "linkerbot.exceptions",
    *collect_submodules("linkerbot.queue"),
]

excludes = ["PyQt5", "PyQt6", "PySide2"]


a = Analysis(
    ['main.py'],
    pathex=[str(project_root), str(vendor_dir)],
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
