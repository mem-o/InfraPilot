# -*- mode: python ; coding: utf-8 -*-

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all


block_cipher = None
REQUIRED_BUILD_ENV_NAME = "CivilEngSystem"


def ensure_expected_build_environment():
    executable_parts = set(Path(sys.executable).resolve().parts)
    if REQUIRED_BUILD_ENV_NAME not in executable_parts:
        raise SystemExit(
            "请使用项目专用 conda 环境打包：\n"
            r"& C:\Users\nemo\anaconda3\envs\CivilEngSystem\python.exe -m PyInstaller --noconfirm --clean CivilEngSystem.spec"
        )


ensure_expected_build_environment()

datas = [
    ("best.pt", "."),
    ("best2.pt", "."),
    ("civil_eng_system.db", "."),
]
binaries = []
hiddenimports = []

ULTRALYTICS_TRACKER_EXCLUDES = [
    "ultralytics.trackers",
    "ultralytics.trackers.bot_sort",
    "ultralytics.trackers.byte_tracker",
    "ultralytics.trackers.track",
    "ultralytics.trackers.utils",
    "ultralytics.trackers.utils.gmc",
    "ultralytics.trackers.utils.kalman_filter",
    "ultralytics.trackers.utils.matching",
]

QT_BINDING_EXCLUDES = [
    "PyQt5",
    "PyQt6",
    "PySide2",
    "PySide6",
    "qtpy",
]

BASE_ENVIRONMENT_EXCLUDES = [
    "IPython",
    "astropy",
    "bokeh",
    "dask",
    "distributed",
    "docutils",
    "jupyter",
    "jupyterlab",
    "nbconvert",
    "nbformat",
    "notebook",
    "panel",
    "plotly",
    "pyarrow",
    "pytest",
    "skimage",
    "sphinx",
    "streamlit",
]


def should_collect_ultralytics_module(module_name):
    return not module_name.startswith("ultralytics.trackers")


for package_name in ("ttkbootstrap", "ultralytics"):
    if package_name == "ultralytics":
        pkg_datas, pkg_binaries, pkg_hiddenimports = collect_all(
            package_name,
            filter_submodules=should_collect_ultralytics_module,
        )
    else:
        pkg_datas, pkg_binaries, pkg_hiddenimports = collect_all(package_name)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hiddenimports


a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=ULTRALYTICS_TRACKER_EXCLUDES + QT_BINDING_EXCLUDES + BASE_ENVIRONMENT_EXCLUDES,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="CivilEngSystem",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
