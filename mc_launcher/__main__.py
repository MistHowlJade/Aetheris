"""入口：无参数启动 Web 界面；--qt 旧 Qt 界面；serve 本地 API；其余走 CLI。"""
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


def _run_web() -> int:
    """无参数默认入口（v0.25）：起本地服务并用浏览器打开 Web 界面。

    token 随机生成，只经 URL ?token= 交给浏览器（前端存 sessionStorage
    后从地址栏抹掉）；stdin 不监听 EOF——双击启动时 stdin 可能已关闭，
    监听会一启动就误退（Tauri sidecar 走 serve 子命令，默认监听）。
    """
    import secrets
    import webbrowser
    from urllib.parse import quote

    from .api import default_static_dir, serve

    dist = default_static_dir()
    if not (dist / "index.html").is_file():
        print(f"前端尚未构建（{dist}/index.html 不存在）。"
              "请先构建前端（cd frontend && npm ci && npm run build），"
              "或用 --qt 启动旧界面、--help 查看子命令。",
              file=sys.stderr)
        return 1
    token = secrets.token_urlsafe(32)

    def open_browser(port: int, tok: str) -> None:
        url = f"http://127.0.0.1:{port}/?token={quote(tok)}"
        try:
            print(f"Aetheris Web 界面：{url}", flush=True)
        except Exception:
            pass  # 无控制台打包时 stdout 不可用，浏览器打开靠下面逻辑
        if not webbrowser.open(url):
            try:
                print("未能自动打开浏览器，请手动打开上面的地址。",
                      file=sys.stderr)
            except Exception:
                pass

    return serve(port=0, token=token, stdin_watch=False,
                 on_ready=open_browser)


def _run_qt() -> int:
    try:
        from .gui_qt import main as qt_main, qt_available
        if qt_available():
            return qt_main()
    except Exception as exc:  # Qt 缺失/系统库损坏时给明确提示，CLI 不受影响
        print(f"无法启动 Qt 界面（{exc}）。请安装 PySide6-Essentials，"
              "或无参数启动 Web 界面。", file=sys.stderr)
        return 1
    print("无法启动 Qt 界面：PySide6 不可用。请安装 PySide6-Essentials，"
          "或无参数启动 Web 界面。", file=sys.stderr)
    return 1


def main(argv: list | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "serve":
        from .api import main as api_main
        return api_main(args[1:])
    if args == ["--qt"]:
        return _run_qt()
    if args and args[0] in _CLI_COMMANDS:
        from .cli import main as cli_main
        return cli_main(args)
    if args == ["--version"]:
        from . import __version__
        print(f"Aetheris {__version__}")
        return 0
    if args:
        print(f"未知参数：{' '.join(args)}\n"
              "无参数启动 Web 界面；--qt 启动旧 Qt 界面；子命令见 --help。",
              file=sys.stderr)
        return 2
    return _run_web()


if __name__ == "__main__":
    raise SystemExit(main())
