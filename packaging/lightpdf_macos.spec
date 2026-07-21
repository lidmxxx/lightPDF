# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files


project_root = Path(SPECPATH).resolve().parent
assets = project_root / "packaging" / "assets"

pdfium_datas, pdfium_binaries, pdfium_hidden = collect_all("pypdfium2_raw")
datas = [
    (str(project_root / "static"), "static"),
    *collect_data_files("webview"),
    *collect_data_files("pypdfium2"),
    *pdfium_datas,
]

a = Analysis(
    [str(project_root / "desktop.py")],
    pathex=[str(project_root)],
    binaries=pdfium_binaries,
    datas=datas,
    hiddenimports=["webview.platforms.cocoa", *pdfium_hidden],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "PyQt5",
        "PyQt6",
        "PySide2",
        "PySide6",
        "cefpython3",
        "gi",
        "webview.platforms.edgechromium",
        "webview.platforms.gtk",
        "webview.platforms.qt",
        "webview.platforms.winforms",
    ],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="LightPDF",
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
    icon=str(assets / "LightPDF.icns"),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="LightPDF",
)
app = BUNDLE(
    coll,
    name="轻压 PDF.app",
    icon=str(assets / "LightPDF.icns"),
    bundle_identifier="com.lightpdf.compressor",
    version="2.0.1",
    info_plist={
        "CFBundleDisplayName": "轻压 PDF",
        "CFBundleName": "轻压 PDF",
        "CFBundleShortVersionString": "2.0.1",
        "CFBundleVersion": "2.0.1",
        "LSMinimumSystemVersion": "11.0",
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
        "NSHighResolutionCapable": True,
    },
)
