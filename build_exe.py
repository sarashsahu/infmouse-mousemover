"""Build a size-optimized standalone InfMouse.exe by pruning unused Qt6/stdlib bloat."""

from __future__ import annotations

import os
import sys

import PyInstaller.__main__

ROOT = os.path.dirname(os.path.abspath(__file__))

SPEC_TEMPLATE = r"""# -*- mode: python ; coding: utf-8 -*-
import os

ROOT = {root!r}
EXCLUDED_MODS = [
    "tkinter", "_tkinter", "unittest", "pydoc", "doctest", "sqlite3",
    "xmlrpc", "pdb", "PIL", "difflib", "multiprocessing", "concurrent",
    "asyncio", "decimal", "_decimal", "bz2", "lzma", "_lzma", "zstd", "_zstd",
    "PyQt6.QtPdf", "PyQt6.QtSvg", "PyQt6.QtOpenGL", "PyQt6.QtOpenGLWidgets",
    "PyQt6.QtDBus", "PyQt6.QtQuick", "PyQt6.QtQml",
]

DROP_PREFIXES = (
    "pyqt6/qt6/translations/",
    "pyqt6/qt6/plugins/tls/",
    "pyqt6/qt6/plugins/styles/",
    "pyqt6/qt6/plugins/generic/",
    "pyqt6/qt6/plugins/iconengines/",
    "pyqt6/qt6/plugins/networkinformation/",
    "pyqt6/qt6/plugins/platforminputcontexts/",
)
DROP_SUBSTRINGS = (
    "opengl32sw.dll",
    "qt6pdf",
    "qt6svg",
    "qt6opengl",
    "qt6quick",
    "qt6qml",
    "qt6dbus",
    "d3dcompiler",
    "_decimal.pyd",
    "_zstd.pyd",
    "_lzma.pyd",
    "_bz2.pyd",
)


def _keep_entry(dest: str) -> bool:
    norm = dest.replace("\\", "/").lower()
    if any(norm.startswith(p) for p in DROP_PREFIXES):
        return False
    if "pyqt6/qt6/plugins/imageformats/" in norm and not norm.endswith("/qico.dll"):
        return False
    return not any(tok in norm for tok in DROP_SUBSTRINGS)


a = Analysis(
    [os.path.join(ROOT, "app.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={{}},
    runtime_hooks=[],
    excludes=EXCLUDED_MODS,
    noarchive=False,
    optimize=1,
)
a.binaries = [b for b in a.binaries if _keep_entry(b[0])]
a.datas = [d for d in a.datas if _keep_entry(d[0])]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="InfMouse",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=[os.path.join(ROOT, "InfMouse.ico")],
    version=os.path.join(ROOT, "version_info.txt"),
)
"""


def main() -> int:
    os.makedirs(os.path.join(ROOT, "build"), exist_ok=True)
    spec_path = os.path.join(ROOT, "build", "InfMouse.spec")
    with open(spec_path, "w", encoding="utf-8") as fp:
        fp.write(SPEC_TEMPLATE.format(root=ROOT))
    PyInstaller.__main__.run(["--noconfirm", "--clean", spec_path])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
