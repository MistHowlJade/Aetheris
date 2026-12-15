# PyInstaller 打包配置：Tauri sidecar（aetheris-core）。
#
# 与 Aetheris.spec（旧 Qt 整包）的区别：
# - 入口仍是 launcher.py，但运行时固定以 `aetheris-core serve` 启动，
#   由 Tauri 壳（src-tauri/src/main.rs）拉起；serve 子命令起本机 HTTP
#   服务、托管 frontend/dist，并在 stdout 打印一行 JSON 握手
#   {"port": N, "token": "..."}。
# - console=True 是必须的：握手走 stdout，关掉控制台就读不到。
#   Windows 上壳用 CREATE_NO_WINDOW 拉起，不会闪黑框。
# - 不带 PySide6 / tkinter：界面已是 Web 前端，排除后体积大幅减小。
# - frontend/dist 作为数据文件打进包内，目标路径保持 "frontend/dist"
#   与仓库布局一致；serve 端冻结运行时应从 sys._MEIPASS/frontend/dist
#   读取，未冻结时读仓库根目录的 frontend/dist。
#
# 用法（在目标平台上，先构建前端再打包）：
#   cd frontend && npm ci && npm run build && cd ..
#   pyinstaller --clean --noconfirm Aetheris-core.spec
# 产物：dist/aetheris-core（Windows 为 dist/aetheris-core.exe）。
# CI 会把它改名为 aetheris-core-<target-triple>[.exe] 放进
# src-tauri/binaries/，供 Tauri externalBin 打包（见 docs/tauri-ci-workflow.yml）。
import os, traceback
try:
    import sys

    _root = os.path.dirname(os.path.abspath(SPEC)) if "SPEC" in globals() else os.getcwd()
    _dist = os.path.join(_root, "frontend", "dist")
    if not os.path.isdir(_dist):
        raise SystemExit(
            "frontend/dist 不存在：请先构建前端"
            "（cd frontend && npm ci && npm run build）再打包 sidecar。"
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
            "PySide6", "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets",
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
        name="aetheris-core",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,  # UPX 在 Windows CI 上易失败且易触发杀软误报，关闭
        console=True,           # 必须：握手 JSON 走 stdout
        disable_windowed_traceback=False,
        target_arch=None,
        codesign_identity=None, # 未签名；正式发布请自行配置签名/公证
        entitlements_file=None,
    )
    # 注意：sidecar 不做 BUNDLE，macOS 上也只是单个可执行文件，
    # 由 Tauri 放进 Aetheris.app/Contents/MacOS/ 与主程序同目录。
except SystemExit:
    raise
except Exception:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        msg = traceback.format_exc().replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        print(f"::error::PyInstaller spec failed: {msg[-900:]}", flush=True)
    raise
