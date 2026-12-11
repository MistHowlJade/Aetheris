# PyInstaller 打包配置：在目标平台上运行 pyinstaller ShenQiLauncher.spec
# Windows 生成 dist/ShenQiLauncher.exe，macOS 生成 dist/ShenQiLauncher.app，
# Linux 生成 dist/ShenQiLauncher。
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
    excludes=[],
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
    name="ShenQiLauncher",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,          # GUI 程序不弹控制台（CLI 输出在打包版中不可见）
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None, # 未签名；正式发布请自行配置签名/公证
    entitlements_file=None,
)

if sys.platform == "darwin":
    app = BUNDLE(
        exe,
        name="ShenQiLauncher.app",
        icon=None,
        bundle_identifier="com.example.shenqi-launcher",
    )
