# PyInstaller 打包配置：在目标平台上运行 pyinstaller Aetheris.spec
# Windows 生成 dist/Aetheris.exe，macOS 生成 dist/Aetheris.app，
# Linux 生成 dist/Aetheris。
import os, traceback
try:
    import sys

    block_cipher = None

    a = Analysis(
        ["launcher.py"],
        pathex=[],
        binaries=[],
        datas=[],
        hiddenimports=[],
        hookspath=[],
        runtime_hooks=[],
        excludes=["tkinter", "_tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
                  "PySide6.QtQml", "PySide6.QtQuick", "PySide6.Qt3DCore",
                  "PySide6.QtMultimedia", "PySide6.QtCharts"],
        cipher=block_cipher,
        noarchive=False,
    )
    pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.zipfiles,
        a.datas,
        [],
        name="Aetheris",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,  # UPX 在 Windows CI 上易失败且易触发杀软误报，关闭
        console=False,          # GUI 程序不弹控制台（CLI 输出在打包版中不可见）
        disable_windowed_traceback=False,
        target_arch=None,
        codesign_identity=None, # 未签名；正式发布请自行配置签名/公证
        entitlements_file=None,
    )

    if sys.platform == "darwin":
        app = BUNDLE(
            exe,
            name="Aetheris.app",
            icon=None,
            bundle_identifier="com.example.aetheris",
        )
except Exception:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        msg = traceback.format_exc().replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::error::PyInstaller spec failed: {msg[-900:]}", flush=True)
    raise
