"""入口：无参数启动 Qt GUI；带子命令走 CLI。"""
import sys

_CLI_COMMANDS = {"list-versions", "install", "launch", "java", "login",
                 "fabric", "forge", "neoforge", "quilt", "optifine",
                 "liteloader", "mods", "backup", "java-download",
                 "instances", "servers", "crash", "screenshots", "options",
                 "datapacks", "modpack", "download", "repair", "account",
                 "skin", "authlib", "home", "theme", "logs", "cleanup",
                 "downloads", "world", "jvm", "process", "playtime",
                 "update", "shortcut", "language", "lan",
                 "-h", "--help"}


def main(argv: list | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in _CLI_COMMANDS:
        from .cli import main as cli_main
        return cli_main(args)
    if args == ["--version"]:
        from . import __version__
        print(f"Aetheris {__version__}")
        return 0
    if args:
        print(f"未知参数：{' '.join(args)}\n"
              "无参数启动界面；子命令见 --help。", file=sys.stderr)
        return 2
    try:
        from .gui_qt import main as qt_main, qt_available
        if qt_available():
            return qt_main()
    except Exception as exc:  # Qt 缺失/系统库损坏时给明确提示，CLI 不受影响
        print(f"无法启动界面（{exc}）。请安装 PySide6-Essentials，"
              "或用子命令（--help 查看）。", file=sys.stderr)
        return 1
    print("无法启动界面：PySide6 不可用。请安装 PySide6-Essentials，"
          "或用子命令（--help 查看）。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
