"""本机打包脚本：python build.py（需先 pip install pyinstaller）。

注意：PyInstaller 不能交叉编译。在 Windows 上打包得到 .exe，
在 macOS 上得到 .app，在 Linux 上得到 Linux 可执行文件。
三平台构建请使用仓库自带的 GitHub Actions workflow。
"""
import subprocess
import sys


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("未安装 PyInstaller，请先运行：pip install pyinstaller")
        return 1
    cmd = [sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm",
           "SpruceLauncher.spec"]
    print("运行：", " ".join(cmd))
    return subprocess.call(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
