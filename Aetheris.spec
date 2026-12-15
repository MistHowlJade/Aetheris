# PyInstaller 打包配置（v0.25 Web 版）：在目标平台上运行 pyinstaller Aetheris.spec
# Windows 生成 dist/Aetheris.exe，macOS 生成 dist/Aetheris.app，
# Linux 生成 dist/Aetheris。无参数启动即起本地服务并用浏览器打开
# Web 界面（frontend/dist 打进包内，serve 从 sys._MEIPASS/frontend/dist
# 读取）；旧 Qt 界面 --qt 在打包版不可用（已排除 PySide6），源码版可用。
# Tauri 桌面壳走 Aetheris-core.spec（sidecar）+ src-tauri/，待 CI 构建。
import os, traceback
try:
    import sys

    _root = os.path.dirname(os.path.abspath(SPEC)) if "SPEC" in globals() else os.getcwd()
    _dist = os.path.join(_root, "frontend", "dist")
    if not os.path.isdir(_dist):
        raise SystemExit(
            "frontend/dist 不存在：请先构建前端"
            "（cd frontend && npm ci && npm run build）再打包。"
        )

    block_cipher = None

    a = Analysis(
        [os.path.join(_root, "launcher.py")],
        pathex=[_root],
        binaries=[],
        datas=[(_dist, "frontend/dist")],
        # keyring 在 mc_launcher/auth.py 里是动态可选导入，显式声明；
        # 其平台后端由 PyInstaller 自带 hook 收集。CI 需安装 keyring。
        hiddenimports=["keyring"],
        hookspath=[],
        runtime_hooks=[],
        excludes=[
            "PySide6", "PySide6.QtCore", "PySide6.QtGui",
            "PySide6.QtWidgets", "shiboken6",
            "tkinter", "_tkinter",
        ],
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
        console=False,          # 无控制台：stdout 握手行不可见没关系，
                                # 浏览器打开靠内部逻辑（webbrowser）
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
except SystemExit:
    raise
except Exception:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        msg = traceback.format_exc().replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::error::PyInstaller spec failed: {msg[-900:]}", flush=True)
    raise
