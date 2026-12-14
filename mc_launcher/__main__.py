"""入口：无参数启动 GUI；带子命令走 CLI。"""
import sys

_CLI_COMMANDS = {"list-versions", "install", "launch", "java", "login",
                 "fabric", "forge", "neoforge", "quilt", "optifine", "liteloader",
                 "mods", "backup",
                 "java-download", "instances", "servers", "crash",
                 "screenshots", "options", "datapacks", "modpack",
                 "download", "repair", "account", "skin", "authlib",
                 "home", "theme", "logs", "cleanup", "downloads",
                 "world", "jvm", "process", "playtime",
                 "update", "shortcut", "language", "lan",
                 "-h", "--help"}


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] in _CLI_COMMANDS:
        from .cli import main as cli_main
        return cli_main(sys.argv[1:])
    from .gui import main as gui_main
    return gui_main()


if __name__ == "__main__":
    raise SystemExit(main())
