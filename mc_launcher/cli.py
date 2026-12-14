"""命令行入口：版本 / 登录 / 启动 / 加载器 / Mod / 备份 / 实例 / Java 下载。

用法示例：
  python -m mc_launcher list-versions --snapshots --limit 20
  python -m mc_launcher install 1.21.4
  python -m mc_launcher launch 1.21.4 --dry-run   # 只打印命令（隐藏 token）
  python -m mc_launcher fabric install 1.21.4      # 安装 Fabric
  python -m mc_launcher mods search sodium --game-version 1.21.4 --loader fabric
  python -m mc_launcher backup create 我的世界
  python -m mc_launcher java-download 21           # 下载 Temurin JRE 21
  python -m mc_launcher screenshots list            # 列出截图
  python -m mc_launcher options set renderDistance 16
  python -m mc_launcher datapacks list 我的世界
  python -m mc_launcher mods check                  # Mod 依赖/冲突检查
  python -m mc_launcher modpack info pack.mrpack    # 查看整合包信息
  python -m mc_launcher modpack install pack.mrpack # 一键安装整合包
  python -m mc_launcher download source bmclapi     # 切换 BMCLAPI 镜像源
  python -m mc_launcher repair 1.21.4 --dry-run     # 文件补全检查/修复
  python -m mc_launcher quilt install 1.21.4        # 安装 Quilt
  python -m mc_launcher optifine list 1.21.4        # 查询 OptiFine（BMCLAPI 索引）
  python -m mc_launcher liteloader list             # LiteLoader 旧版列表
  python -m mc_launcher instances isolate 我的实例 --migrate copy  # 版本隔离
  python -m mc_launcher account list                # 多账户档案
  python -m mc_launcher skin show                   # 皮肤/披风（需正版登录）
  python -m mc_launcher authlib metadata <服务器>   # 外置登录服务器元数据
  python -m mc_launcher instances detect <目录>     # 识别 PCL2/HMCL/Prism 实例
  python -m mc_launcher instances import <目录>     # 导入实例（复制内容目录）
  python -m mc_launcher instances export-mrpack <实例> <输出.mrpack>
  python -m mc_launcher instances export-script <实例> <输出.bat|.sh>
  python -m mc_launcher home [--online]             # 首页仪表盘
  python -m mc_launcher theme set --mode light --accent "#42a5f5"
  python -m mc_launcher logs list                   # 日志列表/查看/导出
  python -m mc_launcher cleanup scan                # 垃圾清理扫描
  python -m mc_launcher downloads list              # 下载任务记录
  python -m mc_launcher world info 我的世界          # 世界种子/版本/模式（NBT）
  python -m mc_launcher world stats 我的世界         # 玩家统计与进度
  python -m mc_launcher world copy 我的世界 副本      # 复制/重命名/删除存档
  python -m mc_launcher jvm presets                  # JVM 参数预设
  python -m mc_launcher jvm set g1gc --auto-memory   # 应用预设+推荐内存
  python -m mc_launcher jvm check 1.21.4             # 启动前检查清单
  python -m mc_launcher process list                 # 游戏进程（PID/时长）
  python -m mc_launcher playtime                     # 游玩时长汇总
  python -m mc_launcher update check                 # 检查启动器更新
  python -m mc_launcher shortcut create --instance 我的实例  # 桌面快捷方式
  python -m mc_launcher language set en              # 界面语言 zh/en
  python -m mc_launcher lan discover                 # 发现局域网世界
  python -m mc_launcher lan direct mc.example.com    # 直连助手
  python -m mc_launcher servers export-dat           # 导出到游戏 servers.dat
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .auth import AuthError, AuthProfile, MicrosoftAuth
from .config import LauncherConfig
from .installer import install_version, is_installed, load_installed_version_json
from .java_detect import find_java, required_java_major
from .launch import build_launch_command, launch_game, mask_command
from .manifest import fetch_manifest

KIND_LABELS = {"mods": "Mod", "resourcepacks": "资源包",
               "shaderpacks": "光影包"}


def _progress(done: int, total: int, msg: str) -> None:
    pct = int(done * 100 / total) if total else 100
    print(f"\r[{pct:3d}%] {done}/{total} {msg[:60]:<60}", end="", flush=True)


def _byte_progress(done: int, total, msg: str) -> None:
    if total:
        print(f"\r[{int(done * 100 / total):3d}%] "
              f"{done / 1048576:.1f}/{total / 1048576:.1f} MB {msg[:40]:<40}",
              end="", flush=True)
    else:
        print(f"\r已下载 {done / 1048576:.1f} MB {msg[:40]:<40}",
              end="", flush=True)


def _config(args) -> LauncherConfig:
    cfg = LauncherConfig.load()
    if getattr(args, "game_dir", None):
        cfg.game_dir = args.game_dir
    if getattr(args, "memory", None):
        cfg.memory_mb = args.memory
    if getattr(args, "java", None):
        cfg.java_path = args.java
    if getattr(args, "client_id", None):
        cfg.client_id = args.client_id
    if getattr(args, "source", None):
        cfg.download_source = args.source
    if getattr(args, "threads", None):
        cfg.download_threads = args.threads
    cfg.validate()
    from .download import set_download_source
    set_download_source(cfg.download_source)
    return cfg


def _login(cfg: LauncherConfig) -> AuthProfile:
    auth = MicrosoftAuth(cfg.effective_client_id())
    profile = None
    try:
        profile = auth.login_with_stored_refresh()
    except AuthError:
        profile = None
    if profile:
        print(f"已登录：{profile.masked()}")
        return profile

    def show_code(dc) -> None:
        print(f"请在浏览器打开 {dc.verification_uri}，输入代码：{dc.user_code}")
        print("等待登录完成…（Ctrl+C 取消）")

    profile = auth.login_with_device_code(show_code)
    print(f"登录成功：{profile.masked()}")
    if not auth.store.persistent:
        print("提示：未安装 keyring，登录状态不会保存，下次需重新登录。")
    return profile


def _login_account(cfg: LauncherConfig, account, role=None):
    """按账户档案登录，返回 (AuthProfile, extra_jvm_args)。
    Microsoft：keyring refresh 优先，否则设备码；authlib：keyring 中
    保存的 access/client token 先 validate/refresh，失效则密码登录
    （getpass 输入，密码不落盘）。"""
    from .accounts import AccountStore
    store = AccountStore()
    if account.kind == "microsoft":
        auth = MicrosoftAuth(cfg.effective_client_id())
        profile = None
        try:
            profile = auth.login_with_stored_refresh(
                token_key=account.token_key)
        except AuthError:
            profile = None
        if profile is None:
            def show_code(dc) -> None:
                print(f"请在浏览器打开 {dc.verification_uri}，"
                      f"输入代码：{dc.user_code}")
            profile = auth.login_with_device_code(
                show_code, token_key=account.token_key)
        account.display_name, account.uuid = profile.name, profile.uuid
        store.add(account)
        print(f"已登录：{profile.masked()}")
        return profile, []
    # authlib 外置登录
    from . import authlib
    client = authlib.YggdrasilClient(account.server_url)
    saved = store.tokens.load_refresh_token(key=account.token_key)
    session = None
    if saved:
        try:
            saved_data = __import__("json").loads(saved)
            if client.validate(saved_data["access_token"],
                               saved_data.get("client_token", "")):
                session = authlib.YggdrasilSession(
                    access_token=saved_data["access_token"],
                    client_token=saved_data.get("client_token", ""),
                    profiles=[{"id": account.uuid,
                               "name": account.display_name}],
                    selected={"id": account.uuid,
                              "name": account.display_name})
            else:
                session = client.refresh(
                    saved_data["access_token"],
                    saved_data.get("client_token", ""),
                    selected_profile={"id": account.uuid,
                                      "name": account.display_name})
        except Exception:
            session = None
    if session is None:
        import getpass
        username = account.username or input("外置登录用户名/邮箱：").strip()
        password = getpass.getpass("外置登录密码（不保存）：")
        session = client.authenticate(username, password)
        account.username = username
    profile = session.to_auth_profile(role=role)
    account.display_name, account.uuid = profile.name, profile.uuid
    store.add(account)
    import json as _json
    store.tokens.save_refresh_token(_json.dumps({
        "access_token": session.access_token,
        "client_token": session.client_token}), key=account.token_key)
    jar = authlib.download_authlib_injector(cfg.game_path)
    print(f"已外置登录：{profile.name} @ {account.server_url}")
    return profile, [authlib.javaagent_arg(jar, account.server_url)]


def cmd_list_versions(args) -> int:
    cfg = _config(args)
    manifest = fetch_manifest(cfg.game_path, use_cache=args.offline,
                              max_age_seconds=0 if args.refresh else 3600)
    print(f"最新正式版：{manifest.latest_release}  最新快照：{manifest.latest_snapshot}")
    versions = manifest.filter(show_snapshots=args.snapshots)
    for v in versions[:args.limit]:
        mark = "（已安装）" if is_installed(cfg.game_path, v.id) else ""
        print(f"{v.id}\t{v.type}\t{v.release_time[:10]}{mark}")
    return 0


def cmd_install(args) -> int:
    cfg = _config(args)

    def progress(done: int, total: int, msg: str) -> None:
        pct = int(done * 100 / total) if total else 100
        print(f"\r[{pct:3d}%] {done}/{total} {msg[:60]:<60}", end="", flush=True)

    result = install_version(args.version, cfg.game_path, progress=progress,
                             include_assets=not args.skip_assets,
                             workers=cfg.download_threads,
                             source=cfg.download_source)
    print(f"\n安装完成：{result.version_id}（新下载 {result.downloaded} 个文件，"
          f"跳过已存在 {result.skipped} 个）")
    return 0


def cmd_java(args) -> int:
    cfg = _config(args)
    info = find_java(cfg.java_path)
    if not info:
        print("未检测到 Java。请安装对应版本 Java（较新游戏版本需要 Java 21 或更高）后重试，"
              "或用 --java 指定路径。")
        return 1
    print(f"Java 路径：{info.path}\n版本：{info.version}（major={info.major}）")
    return 0


def cmd_login(args) -> int:
    cfg = _config(args)
    _login(cfg)
    return 0


def cmd_launch(args) -> int:
    cfg = _config(args)
    if not getattr(args, "version", None):
        # 快捷方式/脚本可只给 --instance 或用已选版本
        instance_name = getattr(args, "instance", None)
        if instance_name:
            from .instances import InstanceStore
            inst = InstanceStore().get(instance_name)
            if inst is None:
                print(f"实例不存在：{instance_name}")
                return 1
            args.version = inst.version_id() or inst.game_version
        args.version = args.version or cfg.selected_version
        if not args.version:
            print("请给出游戏版本，或用 --instance 指定实例、"
                  "或先在 GUI 选择版本。")
            return 1
    cfg.selected_version = args.version
    version_json = load_installed_version_json(cfg.game_path, args.version)
    # --dry-run 只需 version JSON 即可打印命令，不要求已下载完整游戏
    if version_json is None or (not args.dry_run
                                and not is_installed(cfg.game_path, args.version)):
        if args.install:
            cmd_install(argparse.Namespace(
                version=args.version, game_dir=args.game_dir, memory=args.memory,
                java=args.java, client_id=args.client_id, skip_assets=False))
            version_json = load_installed_version_json(cfg.game_path, args.version)
        else:
            print(f"版本 {args.version} 尚未安装，请先运行："
                  f"python -m mc_launcher install {args.version}"
                  "（或加 --install 自动安装）")
            return 1

    required = required_java_major(version_json)
    java = find_java(cfg.java_path, required_major=required)
    java_path = java.path if java else (cfg.java_path or "java")
    if java and required and (java.major or 0) < required:
        print(f"警告：该版本需要 Java {required}+，当前检测到 Java {java.version}，"
              "游戏可能无法启动。")
    elif not java and not args.dry_run:
        print("未检测到 Java，请先安装对应版本 Java 后重试（较新游戏版本需要 Java 21 或更高）。")
        return 1

    game_directory = None
    instance_name = getattr(args, "instance", None)
    if instance_name:
        from . import isolation
        from .instances import InstanceStore
        inst = InstanceStore().get(instance_name)
        if inst is None:
            print(f"实例不存在：{instance_name}")
            return 1
        report = isolation.ensure_isolation(inst, cfg.game_path)
        print(report.summary())
        game_directory = isolation.isolation_root(inst, cfg.game_path)
    server = getattr(args, "server", None)
    if server:  # 收藏名或直接地址
        from .servers import ServerStore
        entry = ServerStore().get(server)
        server = entry.address if entry else server
    account = None
    if getattr(args, "account", None):
        from .accounts import AccountStore
        account = AccountStore().get(args.account)
        if account is None:
            print(f"账户不存在：{args.account}（先用 account list 查看）")
            return 1
    if args.dry_run:
        # 仅打印命令结构，token 为占位符，不启动、不绕过正版验证
        profile = AuthProfile(
            name=(account.display_name if account else "<你的角色名>"),
            uuid=(account.uuid if account else "<uuid>"),
            access_token="<access-token>",
            user_type="mojang" if account and account.kind == "authlib" else "msa")
        extra = []
        if account and account.kind == "authlib":
            from . import authlib
            jar = cfg.game_path / "authlib-injector" / "authlib-injector.jar"
            extra = [authlib.javaagent_arg(jar, account.server_url)]
        command = build_launch_command(version_json, cfg, profile, java_path, server=server, game_directory=game_directory, extra_jvm_args=extra, java_major=java.major if java else None)
        print(mask_command(command, profile))
        return 0

    if account is not None:
        profile, extra_jvm = _login_account(
            cfg, account, role=getattr(args, "role", None))
    else:
        profile, extra_jvm = _login(cfg), []
    command = build_launch_command(version_json, cfg, profile, java_path, server=server, game_directory=game_directory, extra_jvm_args=extra_jvm, java_major=java.major if java else None)
    # 启动前检查：只提示警告/错误，不阻断（jvm check 看完整清单）
    try:
        from . import performance as _perf
        _report = _perf.prelaunch_check(
            cfg, args.version, java_info=java,
            account_detail=f"已登录：{profile.name}")
        for _item in _report.warnings:
            print(f"启动前检查 {_item.summary()}")
    except Exception:
        pass
    print(f"正在启动 Minecraft {args.version}…（日志："
          f"{cfg.game_path / 'logs' / 'mc-launcher-latest.log'}）")
    import time as _time
    started = _time.monotonic()
    started_epoch = _time.time()
    code = launch_game(
        command, game_directory or cfg.game_path, on_line=print,
        on_start=lambda proc: print(f"游戏进程 PID {proc.pid}，"
                                    "可用 process list 查看、"
                                    "process kill 结束。"),
        version=args.version, instance=instance_name or "",
        account=profile.name)
    from . import experience
    experience.record_launch(
        args.version, instance=instance_name or "",
        account=profile.name, started_monotonic=started, exit_code=code)
    if code != 0:  # 崩溃后自动提示分析
        try:
            from . import performance as _perf
            hint = _perf.crash_hint(game_directory or cfg.game_path,
                                    code, since_epoch=started_epoch)
            if hint:
                print(hint)
        except Exception:
            pass
    return code


# ---------- v0.2：加载器 ----------
def cmd_fabric(args) -> int:
    from . import modloaders
    cfg = _config(args)
    if args.action == "list-loaders":
        loaders = modloaders.list_fabric_loaders(args.game_version)
        for item in loaders[:args.limit]:
            mark = "（稳定版）" if item.get("stable") else ""
            print(f"{item.get('version')}{mark}")
        return 0
    result = modloaders.install_fabric(
        cfg.game_path, args.game_version,
        loader_version=args.loader_version, progress=_progress)
    print(f"\nFabric 安装完成：{result.version_id}")
    print(f"启动：python -m mc_launcher launch {result.version_id}")
    return 0


def cmd_forge(args) -> int:
    from . import modloaders
    cfg = _config(args)
    if args.action == "list":
        for item in modloaders.list_forge_versions(args.game_version):
            print(f"{item['version']}\t{item.get('kind', '')}")
        return 0
    java = find_java(cfg.java_path)
    result = modloaders.install_forge(
        cfg.game_path, args.game_version, args.forge_version,
        java_path=java.path if java else cfg.java_path, progress=_progress)
    print(f"\nForge installer 已运行完成（退出码 {result}），"
          "请在版本列表中选择生成的 forge 版本启动。")
    return 0


def cmd_neoforge(args) -> int:
    from . import modloaders
    cfg = _config(args)
    if args.action == "list":
        for version in modloaders.list_neoforge_versions(args.game_version):
            print(version)
        return 0
    java = find_java(cfg.java_path)
    result = modloaders.install_neoforge(
        cfg.game_path, args.neoforge_version,
        java_path=java.path if java else cfg.java_path, progress=_progress)
    print(f"\nNeoForge installer 已运行完成（退出码 {result}），"
          "请在版本列表中选择生成的 neoforge 版本启动。")
    return 0


def cmd_quilt(args) -> int:
    from . import modloaders
    cfg = _config(args)
    if args.action == "list-loaders":
        loaders = modloaders.list_quilt_loaders(args.game_version)
        for item in loaders[:args.limit]:
            mark = "（稳定版）" if item.get("stable") else ""
            print(f"{item.get('version')}{mark}")
        return 0
    result = modloaders.install_quilt(
        cfg.game_path, args.game_version,
        loader_version=args.loader_version, progress=_progress)
    print(f"\nQuilt 安装完成：{result.version_id}")
    print(f"启动：python -m mc_launcher launch {result.version_id}")
    return 0


def cmd_optifine(args) -> int:
    from . import modloaders
    cfg = _config(args)
    if args.action == "list":
        entries = modloaders.list_optifine_versions(args.game_version)
        print("来源：BMCLAPI 镜像索引（OptiFine 官方无公开版本 API）")
        if not entries:
            print(f"Minecraft {args.game_version} 暂无 OptiFine。")
            return 1
        for e in entries[:args.limit]:
            mark = "（预览版）" if e["preview"] else ""
            print(f"{e['filename']}{mark}\t{e['forge']}")
        return 0
    java = find_java(cfg.java_path)
    path = modloaders.install_optifine(
        cfg.game_path, args.game_version, patch=args.patch,
        java_path=java.path if java else cfg.java_path,
        mode=args.mode, progress=_byte_progress)
    print(f"\nOptiFine 处理完成：{path}")
    if args.mode == "mods":
        print("已放入 mods/，请用 Forge 版启动（或把该目录用于隔离实例）。")
    else:
        print("安装器已运行，请在版本列表选择生成的 OptiFine 版本启动。")
    return 0


def cmd_liteloader(args) -> int:
    from . import modloaders
    cfg = _config(args)
    if args.action == "list":
        entries = modloaders.list_liteloader_versions()
        for e in entries:
            print(f"{e['game_version']}\t{e['version']}")
        print(modloaders.liteloader_instructions())
        return 0
    if args.action == "info":
        print(modloaders.liteloader_instructions(args.game_version or "1.12.2"))
        return 0
    result = modloaders.install_liteloader(
        cfg.game_path, args.game_version,
        loader_version=args.loader_version, progress=_progress)
    print(f"\nLiteLoader 安装完成：{result.version_id}")
    print(f"启动：python -m mc_launcher launch {result.version_id}")
    return 0


# ---------- v0.2：Mod / 资源包 / 光影 ----------
def _find_content(cfg, kind: str, name: str):
    from .content import list_content
    for item in list_content(cfg.game_path, kind):
        if item.name == name or item.path.name == name:
            return item
    return None


def cmd_mods(args) -> int:
    from . import content
    cfg = _config(args)
    if args.action == "check":
        from . import modcheck
        report = modcheck.check_mods(
            cfg.game_path,
            minecraft_version=getattr(args, "minecraft_version", None),
            loader_version=getattr(args, "loader_version", None))
        if getattr(args, "json", False):
            import json
            print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        else:
            print(modcheck.format_report(report))
        return 0 if report.ok else 1
    kind = getattr(args, "kind", "mods")
    if args.action == "list":
        items = content.list_content(cfg.game_path, kind)
        if not items:
            print(f"{KIND_LABELS[kind]}文件夹为空："
                  f"{content.content_dir(cfg.game_path, kind)}")
        for item in items:
            state = "启用" if item.enabled else "禁用"
            print(f"[{state}] {item.name}\t{item.size / 1024:.0f} KB")
        return 0
    if args.action == "import":
        dest = content.import_content(cfg.game_path, kind, Path(args.file))
        print(f"已导入：{dest}")
        return 0
    if args.action in ("toggle", "delete"):
        item = _find_content(cfg, kind, args.name)
        if item is None:
            print(f"找不到{KIND_LABELS[kind]}：{args.name}")
            return 1
        if args.action == "toggle":
            dest = content.toggle_content(item.path)
            print(f"已{'启用' if not dest.name.endswith('.disabled') else '禁用'}："
                  f"{dest.name}")
        else:
            content.delete_content(item.path)
            print(f"已删除：{item.name}")
        return 0
    if args.action == "search":
        hits = content.search_modrinth(
            args.query, game_version=args.game_version, loader=args.loader,
            project_type=args.type, limit=args.limit)
        if not hits:
            print("没有找到匹配的项目。")
        for hit in hits:
            print(f"{hit['slug']}\t{hit['title']}\t下载量 {hit.get('downloads', 0)}")
            if hit.get("description"):
                print(f"    {hit['description'][:100]}")
        return 0
    if args.action == "download":
        dest = content.download_modrinth(
            args.project, cfg.game_path, game_version=args.game_version,
            loader=args.loader, kind=content.modrinth_kind(args.type),
            progress=_byte_progress)
        print(f"\n下载完成：{dest}")
        return 0
    return 1


# ---------- v0.2：存档备份 ----------
def cmd_backup(args) -> int:
    from . import backup
    cfg = _config(args)
    if args.action == "list-worlds":
        worlds = backup.list_worlds(cfg.game_path)
        if not worlds:
            print("saves 文件夹里没有世界存档。")
        for world in worlds:
            print(f"{world['name']}\t{world['size'] / 1048576:.1f} MB")
        return 0
    if args.action == "create":
        path = backup.backup_world(cfg.game_path, args.world)
        print(f"备份完成：{path}")
        return 0
    if args.action == "list":
        backups = backup.list_backups(cfg.game_path)
        if not backups:
            print("暂无备份。")
        for item in backups:
            print(f"{item['name']}\t{item['size'] / 1048576:.1f} MB")
        return 0
    if args.action == "restore":
        path = backup.restore_backup(cfg.game_path, Path(args.file),
                                     overwrite=args.overwrite)
        print(f"恢复完成：{path}")
        return 0
    return 1


# ---------- v0.2：Java 自动下载 ----------
def cmd_java_download(args) -> int:
    from .java_download import download_java
    cfg = _config(args)
    runtimes = (Path(args.runtimes_dir) if args.runtimes_dir
                else cfg.game_path / "runtimes")
    java_path = download_java(args.major, runtimes, progress=_byte_progress)
    print(f"\nJava {args.major} 已就绪：{java_path}")
    cfg.java_path = str(java_path)
    cfg.save()
    print("已写入配置，下次启动自动使用。")
    return 0


# ---------- v0.2：多实例 ----------
def cmd_instances(args) -> int:
    from .instances import Instance, InstanceStore
    store = InstanceStore()
    if args.action == "list":
        active = store.active()
        if not store.list():
            print("暂无实例，用 instances add 创建。")
        for inst in store.list():
            mark = "（当前）" if active and active.name == inst.name else ""
            iso = "\t隔离" if getattr(inst, "isolated", False) else ""
            print(f"{inst.name}{mark}\t{inst.game_version}\t{inst.loader}"
                  f"\t{inst.memory_mb} MB{iso}")
        return 0
    if args.action == "add":
        inst = Instance(name=args.name, game_version=args.game_version or "",
                        loader=args.loader,
                        loader_version=args.loader_version or "",
                        game_dir=args.instance_dir or "",
                        memory_mb=args.memory or 2048,
                        isolated=bool(getattr(args, "isolated", False)))
        store.add(inst, overwrite=args.overwrite)
        print(f"实例已保存：{inst.name}")
        return 0
    if args.action == "remove":
        store.remove(args.name)
        print(f"实例已删除：{args.name}")
        return 0
    if args.action in ("detect", "import", "export-mrpack",
                       "export-script"):
        from . import porting
        cfg = _config(args)
        if args.action == "detect":
            candidates = porting.detect_import_source(args.path)
            if getattr(args, "json", False):
                import json as _json
                print(_json.dumps([c.to_dict() for c in candidates],
                                  ensure_ascii=False, indent=2))
            else:
                for i, candidate in enumerate(candidates):
                    print(f"{i}\t{candidate.summary()}")
                    for note in candidate.notes:
                        print(f"\t提示：{note}")
            return 0
        if args.action == "import":
            result = porting.import_instance(
                args.path, cfg.game_path, store=store,
                name=args.name, index=args.index,
                copy_content=not args.no_copy,
                include_saves=not args.no_saves,
                overwrite=args.overwrite)
            print(result.summary())
            return 0
        inst = store.get(args.name)
        if inst is None:
            print(f"实例不存在：{args.name}")
            return 1
        if args.action == "export-mrpack":
            info = porting.export_mrpack(
                inst, cfg.game_path, args.output,
                version_id=args.pack_version or "",
                include_saves=args.include_saves)
            print(f"已导出 mrpack：{info['path']}"
                  f"（overrides 文件 {info['files']} 个，"
                  f"依赖 {info['dependencies']}）")
            print(f"说明：{info['note']}")
            return 0
        info = porting.export_launch_script(
            inst, cfg.game_path, args.output,
            platform=args.platform or "", java_path=args.java or "")
        print(f"已导出启动脚本：{info['path']}"
              f"（{info['command_args']} 个参数）")
        print(f"说明：{info['note']}")
        return 0
    if args.action in ("isolate", "check"):
        from . import isolation
        cfg = _config(args)
        inst = store.get(args.name)
        if inst is None:
            print(f"实例不存在：{args.name}")
            return 1
        if args.action == "isolate":
            inst.isolated = not args.disable
            store.update(inst)
            report = isolation.ensure_isolation(
                inst, cfg.game_path, migrate=args.migrate)
        else:
            report = isolation.check_launch_consistency(
                inst, cfg.game_path, config_game_dir=cfg.game_path)
        print(report.summary())
        return 0 if report.ok else 1
    if args.action == "use":
        inst = store.set_active(args.name)
        cfg = LauncherConfig.load()
        cfg.selected_version = inst.version_id()
        cfg.loader = inst.loader
        cfg.loader_version = inst.loader_version
        cfg.memory_mb = inst.memory_mb
        if inst.game_dir:
            cfg.game_dir = inst.game_dir
        if inst.java_path:
            cfg.java_path = inst.java_path
        cfg.save()
        print(f"已切换到实例：{inst.name}（版本 {inst.version_id()}）")
        return 0
    return 1


# ---------- 服务器列表 / 延迟 ----------
def cmd_servers(args) -> int:
    import json as _json
    from . import servers as srv
    store = srv.ServerStore()
    cfg = _config(args)
    if args.action == "list":
        entries = store.list(group=getattr(args, "group", None))
        if not entries:
            print("暂无收藏服务器，用 servers add 名称 地址 添加。")
            return 0
        if args.ping:
            statuses = srv.ping_many([e.address for e in entries],
                                     timeout=args.timeout)
            for entry, status in zip(entries, statuses):
                group = f"[{entry.group}] " if entry.group else ""
                print(f"{group}{entry.name}\t{status.summary()}")
                if status.motd and "\n" in status.motd:
                    print("    " + status.motd.replace("\n", "\n    "))
        else:
            for entry in entries:
                group = f"[{entry.group}] " if entry.group else ""
                print(f"{group}{entry.name}\t{entry.address}")
        return 0
    if args.action == "add":
        entry = store.add(args.name, args.address,
                          overwrite=args.overwrite,
                          group=getattr(args, "group", "") or "")
        print(f"已收藏：{entry.name}（{entry.address}）"
              + (f" 分组={entry.group}" if entry.group else ""))
        return 0
    if args.action == "remove":
        entry = store.remove(args.name)
        print(f"已删除收藏：{entry.name}（{entry.address}）")
        return 0
    if args.action == "groups":
        groups = store.groups()
        if args.json:
            print(_json.dumps(groups, ensure_ascii=False, indent=2))
        elif not groups:
            print("暂无收藏服务器。")
        else:
            for item in groups:
                print(f"{item['group'] or '（未分组）'}\t{item['count']} 个")
        return 0
    if args.action == "group":
        entry = store.set_group(args.name, args.group)
        print(f"{entry.name} 已归入分组：{entry.group or '（未分组）'}")
        return 0
    if args.action == "sort":
        entries = store.sort(args.key, reverse=args.reverse)
        for entry in entries:
            print(f"{entry.name}\t{entry.address}")
        return 0
    if args.action == "move":
        store.move(args.name, args.delta)
        print(f"已移动：{args.name}")
        return 0
    if args.action == "export":
        path = store.export_json(args.path)
        print(f"已导出 {len(store.list())} 个收藏到 {path}")
        return 0
    if args.action == "import":
        result = store.import_json(args.path, overwrite=args.overwrite)
        print(f"导入完成：新增/覆盖 {result['imported']} 个，"
              f"跳过 {result['skipped']} 个。")
        return 0
    if args.action in ("export-dat", "import-dat"):
        from . import lan
        path = Path(args.path).expanduser() if args.path \
            else lan.servers_dat_path(cfg.game_path)
        if args.action == "export-dat":
            entries = store.list()
            lan.write_servers_dat(entries, path,
                                  backup=not args.no_backup)
            print(f"已导出 {len(entries)} 个服务器到游戏 {path}"
                  "（已有文件已自动备份为 servers.dat.bak-*；"
                  "分组信息游戏不支持，不写入 servers.dat）。")
        else:
            result = lan.import_servers_dat(
                store, path, overwrite=args.overwrite)
            print(f"从 {path} 导入：新增/覆盖 {result['imported']} 个，"
                  f"跳过 {result['skipped']} 个。")
        return 0
    if args.action == "ping":
        targets = args.addresses or [e.address for e in store.list()]
        if not targets:
            print("请给出服务器地址，或先收藏服务器。")
            return 1
        ok = 0
        for status in srv.ping_many(targets, timeout=args.timeout):
            print(status.summary())
            if status.online:
                ok += 1
                if status.player_sample:
                    print("    在线玩家（样本）：" + "、".join(status.player_sample))
                if status.motd:
                    print("    " + status.motd.replace("\n", "\n    "))
        return 0 if ok else 1
    return 1


# ---------- 崩溃日志分析 ----------
def cmd_crash(args) -> int:
    from . import crash
    cfg = _config(args)
    if args.action == "list":
        files = crash.list_crash_files(cfg.game_path, limit=args.limit)
        if not files:
            print(f"在 {cfg.game_path} 下没找到崩溃报告或日志。")
            return 1
        for item in files:
            print(item.label())
        return 0
    # analyze：给文件分析该文件，不给则分析最新崩溃报告/latest.log
    if args.file:
        report = crash.analyze_file(Path(args.file).expanduser())
    else:
        report = crash.analyze_latest(cfg.game_path)
    if args.json:
        import json
        from dataclasses import asdict
        print(json.dumps(asdict(report), ensure_ascii=False, indent=2))
    else:
        print(crash.format_report(report))
    return 0



# ---------- 截图 ----------
def cmd_screenshots(args) -> int:
    from . import screenshots as shots
    cfg = _config(args)
    if args.action == "list":
        items = shots.list_screenshots(cfg.game_path)
        if args.json:
            import json
            print(json.dumps([i.to_dict() for i in items],
                             ensure_ascii=False, indent=2))
            return 0
        if not items:
            print(f"暂无截图：{shots.screenshots_dir(cfg.game_path)}")
        for item in items:
            print(item.label())
        return 0
    if args.action == "delete":
        item = shots.find_screenshot(cfg.game_path, args.name)
        target = item.path if item else args.name
        deleted = shots.delete_screenshot(cfg.game_path, target)
        print(f"已删除截图：{deleted.name}")
        return 0
    if args.action == "open-dir":
        directory = shots.open_screenshots_dir(cfg.game_path)
        print(f"已打开截图目录：{directory}")
        return 0
    return 1


# ---------- 游戏设置 options.txt ----------
def cmd_options(args) -> int:
    from . import options as opts
    cfg = _config(args)
    options = opts.load_options(cfg.game_path)
    if args.action == "list":
        if args.all:
            rows = [(key, value, "") for key, value in options.items()]
        else:
            rows = []
            for spec in opts.KNOWN_OPTIONS:
                value = options.get(spec.key)
                rows.append((spec.key,
                             value if value is not None
                             else f"（未设置，默认 {spec.default}）",
                             spec.label))
        if args.json:
            import json
            print(json.dumps(
                [{"key": k, "value": v, "label": label}
                 for k, v, label in rows], ensure_ascii=False, indent=2))
            return 0
        for key, value, label in rows:
            print(f"{key}\t{value}" + (f"\t{label}" if label else ""))
        return 0
    if args.action == "get":
        value = options.get(args.key)
        if value is None:
            spec = opts.SPECS_BY_KEY.get(args.key)
            hint = f"（常用设置默认值 {spec.default}）" if spec else ""
            print(f"{args.key} 未设置{hint}")
            return 1
        if args.json:
            import json
            print(json.dumps({"key": args.key, "value": value,
                              "typed": options.get_typed(args.key)},
                             ensure_ascii=False, indent=2))
        else:
            print(value)
        return 0
    if args.action == "set":
        old, formatted, made_backup = opts.set_option(
            cfg.game_path, args.key, args.value)
        if args.json:
            import json
            print(json.dumps({"key": args.key, "old": old,
                              "value": formatted,
                              "backup": str(made_backup) if made_backup else None},
                             ensure_ascii=False, indent=2))
        else:
            print(f"{args.key}: {old if old is not None else '（未设置）'}"
                  f" -> {formatted}")
            if made_backup:
                print(f"原设置已备份：{made_backup}")
        return 0
    return 1



# ---------- 数据包 ----------
def cmd_datapacks(args) -> int:
    from . import datapacks as dp
    cfg = _config(args)
    if args.action == "worlds":
        worlds = dp.list_worlds(cfg.game_path)
        if args.json:
            import json
            print(json.dumps(
                [{"name": w["name"], "size": w["size"],
                  "modified": w["modified"]} for w in worlds],
                ensure_ascii=False, indent=2))
            return 0
        if not worlds:
            print("saves 文件夹里没有世界存档。")
        for world in worlds:
            print(f"{world['name']}\t{world['size'] / 1048576:.1f} MB")
        return 0
    if args.action == "list":
        items = dp.list_datapacks(cfg.game_path, args.world)
        if args.json:
            import json
            print(json.dumps([i.to_dict() for i in items],
                             ensure_ascii=False, indent=2))
            return 0
        if not items:
            print(f"世界「{args.world}」暂无数据包："
                  f"{dp.datapacks_dir(cfg.game_path, args.world)}")
        for item in items:
            print(item.label())
        return 0
    if args.action == "import":
        dest = dp.import_datapack(cfg.game_path, args.world, Path(args.file))
        print(f"已导入数据包到世界「{args.world}」：{dest.name}")
        return 0
    if args.action in ("enable", "disable", "delete"):
        item = dp.find_datapack(cfg.game_path, args.world, args.name)
        if item is None:
            print(f"世界「{args.world}」里找不到数据包：{args.name}")
            return 1
        if args.action == "delete":
            dp.delete_datapack(cfg.game_path, args.world, item)
            print(f"已删除数据包：{item.name}")
        else:
            dest = dp.set_datapack_enabled(
                cfg.game_path, args.world, item,
                enabled=args.action == "enable")
            print(f"已{'启用' if args.action == 'enable' else '禁用'}"
                  f"数据包：{dest.name}")
        return 0
    return 1


# ---------- v0.7：整合包 ----------
def cmd_modpack(args) -> int:
    from . import modpack as mp
    cfg = _config(args)
    if args.action == "info":
        info = mp.parse_modpack(Path(args.file))
        if args.json:
            import json
            print(json.dumps(info.to_dict(), ensure_ascii=False, indent=2))
            return 0
        print(f"格式：{info.format}")
        print(f"名称：{info.name}  版本：{info.version or '未知'}")
        if info.summary:
            print(f"简介：{info.summary}")
        if info.author:
            print(f"作者：{info.author}")
        print(f"Minecraft：{info.minecraft_version or '未知'}  "
              f"加载器：{info.loader} {info.loader_version}")
        client = info.client_files()
        print(f"文件：共 {len(info.files)} 个（客户端需 "
              f"{len(client)} 个，其中可直链下载 "
              f"{sum(1 for f in client if f.downloads)} 个）")
        if info.overrides_dirs:
            print(f"overrides：{', '.join(info.overrides_dirs)}")
        if info.format == "curseforge" and any(
                not f.downloads for f in client):
            print("提示：CurseForge 文件无直链，需 API key"
                  "（环境变量 CURSEFORGE_API_KEY）才能自动下载，"
                  "否则安装时生成待下载清单。")
        return 0
    # install / import
    from .java_detect import find_java
    java = find_java(cfg.java_path)
    result = mp.install_modpack(
        Path(args.file), cfg.game_path,
        instance_name=args.name, install_loader=not args.no_loader,
        java_path=java.path if java else cfg.java_path,
        memory_mb=args.memory or cfg.memory_mb,
        workers=cfg.download_threads, source=cfg.download_source,
        curseforge_api_key=mp.curseforge_api_key_from_env(),
        progress=_progress)
    print()
    print(result.summary())
    print(f"启动：先在实例页签切换到「{result.instance.name}」，"
          "或用该实例的游戏目录启动对应版本。")
    return 0


# ---------- v0.8：下载源 / 文件修复 ----------
def cmd_download(args) -> int:
    cfg = _config(args)
    if args.action == "source":
        if args.value:
            cfg.download_source = args.value
            cfg.validate()
            cfg.save()
            from .download import set_download_source
            set_download_source(cfg.download_source)
            print(f"下载源已切换为：{cfg.download_source}"
                  f"{'（BMCLAPI 镜像）' if cfg.download_source == 'bmclapi' else '（官方）'}")
        else:
            print(f"当前下载源：{cfg.download_source}"
                  f"{'（BMCLAPI 镜像）' if cfg.download_source == 'bmclapi' else '（官方）'}，"
                  f"并发线程：{cfg.download_threads}")
            print("切换：python -m mc_launcher download source bmclapi|official")
        return 0
    if args.action == "file":
        from .download import download_file
        dest = download_file(args.url, Path(args.dest), sha1=args.sha1,
                             sha512=args.sha512, progress=_byte_progress,
                             source=cfg.download_source)
        print(f"\n已下载：{dest}（{dest.stat().st_size} 字节）")
        return 0
    return 1


def cmd_repair(args) -> int:
    from .installer import repair_version
    cfg = _config(args)
    report = repair_version(
        args.version, cfg.game_path, progress=_progress,
        include_assets=not args.skip_assets, dry_run=args.dry_run,
        workers=cfg.download_threads, source=cfg.download_source)
    if args.json:
        import json
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print()
        print(report.summary())
        for entry in report.needs_repair[:50]:
            label = "缺失" if entry.status == "missing" else "损坏/不符"
            print(f"  [{label}] {entry.item.label or entry.item.dest.name}"
                  f"（{entry.item.kind or 'file'}）")
        if len(report.needs_repair) > 50:
            print(f"  …另有 {len(report.needs_repair) - 50} 个")
        if args.dry_run and report.needs_repair:
            print("dry-run 未下载任何文件；去掉 --dry-run 即自动修复。")
    return 0 if report.healthy or not args.dry_run else 1


def cmd_account(args) -> int:
    from .accounts import Account, AccountStore
    cfg = _config(args)
    store = AccountStore()
    if args.action == "list":
        active = store.active()
        if not store.list():
            print("暂无账户档案。用 account add-microsoft 或 "
                  "account add-authlib 添加。")
        for account in store.list():
            mark = "（当前）" if active and active.id == account.id else ""
            print(f"{account.id}\t{account.label()}{mark}\t{account.uuid}")
        print("说明：token 只存系统 keyring（无 keyring 不持久化），"
              "accounts.json 不含 token/密码。")
        return 0
    if args.action == "add-microsoft":
        auth = MicrosoftAuth(cfg.effective_client_id())

        def show_code(dc) -> None:
            print(f"请在浏览器打开 {dc.verification_uri}，"
                  f"输入代码：{dc.user_code}（等待登录…）")
        profile = auth.login_with_device_code(show_code)
        account = store.add(Account(kind="microsoft",
                                    display_name=profile.name,
                                    uuid=profile.uuid))
        print(f"账户已添加：{account.label()}（id={account.id}）")
        return 0
    if args.action == "add-authlib":
        from . import authlib
        import getpass
        client = authlib.YggdrasilClient(args.server)
        print(client.fetch_metadata().summary())
        password = getpass.getpass("外置登录密码（不保存）：")
        session = client.authenticate(args.username, password)
        profile = session.to_auth_profile(role=args.role)
        account = store.add(Account(
            kind="authlib", display_name=profile.name, uuid=profile.uuid,
            username=args.username, server_url=client.server_url))
        import json as _json
        saved = store.tokens.save_refresh_token(_json.dumps({
            "access_token": session.access_token,
            "client_token": session.client_token}), key=account.token_key)
        print(f"账户已添加：{account.label()}（id={account.id}）")
        if not saved:
            print("提示：未安装 keyring，登录 token 不会保存，"
                  "下次启动需重新输入密码。")
        return 0
    if args.action == "use":
        account = store.set_active(args.key)
        print(f"当前账户：{account.label()}")
        return 0
    if args.action == "remove":
        account = store.remove(args.key)
        if account is None:
            print(f"账户不存在：{args.key}")
            return 1
        print(f"账户已删除（keyring token 一并清除）：{account.label()}")
        return 0
    return 1


def _skin_client(cfg):
    """登录当前 Microsoft 账户（或默认流程）拿 token 建 SkinClient。"""
    from .accounts import AccountStore, SkinClient
    account = AccountStore().active()
    if account is not None and account.kind == "authlib":
        raise AuthError("当前账户是外置登录，皮肤/披风请到其服务器"
                        "网站修改；或先 account use 切到 Microsoft 账户。")
    if account is not None:
        profile, _ = _login_account(cfg, account)
    else:
        profile = _login(cfg)
    return SkinClient(profile.access_token), profile


def _print_skin_profile(info: dict) -> None:
    print(f"角色：{info['name']}（{info['id']}）")
    skin = info.get("active_skin")
    print(f"当前皮肤：{skin['variant']} {skin['url']}" if skin
          else "当前皮肤：默认")
    cape = info.get("active_cape")
    print(f"当前披风：{cape['alias'] or cape['id']}" if cape
          else "当前披风：无（已隐藏/未装备）")
    if info["capes"]:
        print("可用披风：")
        for item in info["capes"]:
            mark = "（当前）" if item["state"] == "ACTIVE" else ""
            print(f"  {item['id']}\t{item['alias']}{mark}")


def cmd_skin(args) -> int:
    cfg = _config(args)
    client, _profile = _skin_client(cfg)
    if args.action == "show":
        info = client.get_profile()
        _print_skin_profile(info)
        if args.preview:
            skin = info.get("active_skin")
            if not skin or not skin["url"]:
                print("无自定义皮肤，无预览图可下载。")
                return 1
            data = client.download_preview(skin["url"])
            dest = Path(args.preview)
            dest.write_bytes(data)
            print(f"皮肤预览图已保存：{dest}（{len(data)} 字节）")
        return 0
    if args.action == "upload":
        _print_skin_profile(client.upload_skin_file(args.file, args.variant))
        print("皮肤已更换。")
        return 0
    if args.action == "url":
        _print_skin_profile(client.set_skin_url(args.url, args.variant))
        print("皮肤已更换。")
        return 0
    if args.action == "reset":
        _print_skin_profile(client.reset_skin())
        print("皮肤已重置为默认。")
        return 0
    if args.action == "cape":
        _print_skin_profile(client.set_cape(args.cape_id))
        print("披风已切换。")
        return 0
    if args.action == "hide-cape":
        _print_skin_profile(client.hide_cape())
        print("披风已隐藏。")
        return 0
    return 1


def cmd_authlib(args) -> int:
    from . import authlib
    cfg = _config(args)
    if args.action == "metadata":
        meta = authlib.YggdrasilClient(args.server).fetch_metadata()
        print(meta.summary())
        if meta.skin_domains:
            print("皮肤域名白名单：" + "、".join(meta.skin_domains))
        return 0
    if args.action == "download":
        artifact = authlib.fetch_latest_artifact()
        print(f"authlib-injector 最新版 {artifact['version']}"
              f"（sha256 {artifact['sha256'][:16]}…）")
        jar = authlib.download_authlib_injector(
            cfg.game_path, artifact=artifact, progress=_byte_progress)
        print(f"\n已就绪：{jar}")
        return 0
    if args.action == "login":
        # 仅验证登录并列角色，不保存密码；token 存 keyring 需 add-authlib
        import getpass
        client = authlib.YggdrasilClient(args.server)
        print(client.fetch_metadata().summary())
        password = getpass.getpass("外置登录密码（不保存）：")
        session = client.authenticate(args.username, password)
        print("登录成功，角色："
              + "、".join(p["name"] for p in session.profiles))
        print("保存为账户：python -m mc_launcher account add-authlib "
              f"{args.server} {args.username}")
        return 0
    if args.action == "validate":
        from .accounts import AccountStore
        store = AccountStore()
        account = store.get(args.key) if args.key else store.active()
        if account is None or account.kind != "authlib":
            print("请指定外置登录账户（account list 查看）。")
            return 1
        saved = store.tokens.load_refresh_token(key=account.token_key)
        if not saved:
            print("keyring 里没有该账户 token（未安装 keyring 或已清除），"
                  "启动时会重新密码登录。")
            return 1
        import json as _json
        data = _json.loads(saved)
        ok = authlib.YggdrasilClient(account.server_url).validate(
            data["access_token"], data.get("client_token", ""))
        print(f"{account.label()} token {'有效' if ok else '已失效，启动时将刷新/重新登录'}")
        return 0 if ok else 1
    return 1


# ---------- v0.12：首页 / 主题 / 日志 / 清理 / 下载记录 ----------
def cmd_home(args) -> int:
    from . import experience
    cfg = _config(args)
    dashboard = experience.build_dashboard(
        cfg, online_announcement=args.online)
    if args.json:
        import json as _json
        print(_json.dumps(dashboard.to_dict(), ensure_ascii=False,
                          indent=2))
    else:
        print(dashboard.summary())
    return 0


def cmd_theme(args) -> int:
    from . import experience
    cfg = LauncherConfig.load()
    theme = experience.Theme.from_config(cfg)
    if args.action == "show":
        print(f"主题模式：{theme.mode}（system 跟随系统 / light 浅色 / dark 深色）")
        print(f"强调色：{theme.accent}")
        print(f"背景图：{theme.background_image or '（未设置）'}")
        print("强调色预设：" + "、".join(
            f"{name} {value}" for name, value
            in experience.ACCENT_PRESETS.items()))
        return 0
    if args.mode:
        theme.mode = args.mode
    if args.accent:
        theme.accent = args.accent
    if args.background is not None:
        theme.background_image = "" if args.background in ("", "none") \
            else args.background
    theme.apply_to_config(cfg)
    cfg.save()
    print(f"主题已保存：{theme.mode}，强调色 {theme.accent}，"
          f"背景图 {theme.background_image or '（未设置）'}"
          "（GUI 重启或在首页应用后生效）")
    return 0


def cmd_logs(args) -> int:
    from . import experience
    cfg = _config(args)
    if args.action == "list":
        logs = experience.list_logs(cfg.game_path)
        if not logs:
            print("暂无日志（游戏目录 logs/crash-reports 为空）。")
        for entry in logs:
            print(f"{entry.summary()}\t{entry.path}")
        return 0
    if args.action == "show":
        for line in experience.read_log(
                args.path, tail_lines=args.tail,
                keyword=args.keyword or "", level=args.level or ""):
            print(line)
        return 0
    info = experience.export_log(
        args.path, args.output, keyword=args.keyword or "",
        level=args.level or "")
    print(f"已导出脱敏日志：{info['path']}（{info['lines']} 行）")
    return 0


def cmd_cleanup(args) -> int:
    from . import experience
    cfg = _config(args)
    scan = experience.scan_cleanup(cfg.game_path,
                                   older_than_days=args.days)
    print(scan.summary())
    for item in scan.items[:args.limit]:
        print(f"  {item.summary()}")
    if len(scan.items) > args.limit:
        print(f"  …另有 {len(scan.items) - args.limit} 项")
    if args.action == "scan":
        print("只扫描未删除；确认后用 cleanup clean --yes 删除"
              "（仅限旧日志/崩溃报告/.part/缓存，存档与版本文件不受影响）。")
        return 0
    if not args.yes:
        print("未加 --yes，不删除任何文件。")
        return 1
    result = experience.clean_items(
        [item.path for item in scan.items], cfg.game_path)
    print(f"已删除 {len(result['deleted'])} 项，释放 "
          f"{experience.human_size(result['freed_bytes'])}"
          + (f"；拒绝 {len(result['refused'])} 项（受保护/越界）"
             if result["refused"] else ""))
    return 0


def cmd_downloads(args) -> int:
    from . import experience
    registry = experience.DownloadTaskRegistry()
    if args.action == "clear":
        registry.clear()
        print("下载任务记录已清空。")
        return 0
    batches = registry.batches()
    if not batches:
        print("暂无下载任务记录（安装版本/整合包/修复后自动记录）。")
        return 0
    for batch in batches[:args.limit]:
        print(batch.summary())
        if args.detail:
            for task in batch.tasks[:50]:
                mark = {"done": "✓", "skipped": "跳过", "failed": "✗",
                        "cancelled": "取消"}.get(task["status"],
                                                 task["status"])
                print(f"    [{mark}] {task['label']}"
                      + (f"  {task['error']}" if task["error"] else ""))
    return 0



# ---------- v0.13：世界与玩家 ----------
def cmd_world(args) -> int:
    import json as _json
    from . import worlds
    cfg = _config(args)
    if args.action == "list":
        items = worlds.list_worlds(cfg.game_path)
        if args.json:
            out = []
            for item in items:
                entry = {"name": item["name"],
                         "size": item["size"],
                         "modified": item["modified"]}
                try:
                    info = worlds.world_info(cfg.game_path, item["name"])
                    entry.update({"level_name": info.level_name,
                                  "seed": info.seed,
                                  "version": info.version_name,
                                  "game_type": info.game_type_label})
                except Exception as exc:
                    entry["error"] = str(exc)
                out.append(entry)
            print(_json.dumps(out, ensure_ascii=False, indent=2))
            return 0
        if not items:
            print("saves 文件夹里没有世界存档。")
        for item in items:
            line = f"{item['name']}\t{item['size'] / 1048576:.1f} MB"
            try:
                info = worlds.world_info(cfg.game_path, item["name"])
                line += (f"\t{info.version_name or '?'}"
                         f"\t{info.game_type_label}"
                         + (f"\t种子 {info.seed}"
                            if info.seed is not None else ""))
            except Exception as exc:
                line += f"\t（level.dat 解析失败：{exc}）"
            print(line)
        return 0
    if args.action == "info":
        info = worlds.world_info(cfg.game_path, args.world)
        print(_json.dumps(info.to_dict(), ensure_ascii=False, indent=2)
              if args.json else info.summary())
        return 0
    if args.action == "stats":
        stats = worlds.player_stats(cfg.game_path, args.world)
        print(_json.dumps(stats, ensure_ascii=False, indent=2)
              if args.json else worlds.format_player_stats(stats))
        return 0
    if args.action == "copy":
        result = worlds.copy_world(cfg.game_path, args.world,
                                   args.new_name)
        print(f"已复制世界：{result['source']} → {result['world']}"
              + ("（level.dat 世界名已同步）"
                 if result["level_name_updated"] else ""))
        return 0
    if args.action == "rename":
        result = worlds.rename_world(cfg.game_path, args.world,
                                     args.new_name)
        print(f"已重命名世界：{result['source']} → {result['world']}"
              + ("（level.dat 世界名已同步）"
                 if result["level_name_updated"]
                 else "（警告：level.dat 世界名同步失败，"
                      "游戏内可能仍显示旧名）"))
        return 0
    if args.action == "delete":
        result = worlds.delete_world(
            cfg.game_path, args.world, confirm=args.yes,
            backup_first=not args.no_backup)
        print(f"已删除世界：{result['world']}"
              + (f"（删除前备份：{result['backup_path']}）"
                 if result["backup_path"] else "（未备份）"))
        return 0
    return 1


# ---------- v0.14：JVM/性能/进程/时长 ----------
def cmd_jvm(args) -> int:
    import json as _json
    from . import performance
    cfg = _config(args)
    java_major = getattr(args, "java_major", None)
    if java_major is None and args.action in ("show", "set"):
        java = find_java(cfg.java_path)
        java_major = java.major if java else None
    if args.action == "presets":
        for name, info in performance.PRESETS.items():
            mark = "（当前）" if cfg.jvm_preset == name else ""
            print(f"{name}\t{info['label']}{mark}\t{info['description']}")
        return 0
    if args.action == "show":
        summary = performance.preset_summary(
            cfg.jvm_preset, java_major, cfg.memory_mb)
        if args.json:
            print(_json.dumps(summary, ensure_ascii=False, indent=2))
            return 0
        print(f"当前 JVM 预设：{summary['preset']}（{summary['label']}）")
        print(summary["description"])
        print(f"分配内存：{cfg.memory_mb} MB"
              + (f"，Java {java_major}" if java_major else ""))
        print("预设参数：" + (" ".join(summary["args"]) or "（无）"))
        for warning in summary["warnings"]:
            print(f"提示：{warning}")
        return 0
    if args.action == "set":
        cfg.jvm_preset = performance.normalize_preset(args.preset)
        if args.memory_auto:
            mem = performance.system_memory()
            rec = performance.recommend_memory(
                mem.get("total_mb"), mem.get("available_mb"),
                performance.count_mods(cfg.game_path))
            cfg.memory_mb = rec["recommended_mb"]
            print(rec["reason"])
        cfg.validate()
        # 只持久化预设与内存，不把 --game-dir 等临时参数写进配置
        saved = LauncherConfig.load()
        saved.jvm_preset = cfg.jvm_preset
        saved.memory_mb = cfg.memory_mb
        saved.save()
        summary = performance.preset_summary(
            cfg.jvm_preset, java_major, cfg.memory_mb)
        print(f"JVM 预设已保存：{summary['preset']}（{summary['label']}），"
              f"内存 {cfg.memory_mb} MB，下次启动生效。")
        for warning in summary["warnings"]:
            print(f"提示：{warning}")
        return 0
    if args.action == "recommend":
        mem = performance.system_memory()
        mods = args.mods if args.mods is not None else \
            performance.count_mods(cfg.game_path)
        rec = performance.recommend_memory(
            mem.get("total_mb"), mem.get("available_mb"), mods)
        if args.json:
            print(_json.dumps(rec, ensure_ascii=False, indent=2))
        else:
            print(f"系统内存：总 {mem.get('total_mb') or '未知'} MB，"
                  f"可用 {mem.get('available_mb') or '未知'} MB；"
                  f"Mod {mods} 个；当前分配 {cfg.memory_mb} MB。")
            print(rec["reason"] + "（jvm set <预设> --auto-memory 应用）")
        return 0
    if args.action == "check":
        report = performance.prelaunch_check(
            cfg, args.version or cfg.selected_version,
            include_assets=args.full_assets)
        print(_json.dumps(report.to_dict(), ensure_ascii=False, indent=2)
              if args.json else report.summary())
        return 0 if report.ok else 1
    return 1


def cmd_process(args) -> int:
    import json as _json
    from . import performance
    registry = performance.ProcessRegistry()
    if args.action == "list":
        records = registry.records()
        if args.json:
            print(_json.dumps([r.to_dict() for r in records],
                              ensure_ascii=False, indent=2))
            return 0
        if not records:
            print("没有正在运行的游戏进程（本启动器启动的）。")
        for record in records:
            print(record.summary())
        return 0
    if args.action == "kill":
        result = registry.kill(args.pid, force=args.force,
                               confirm=args.yes)
        print(result["detail"] + f"（PID {result['pid']}）")
        return 0 if result["killed"] else 1
    return 1


def cmd_playtime(args) -> int:
    import json as _json
    from . import performance
    summary = performance.playtime_summary()
    print(_json.dumps(summary, ensure_ascii=False, indent=2)
          if args.json else performance.format_playtime(summary))
    return 0



# ---------- v0.15 更新 / 快捷方式 / 语言 ----------
def cmd_update(args) -> int:
    import json as _json
    from . import updater
    cfg = _config(args)
    result = updater.check_for_update(force=args.force)
    if args.json:
        print(_json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(result.summary(cfg.language))
    return 0 if result.source != "none" else 1


def cmd_shortcut(args) -> int:
    from . import shortcuts
    cfg = _config(args)
    if args.url:
        result = shortcuts.create_url_shortcut(
            args.name, args.url, dest_dir=args.dest,
            overwrite=args.overwrite)
    else:
        result = shortcuts.create_shortcut(
            name=args.name, instance=args.instance or "",
            server=args.server or "", version=args.version or "",
            dest_dir=args.dest, overwrite=args.overwrite)
    from .i18n import t
    print(t("shortcut_created", cfg.language, path=result.path))
    if result.note:
        print(result.note)
    print("命令：" + " ".join(result.command))
    return 0


def cmd_language(args) -> int:
    import json as _json
    from . import i18n
    cfg = _config(args)
    if args.action == "set":
        cfg.language = i18n.normalize_language(args.language)
        cfg.save()
        print(f"界面语言已设为 {cfg.language}"
              f"（{i18n.LANGUAGES[cfg.language]}），GUI 重启后生效。")
        print(i18n.t("coverage_note", cfg.language))
        return 0
    if args.json:
        print(_json.dumps({"language": cfg.language,
                           "coverage": i18n.coverage()},
                          ensure_ascii=False, indent=2))
    else:
        print(f"当前语言：{cfg.language}（{i18n.LANGUAGES[cfg.language]}）")
        print(i18n.t("coverage_note", cfg.language))
    return 0


# ---------- v0.16 联机助手 ----------
def cmd_lan(args) -> int:
    import json as _json
    from . import lan
    cfg = _config(args)
    if args.action == "discover":
        try:
            worlds = lan.discover_lan_worlds(timeout=args.timeout)
        except lan.LanError as exc:
            print(str(exc))
            return 1
        if args.json:
            print(_json.dumps([w.to_dict() for w in worlds],
                              ensure_ascii=False, indent=2))
        elif not worlds:
            from .i18n import t
            print(t("lan_none", cfg.language))
        else:
            for world in worlds:
                print(world.summary())
            print("加入：python -m mc_launcher launch <版本> "
                  "--server <上方地址>（或 GUI 联机页一键加入）")
        return 0
    if args.action == "direct":
        result = lan.direct_connect(
            args.address, game_version=args.game_version or "",
            timeout=args.timeout, ping=not args.no_ping)
        if args.json:
            print(_json.dumps(result.to_dict(),
                              ensure_ascii=False, indent=2))
        else:
            print(result.summary())
        return 0
    if args.action == "p2p":
        print(lan.P2P_FEASIBILITY)
        return 0
    return 1



def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="aetheris",
                                     description="Aetheris 启动器：Minecraft Java 版全平台启动器（正版登录）")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--game-dir", help="游戏目录（默认各平台 .minecraft）")
    common.add_argument("--memory", type=int, help="分配内存 MB")
    common.add_argument("--java", help="Java 可执行文件路径")
    common.add_argument("--client-id", help="Azure 应用 Client ID")
    common.add_argument("--source", choices=["official", "bmclapi"],
                        help="下载源：官方 / BMCLAPI 镜像")
    common.add_argument("--threads", type=int,
                        help="并发下载线程数（默认配置值，初始 8）")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("list-versions", parents=[common], help="列出官方版本")
    p.add_argument("--snapshots", action="store_true", help="包含快照版")
    p.add_argument("--limit", type=int, default=30)
    p.add_argument("--offline", action="store_true", help="只用本地缓存")
    p.add_argument("--refresh", action="store_true", help="强制联网刷新")
    p.set_defaults(func=cmd_list_versions)

    p = sub.add_parser("install", parents=[common], help="下载安装某版本")
    p.add_argument("version")
    p.add_argument("--skip-assets", action="store_true", help="跳过 assets（仅调试）")
    p.set_defaults(func=cmd_install)

    p = sub.add_parser("launch", parents=[common], help="登录并启动游戏")
    p.add_argument("version", nargs="?",
                   help="游戏版本（省略则按 --instance/已选版本）")
    p.add_argument("--dry-run", action="store_true", help="只打印启动命令（隐藏 token）")
    p.add_argument("--install", action="store_true", help="未安装时先自动安装")
    p.add_argument("--server", help="启动后直连服务器（收藏名或 host[:port]）")
    p.add_argument("--instance", help="按实例启动（隔离实例用独立 gameDir）")
    p.add_argument("--account", help="账户档案 id/角色名（Microsoft/外置登录）")
    p.add_argument("--role", help="外置登录多角色时选择角色名")
    p.set_defaults(func=cmd_launch)

    p = sub.add_parser("java", parents=[common], help="检测 Java")
    p.set_defaults(func=cmd_java)

    p = sub.add_parser("login", parents=[common], help="Microsoft 正版登录测试")
    p.set_defaults(func=cmd_login)

    # --- Fabric / Forge / NeoForge ---
    p = sub.add_parser("fabric", parents=[common], help="Fabric 加载器")
    fsub = p.add_subparsers(dest="action", required=True)
    fp = fsub.add_parser("list-loaders", parents=[common], help="列出 loader 版本")
    fp.add_argument("--game-version")
    fp.add_argument("--limit", type=int, default=20)
    fp = fsub.add_parser("install", parents=[common], help="为某游戏版本安装 Fabric")
    fp.add_argument("game_version")
    fp.add_argument("--loader-version", help="默认最新稳定版")
    p.set_defaults(func=cmd_fabric)

    p = sub.add_parser("forge", parents=[common], help="Forge 加载器")
    fsub = p.add_subparsers(dest="action", required=True)
    fp = fsub.add_parser("list", parents=[common], help="查询 Forge 版本")
    fp.add_argument("game_version")
    fp = fsub.add_parser("install", parents=[common],
                         help="下载并运行 Forge installer（需要 Java）")
    fp.add_argument("game_version")
    fp.add_argument("forge_version")
    p.set_defaults(func=cmd_forge)

    p = sub.add_parser("neoforge", parents=[common], help="NeoForge 加载器")
    fsub = p.add_subparsers(dest="action", required=True)
    fp = fsub.add_parser("list", parents=[common], help="查询 NeoForge 版本")
    fp.add_argument("game_version")
    fp = fsub.add_parser("install", parents=[common],
                         help="下载并运行 NeoForge installer（需要 Java）")
    fp.add_argument("neoforge_version")
    p.set_defaults(func=cmd_neoforge)

    p = sub.add_parser("quilt", parents=[common], help="Quilt 加载器")
    qsub = p.add_subparsers(dest="action", required=True)
    qp = qsub.add_parser("list-loaders", parents=[common], help="列出 loader 版本")
    qp.add_argument("--game-version")
    qp.add_argument("--limit", type=int, default=20)
    qp = qsub.add_parser("install", parents=[common], help="为某游戏版本安装 Quilt")
    qp.add_argument("game_version")
    qp.add_argument("--loader-version", help="默认最新稳定版")
    p.set_defaults(func=cmd_quilt)

    p = sub.add_parser("optifine", parents=[common],
                       help="OptiFine（版本索引来自 BMCLAPI 镜像）")
    osub2 = p.add_subparsers(dest="action", required=True)
    op2 = osub2.add_parser("list", parents=[common], help="查询可用 OptiFine 版本")
    op2.add_argument("game_version")
    op2.add_argument("--limit", type=int, default=20)
    op2 = osub2.add_parser("install", parents=[common],
                           help="下载并安装 OptiFine（installer 需 Java；mods 配合 Forge）")
    op2.add_argument("game_version")
    op2.add_argument("--patch", help="如 J3（默认最新正式版）")
    op2.add_argument("--mode", default="installer",
                     choices=["installer", "mods"])
    p.set_defaults(func=cmd_optifine)

    p = sub.add_parser("liteloader", parents=[common],
                       help="LiteLoader（仅 ≤1.12.2 旧版）")
    lsub = p.add_subparsers(dest="action", required=True)
    lsub.add_parser("list", parents=[common], help="列出可用版本")
    lp = lsub.add_parser("info", parents=[common], help="安装说明")
    lp.add_argument("game_version", nargs="?")
    lp = lsub.add_parser("install", parents=[common], help="生成 LiteLoader 独立版本")
    lp.add_argument("game_version")
    lp.add_argument("--loader-version")
    p.set_defaults(func=cmd_liteloader)

    # --- Mod / 资源包 / 光影 ---
    p = sub.add_parser("mods", parents=[common],
                       help="Mod/资源包/光影管理与 Modrinth 搜索下载")
    msub = p.add_subparsers(dest="action", required=True)
    for action, help_text in (("list", "列出已安装内容"),
                              ("toggle", "启用/禁用"),
                              ("delete", "删除")):
        mp = msub.add_parser(action, parents=[common], help=help_text)
        mp.add_argument("--kind", default="mods",
                        choices=["mods", "resourcepacks", "shaderpacks"])
        if action != "list":
            mp.add_argument("name")
    mp = msub.add_parser("import", parents=[common], help="导入本地文件")
    mp.add_argument("file")
    mp.add_argument("--kind", default="mods",
                    choices=["mods", "resourcepacks", "shaderpacks"])
    mp = msub.add_parser("search", parents=[common], help="在 Modrinth 搜索")
    mp.add_argument("query")
    mp.add_argument("--game-version")
    mp.add_argument("--loader", choices=["fabric", "forge", "neoforge", "quilt"])
    mp.add_argument("--type", default="mod",
                    choices=["mod", "resourcepack", "shader"])
    mp.add_argument("--limit", type=int, default=20)
    mp = msub.add_parser("download", parents=[common],
                         help="从 Modrinth 下载兼容版本")
    mp.add_argument("project", help="项目 slug 或 ID")
    mp.add_argument("--game-version")
    mp.add_argument("--loader", choices=["fabric", "forge", "neoforge", "quilt"])
    mp.add_argument("--type", default="mod",
                    choices=["mod", "resourcepack", "shader"])
    mp = msub.add_parser("check", parents=[common],
                         help="检查 Mod 依赖/冲突（缺失前置、版本、重复 id）")
    mp.add_argument("--json", action="store_true", help="输出 JSON")
    mp.add_argument("--minecraft-version",
                    help="游戏版本（给了才校验对 minecraft 的版本要求）")
    mp.add_argument("--loader-version",
                    help="加载器版本（给了才校验 fabricloader/forge 等要求）")
    p.set_defaults(func=cmd_mods)

    # --- 存档备份 ---
    p = sub.add_parser("backup", parents=[common], help="存档备份与恢复")
    bsub = p.add_subparsers(dest="action", required=True)
    bsub.add_parser("list-worlds", parents=[common], help="列出世界存档")
    bp = bsub.add_parser("create", parents=[common], help="备份某世界")
    bp.add_argument("world")
    bsub.add_parser("list", parents=[common], help="列出备份")
    bp = bsub.add_parser("restore", parents=[common], help="恢复备份 zip")
    bp.add_argument("file")
    bp.add_argument("--overwrite", action="store_true",
                    help="覆盖现有世界（覆盖前自动备份当前世界）")
    p.set_defaults(func=cmd_backup)

    # --- Java 自动下载 ---
    p = sub.add_parser("java-download", parents=[common],
                       help="下载 Adoptium Temurin JRE（8/17/21）")
    p.add_argument("major", type=int, choices=[8, 17, 21])
    p.add_argument("--runtimes-dir", help="存放目录（默认游戏目录/runtimes）")
    p.set_defaults(func=cmd_java_download)

    # --- 多实例 ---
    p = sub.add_parser("instances", parents=[common], help="多实例/配置档案")
    isub = p.add_subparsers(dest="action", required=True)
    isub.add_parser("list", parents=[common], help="列出实例")
    ip = isub.add_parser("add", parents=[common], help="新建/保存实例")
    ip.add_argument("name")
    ip.add_argument("--game-version")
    ip.add_argument("--loader", default="vanilla",
                    choices=["vanilla", "fabric", "forge", "neoforge", "quilt",
                         "optifine", "liteloader"])
    ip.add_argument("--loader-version")
    ip.add_argument("--isolated", action="store_true",
                    help="版本隔离（独立 mods/saves/config 等）")
    ip.add_argument("--instance-dir", help="实例游戏目录（留空自动分配）")
    ip.add_argument("--overwrite", action="store_true")
    ip = isub.add_parser("remove", parents=[common], help="删除实例")
    ip.add_argument("name")
    ip = isub.add_parser("use", parents=[common], help="切换到某实例")
    ip.add_argument("name")
    ip = isub.add_parser("isolate", parents=[common],
                         help="开启/关闭版本隔离并建隔离目录")
    ip.add_argument("name")
    ip.add_argument("--migrate", default="none",
                    choices=["none", "copy", "move"],
                    help="把基础目录现有内容迁入隔离目录")
    ip.add_argument("--disable", action="store_true", help="关闭隔离")
    ip = isub.add_parser("check", parents=[common],
                         help="检查隔离/gameDir 一致性")
    ip.add_argument("name")
    ip = isub.add_parser("detect", parents=[common],
                         help="识别 PCL2/HMCL/Prism/MultiMC/.minecraft 实例")
    ip.add_argument("path")
    ip.add_argument("--json", action="store_true")
    ip = isub.add_parser("import", parents=[common],
                         help="导入实例（目录或 .zip，复制内容目录）")
    ip.add_argument("path")
    ip.add_argument("--name", help="导入后的实例名（默认用源名称）")
    ip.add_argument("--index", type=int, default=0,
                    help="多候选时选第几个（先 detect 查看）")
    ip.add_argument("--no-copy", action="store_true", help="只建实例不复制文件")
    ip.add_argument("--no-saves", action="store_true", help="不复制存档")
    ip.add_argument("--overwrite", action="store_true")
    ip = isub.add_parser("export-mrpack", parents=[common],
                         help="导出实例为 .mrpack（overrides 方式）")
    ip.add_argument("name")
    ip.add_argument("output")
    ip.add_argument("--pack-version", help="整合包版本号（默认 1.0.0）")
    ip.add_argument("--include-saves", action="store_true",
                    help="连存档一起打包（默认不含）")
    ip = isub.add_parser("export-script", parents=[common],
                         help="导出启动脚本 .bat/.sh（token 占位符）")
    ip.add_argument("name")
    ip.add_argument("output")
    ip.add_argument("--platform", choices=["bat", "sh"],
                    help="默认按输出文件后缀")
    p.set_defaults(func=cmd_instances)

    # --- 服务器列表 / 延迟 ---
    p = sub.add_parser("servers", parents=[common],
                       help="收藏服务器、延迟检测（Server List Ping）")
    ssub = p.add_subparsers(dest="action", required=True)
    sp = ssub.add_parser("list", parents=[common], help="列出收藏服务器")
    sp.add_argument("--ping", action="store_true", help="同时检测延迟/在线状态")
    sp.add_argument("--timeout", type=float, default=5.0)
    sp.add_argument("--group", help="只列某分组（空串=未分组）")
    sp = ssub.add_parser("add", parents=[common], help="收藏服务器")
    sp.add_argument("name")
    sp.add_argument("address", help="host[:port]，未写端口自动查 SRV")
    sp.add_argument("--overwrite", action="store_true")
    sp.add_argument("--group", default="", help="分组名（v0.16）")
    sp = ssub.add_parser("groups", parents=[common], help="列出分组")
    sp.add_argument("--json", action="store_true")
    sp = ssub.add_parser("group", parents=[common],
                         help="把收藏归入分组（空串=取消分组）")
    sp.add_argument("name")
    sp.add_argument("group")
    sp = ssub.add_parser("sort", parents=[common],
                         help="排序收藏并保存")
    sp.add_argument("key", choices=["name", "address", "group", "added"])
    sp.add_argument("--reverse", action="store_true")
    sp = ssub.add_parser("move", parents=[common],
                         help="手动移动顺序（delta 正数下移）")
    sp.add_argument("name")
    sp.add_argument("delta", type=int)
    for action, help_text in (("export", "导出收藏 JSON"),
                              ("import", "导入收藏 JSON")):
        sp = ssub.add_parser(action, parents=[common], help=help_text)
        sp.add_argument("path")
        if action == "import":
            sp.add_argument("--overwrite", action="store_true")
    for action, help_text in (
            ("export-dat", "导出到游戏 servers.dat（自动备份）"),
            ("import-dat", "从游戏 servers.dat 导入收藏")):
        sp = ssub.add_parser(action, parents=[common], help=help_text)
        sp.add_argument("path", nargs="?",
                        help="servers.dat 路径（默认游戏目录下）")
        if action == "export-dat":
            sp.add_argument("--no-backup", action="store_true")
        else:
            sp.add_argument("--overwrite", action="store_true")
    sp = ssub.add_parser("remove", parents=[common], help="删除收藏")
    sp.add_argument("name", help="收藏名或地址")
    sp = ssub.add_parser("ping", parents=[common],
                         help="检测延迟（不给地址则检测全部收藏）")
    sp.add_argument("addresses", nargs="*")
    sp.add_argument("--timeout", type=float, default=5.0)
    p.set_defaults(func=cmd_servers)

    # --- 崩溃日志分析 ---
    p = sub.add_parser("crash", parents=[common],
                       help="崩溃日志分析（crash-reports / latest.log）")
    csub = p.add_subparsers(dest="action", required=True)
    cp = csub.add_parser("list", parents=[common], help="列出崩溃报告与日志")
    cp.add_argument("--limit", type=int, default=20)
    cp = csub.add_parser("analyze", parents=[common],
                         help="分析日志（不给文件则分析最新崩溃）")
    cp.add_argument("file", nargs="?", help="日志文件路径（可省略）")
    cp.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(func=cmd_crash)

    # --- 截图 ---
    p = sub.add_parser("screenshots", parents=[common],
                       help="截图管理（screenshots 文件夹）")
    ssub2 = p.add_subparsers(dest="action", required=True)
    sp = ssub2.add_parser("list", parents=[common], help="列出截图")
    sp.add_argument("--json", action="store_true", help="输出 JSON")
    sp = ssub2.add_parser("delete", parents=[common], help="删除一张截图")
    sp.add_argument("name", help="截图文件名（可省略扩展名）")
    ssub2.add_parser("open-dir", parents=[common],
                     help="在文件管理器打开截图目录")
    p.set_defaults(func=cmd_screenshots)

    # --- 游戏设置 ---
    p = sub.add_parser("options", parents=[common],
                       help="游戏设置 options.txt 查看/修改")
    osub = p.add_subparsers(dest="action", required=True)
    op = osub.add_parser("list", parents=[common],
                         help="列出常用设置（--all 列全部键）")
    op.add_argument("--all", action="store_true", help="列出文件里全部键")
    op.add_argument("--json", action="store_true", help="输出 JSON")
    op = osub.add_parser("get", parents=[common], help="查看一个设置")
    op.add_argument("key")
    op.add_argument("--json", action="store_true", help="输出 JSON")
    op = osub.add_parser("set", parents=[common],
                         help="修改一个设置（校验后保存，自动备份）")
    op.add_argument("key")
    op.add_argument("value")
    op.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(func=cmd_options)

    # --- 数据包 ---
    p = sub.add_parser("datapacks", parents=[common],
                       help="数据包管理（按世界，saves/<世界>/datapacks）")
    dsub = p.add_subparsers(dest="action", required=True)
    dp_ = dsub.add_parser("worlds", parents=[common], help="列出世界存档")
    dp_.add_argument("--json", action="store_true", help="输出 JSON")
    dp_ = dsub.add_parser("list", parents=[common],
                          help="列出某世界的数据包")
    dp_.add_argument("world")
    dp_.add_argument("--json", action="store_true", help="输出 JSON")
    dp_ = dsub.add_parser("import", parents=[common],
                          help="导入数据包 zip 到某世界")
    dp_.add_argument("world")
    dp_.add_argument("file")
    for action, help_text in (("enable", "启用数据包"),
                              ("disable", "禁用数据包"),
                              ("delete", "删除数据包")):
        dp_ = dsub.add_parser(action, parents=[common], help=help_text)
        dp_.add_argument("world")
        dp_.add_argument("name")
    p.set_defaults(func=cmd_datapacks)

    # --- 整合包 ---
    p = sub.add_parser("modpack", parents=[common],
                       help="整合包一键安装/导入（mrpack/CurseForge/普通 zip）")
    psub = p.add_subparsers(dest="action", required=True)
    pp = psub.add_parser("info", parents=[common], help="查看整合包信息")
    pp.add_argument("file")
    pp.add_argument("--json", action="store_true", help="输出 JSON")
    for action, help_text in (("install", "一键安装整合包（建实例+下载+装加载器）"),
                              ("import", "导入本地整合包（同 install）")):
        pp = psub.add_parser(action, parents=[common], help=help_text)
        pp.add_argument("file")
        pp.add_argument("--name", help="实例名（默认用整合包名）")
        pp.add_argument("--no-loader", action="store_true",
                        help="只装整合包文件，不自动装游戏/加载器")
    p.set_defaults(func=cmd_modpack)

    # --- 下载源 ---
    p = sub.add_parser("download", parents=[common],
                       help="下载源切换（官方/BMCLAPI）与单文件下载")
    dlsub = p.add_subparsers(dest="action", required=True)
    dp2 = dlsub.add_parser("source", parents=[common],
                           help="查看/切换下载源（持久保存）")
    dp2.add_argument("value", nargs="?", choices=["official", "bmclapi"])
    dp2 = dlsub.add_parser("file", parents=[common],
                           help="下载单个文件（断点续传+哈希校验）")
    dp2.add_argument("url")
    dp2.add_argument("dest")
    dp2.add_argument("--sha1")
    dp2.add_argument("--sha512")
    p.set_defaults(func=cmd_download)

    # --- 多账户 / 皮肤 / 外置登录 ---
    p = sub.add_parser("account", parents=[common], help="多账户档案切换")
    asub = p.add_subparsers(dest="action", required=True)
    asub.add_parser("list", parents=[common], help="列出账户档案")
    asub.add_parser("add-microsoft", parents=[common],
                    help="设备码登录添加 Microsoft 正版账户")
    ap = asub.add_parser("add-authlib", parents=[common],
                         help="添加外置登录账户（Yggdrasil 服务器）")
    ap.add_argument("server", help="Yggdrasil API 根地址（https）")
    ap.add_argument("username", help="登录用户名/邮箱")
    ap.add_argument("--role", help="多角色时选择角色名")
    ap = asub.add_parser("use", parents=[common], help="切换当前账户")
    ap.add_argument("key", help="账户 id/角色名/uuid")
    ap = asub.add_parser("remove", parents=[common],
                         help="删除账户（同时清除 keyring token）")
    ap.add_argument("key")
    p.set_defaults(func=cmd_account)

    p = sub.add_parser("skin", parents=[common],
                       help="皮肤/披风查看与更换（需 Microsoft 正版登录）")
    ksub = p.add_subparsers(dest="action", required=True)
    kp = ksub.add_parser("show", parents=[common], help="查看皮肤/披风")
    kp.add_argument("--preview", help="把当前皮肤预览图保存到该 PNG 路径")
    kp = ksub.add_parser("upload", parents=[common], help="上传皮肤 PNG 文件")
    kp.add_argument("file")
    kp.add_argument("--variant", default="classic",
                    choices=["classic", "slim"])
    kp = ksub.add_parser("url", parents=[common], help="用图片 URL 换皮肤")
    kp.add_argument("url")
    kp.add_argument("--variant", default="classic",
                    choices=["classic", "slim"])
    ksub.add_parser("reset", parents=[common], help="重置默认皮肤")
    kp = ksub.add_parser("cape", parents=[common], help="切换披风")
    kp.add_argument("cape_id")
    ksub.add_parser("hide-cape", parents=[common], help="隐藏披风")
    p.set_defaults(func=cmd_skin)

    p = sub.add_parser("authlib", parents=[common],
                       help="authlib-injector 外置登录工具")
    bsub2 = p.add_subparsers(dest="action", required=True)
    bp2 = bsub2.add_parser("metadata", parents=[common],
                           help="获取服务器元数据")
    bp2.add_argument("server")
    bp2 = bsub2.add_parser("login", parents=[common],
                           help="验证外置登录并列角色（不保存密码）")
    bp2.add_argument("server")
    bp2.add_argument("username")
    bp2 = bsub2.add_parser("validate", parents=[common],
                           help="校验已保存账户 token 是否有效")
    bp2.add_argument("key", nargs="?", help="账户 id/角色名（默认当前账户）")
    bsub2.add_parser("download", parents=[common],
                     help="下载 authlib-injector jar（sha256 校验）")
    p.set_defaults(func=cmd_authlib)

    # --- 文件补全与修复 ---
    p = sub.add_parser("repair", parents=[common],
                       help="校验并修复版本文件（client/libraries/assets）")
    p.add_argument("version", nargs="?",
                   help="游戏版本（省略则按 --instance/已选版本）")
    p.add_argument("--dry-run", action="store_true",
                   help="只报告缺失/损坏，不下载")
    p.add_argument("--skip-assets", action="store_true",
                   help="跳过 assets 检查")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.set_defaults(func=cmd_repair)

    # --- v0.12 首页/主题/日志/清理/下载记录 ---
    p = sub.add_parser("home", parents=[common],
                       help="首页仪表盘（最近游玩/实例/公告）")
    p.add_argument("--online", action="store_true",
                   help="联网获取 GitHub Release 公告摘要")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_home)

    p = sub.add_parser("theme", parents=[common],
                       help="主题（跟随系统/浅色/深色/强调色/背景图）")
    tsub = p.add_subparsers(dest="action", required=True)
    tsub.add_parser("show", parents=[common], help="查看当前主题")
    tp = tsub.add_parser("set", parents=[common], help="设置主题并保存")
    tp.add_argument("--mode", choices=["system", "dark", "light"])
    tp.add_argument("--accent", help="#rrggbb 或预设名（如 天空蓝）")
    tp.add_argument("--background",
                    help="背景图路径（PNG/GIF；none 清除）")
    p.set_defaults(func=cmd_theme)

    p = sub.add_parser("logs", parents=[common],
                       help="日志查看（列表/过滤/搜索/导出脱敏）")
    lsub2 = p.add_subparsers(dest="action", required=True)
    lsub2.add_parser("list", parents=[common], help="列出日志文件")
    lp2 = lsub2.add_parser("show", parents=[common], help="查看日志")
    lp2.add_argument("path")
    lp2.add_argument("--tail", type=int, default=200)
    lp2.add_argument("--keyword", help="只显示含关键词的行")
    lp2.add_argument("--level", help="只显示某级别（ERROR/WARN/INFO）")
    lp2 = lsub2.add_parser("export", parents=[common],
                           help="导出脱敏日志")
    lp2.add_argument("path")
    lp2.add_argument("output")
    lp2.add_argument("--keyword")
    lp2.add_argument("--level")
    p.set_defaults(func=cmd_logs)

    p = sub.add_parser("cleanup", parents=[common],
                       help="垃圾清理（旧日志/崩溃报告/.part/缓存）")
    csub = p.add_subparsers(dest="action", required=True)
    for action, help_text in (("scan", "只扫描不删除"),
                              ("clean", "删除扫描到的可清理项")):
        cp = csub.add_parser(action, parents=[common], help=help_text)
        cp.add_argument("--days", type=float, default=30,
                        help="只清理早于 N 天的文件（默认 30，0=全部）")
        cp.add_argument("--limit", type=int, default=50)
        if action == "clean":
            cp.add_argument("--yes", action="store_true",
                            help="确认删除（不加不删）")
    p.set_defaults(func=cmd_cleanup)

    p = sub.add_parser("downloads", parents=[common],
                       help="下载任务记录")
    dsub2 = p.add_subparsers(dest="action", required=True)
    dp3 = dsub2.add_parser("list", parents=[common], help="列出下载批次")
    dp3.add_argument("--limit", type=int, default=20)
    dp3.add_argument("--detail", action="store_true", help="显示任务明细")
    dsub2.add_parser("clear", parents=[common], help="清空记录")
    p.set_defaults(func=cmd_downloads)

    p = sub.add_parser("world", parents=[common],
                       help="世界存档：信息/统计/复制/重命名/删除")
    wsub = p.add_subparsers(dest="action", required=True)
    wp = wsub.add_parser("list", parents=[common],
                         help="列出世界（版本/模式/种子）")
    wp.add_argument("--json", action="store_true")
    for action, help_text in (("info", "世界信息（种子/版本/难度/出生点）"),
                              ("stats", "玩家统计与进度汇总")):
        wp = wsub.add_parser(action, parents=[common], help=help_text)
        wp.add_argument("world")
        wp.add_argument("--json", action="store_true")
    for action, help_text in (("copy", "复制世界"), ("rename", "重命名世界")):
        wp = wsub.add_parser(action, parents=[common], help=help_text)
        wp.add_argument("world")
        wp.add_argument("new_name")
    wp = wsub.add_parser("delete", parents=[common],
                         help="删除世界（默认先备份）")
    wp.add_argument("world")
    wp.add_argument("--yes", action="store_true", help="确认删除（不加不删）")
    wp.add_argument("--no-backup", action="store_true",
                    help="删除前不备份（危险）")
    p.set_defaults(func=cmd_world)

    p = sub.add_parser("jvm", parents=[common],
                       help="JVM 预设/内存推荐/启动前检查")
    jsub = p.add_subparsers(dest="action", required=True)
    jsub.add_parser("presets", parents=[common], help="列出 JVM 预设")
    jp = jsub.add_parser("show", parents=[common], help="查看当前预设参数")
    jp.add_argument("--java-major", type=int, help="按指定 Java 大版本适配")
    jp.add_argument("--json", action="store_true")
    jp = jsub.add_parser("set", parents=[common], help="设置 JVM 预设")
    jp.add_argument("preset", help="default/g1gc/zgc/low-memory")
    jp.add_argument("--auto-memory", dest="memory_auto",
                    action="store_true",
                    help="同时应用按系统内存/Mod 数推荐的内存")
    jp.add_argument("--java-major", type=int)
    jp = jsub.add_parser("recommend", parents=[common],
                         help="内存自动推荐")
    jp.add_argument("--mods", type=int, help="Mod 数量（默认数 mods/ 目录）")
    jp.add_argument("--json", action="store_true")
    jp = jsub.add_parser("check", parents=[common], help="启动前检查清单")
    jp.add_argument("version", nargs="?", help="版本（默认已选版本）")
    jp.add_argument("--full-assets", action="store_true",
                    help="含 assets objects 完整性（较慢）")
    jp.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_jvm)

    p = sub.add_parser("process", parents=[common],
                       help="游戏进程管理（PID/运行时间/强制结束）")
    psub2 = p.add_subparsers(dest="action", required=True)
    pp2 = psub2.add_parser("list", parents=[common], help="列出运行中进程")
    pp2.add_argument("--json", action="store_true")
    pp2 = psub2.add_parser("kill", parents=[common],
                           help="结束已登记的游戏进程")
    pp2.add_argument("pid", type=int)
    pp2.add_argument("--yes", action="store_true", help="确认结束（不加不结束）")
    pp2.add_argument("--force", action="store_true",
                     help="强制结束（SIGKILL/TerminateProcess）")
    p.set_defaults(func=cmd_process)

    p = sub.add_parser("playtime", parents=[common], help="游玩时长汇总")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_playtime)

    p = sub.add_parser("update", parents=[common],
                       help="检查启动器更新（GitHub Release，不自动替换）")
    usub = p.add_subparsers(dest="action", required=True)
    up = usub.add_parser("check", parents=[common], help="检查最新版")
    up.add_argument("--force", action="store_true",
                    help="忽略缓存强制联网")
    up.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_update)

    p = sub.add_parser("shortcut", parents=[common],
                       help="创建桌面快捷方式（启动器/实例/服务器）")
    ssub2 = p.add_subparsers(dest="action", required=True)
    sp2 = ssub2.add_parser("create", parents=[common],
                           help="创建快捷方式")
    sp2.add_argument("--name", default="Aetheris 启动器")
    sp2.add_argument("--instance", help="指向指定实例快速启动")
    sp2.add_argument("--server", help="启动后直连服务器地址/收藏名")
    sp2.add_argument("--version", help="指定游戏版本")
    sp2.add_argument("--url", help="生成 .url 网页快捷方式")
    sp2.add_argument("--dest", help="目标目录（默认桌面）")
    sp2.add_argument("--overwrite", action="store_true")
    p.set_defaults(func=cmd_shortcut)

    p = sub.add_parser("language", parents=[common],
                       help="界面语言 zh/en（覆盖范围见说明）")
    lsub3 = p.add_subparsers(dest="action", required=True)
    lp3 = lsub3.add_parser("show", parents=[common], help="查看当前语言")
    lp3.add_argument("--json", action="store_true")
    lp3 = lsub3.add_parser("set", parents=[common], help="设置语言")
    lp3.add_argument("language", choices=["zh", "en"])
    p.set_defaults(func=cmd_language)

    p = sub.add_parser("lan", parents=[common],
                       help="联机助手：局域网发现/直连/P2P 说明")
    lsub4 = p.add_subparsers(dest="action", required=True)
    lp4 = lsub4.add_parser("discover", parents=[common],
                           help="发现局域网开放的世界（组播监听）")
    lp4.add_argument("--timeout", type=float, default=4.0)
    lp4.add_argument("--json", action="store_true")
    lp4 = lsub4.add_parser("direct", parents=[common],
                           help="直连助手：解析/SRV/延迟/加入参数")
    lp4.add_argument("address")
    lp4.add_argument("--game-version", help="按版本生成加入参数")
    lp4.add_argument("--timeout", type=float, default=5.0)
    lp4.add_argument("--no-ping", action="store_true")
    lp4.add_argument("--json", action="store_true")
    lsub4.add_parser("p2p", parents=[common],
                     help="P2P 陶瓦联机可行性说明（未实现）")
    p.set_defaults(func=cmd_lan)
    return parser




def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except AuthError as exc:
        print(f"登录失败：{exc}", file=sys.stderr)
        return 2
    except (RuntimeError, ValueError, FileExistsError, FileNotFoundError) as exc:  # ServerError 亦为 RuntimeError
        print(f"出错：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
