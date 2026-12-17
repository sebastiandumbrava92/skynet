# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller configuration for the Skynet desktop bundle.

Build from the repository root:

    packaging/build_bundle.sh

The result is a one-directory bundle in ``dist/Skynet/``.
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve().parent
APP_NAME = "Skynet"

# UI packages expose features lazily through __getattr__, so the analyzer cannot
# see every target module from the import graph alone.
hiddenimports = collect_submodules("skynet") + collect_submodules("graphcore")

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(ROOT / "skynet" / "ui" / "shared" / "theme" / "palettes.json"), "skynet/ui/shared/theme"),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "build",
        "IPython",
        "mypy",
        "pandas",
        "pytest",
        "ruff",
        "torch",
        "twine",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name=APP_NAME,
)
