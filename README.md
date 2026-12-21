# Aetheris 启动器

Minecraft Java 版全平台桌面启动器（Windows / macOS / Linux，v0.26）。名字源自 Aether（以太，古希腊人认为天界的神秘物质）。

对标 PCL2/HMCL 的功能清单与差距见 [ROADMAP.md](ROADMAP.md)；界面设计研究与规范见 [DESIGN.md](DESIGN.md)。

一个 Windows / macOS / Linux 通用的 **Minecraft Java 版**启动器，核心逻辑 Python 3 标准库实现。v0.25 起界面为 Web 前端（`frontend/`），v0.26 按 Claude.ai 方案重设计为实色分层（标题栏+分组侧栏+状态栏、草方块绿、行列表，见 DESIGN.md §14）：本地服务（`mc_launcher/api.py`，仅绑 127.0.0.1 + token 鉴权）同源托管页面并提供 API，无参数启动即用浏览器打开；Tauri 桌面壳（`src-tauri/`，sidecar 拉起同一服务）待 CI 构建。旧 PySide6/Qt 界面保留，`--qt` 启动（需另装 PySide6-Essentials）。支持 Microsoft 正版登录、官方版本下载与启动。

> 本项目与 Mojang / Microsoft 无关。启动游戏需要你自己拥有 Minecraft Java 版正版账号；本启动器**不支持离线/盗版启动**。

## 功能

- **版本列表**：从 Mojang 官方 `version_manifest_v2.json` 获取，正式版/快照版可筛选，本地缓存（离线可看）。
- **版本安装**：下载 version JSON、`client.jar`、libraries（按 OS rules 过滤）、natives 并解压、assets index 与全部 assets objects；每个文件做 **SHA1 校验**，已存在且校验通过的文件自动跳过（可重复运行做修复）。
- **Java 检测**：按「设置路径 → `JAVA_HOME` → `PATH` → 常见安装路径」查找，显示版本；按版本 JSON 的 `javaVersion` 提示所需 Java 大版本（如 1.21+ 需要 Java 21）。也可以在界面点「下载 Java」或用 `java-download` 命令自动下载 Temurin JRE 8/17/21。
- **Microsoft 正版登录**：OAuth 设备码流程 → Xbox Live → XSTS → Minecraft Services，并检查 entitlement（游戏所有权）与 profile。需要你自己配置 Azure Client ID（见下）。
- **多账户**：保存多个账户档案（Microsoft 正版 / 外置登录）并切换当前账户；档案文件不含 token/密码，token 仅存系统 keyring（无 keyring 不持久化）。
- **皮肤/披风**：查看当前皮肤/披风与可用披风、预览图、上传皮肤 PNG 或用 URL 更换（classic/slim）、重置皮肤、切换/隐藏披风（需 Microsoft 正版登录，外置账户到其服务器网站改）。
- **外置登录（authlib-injector）**：填入合法 Yggdrasil 服务器地址（如 LittleSkin 等皮肤站/社区服务器，强制 https）登录，支持角色选择，启动自动下载校验 authlib-injector 并 `-javaagent` 注入。密码不保存；**不支持离线/盗版绕过**。
- **启动**：正确构造 classpath、展开 `arguments.jvm/game` 模板变量（兼容旧版 `minecraftArguments`），内存/JVM 参数/游戏目录可设置，游戏日志实时显示并写入 `<游戏目录>/logs/mc-launcher-latest.log`。
- **GUI + CLI**：Web 界面（v0.26，React，实色分层设计）17 页与旧 Qt 版一一对应，全部走本地 API 真实数据；旧 PySide6/Qt 界面（v0.23，见 DESIGN.md §13）`--qt` 保留——半透明玻璃控件层浮于 Minecraft 像素风景背景之上：浮动胶囊顶栏（启动/下载/联机/设置/更多）、左侧玻璃面板/分类栏、玻璃卡片与系统蓝玻璃胶囊启动按钮，高光边缘模拟折射；浅色/深色双主题（默认跟随系统，设置页可切换）。原 17 页功能全部保留，主页读真实已安装版本/实例/账户。同时提供命令行入口便于调试与脚本化。界面设计方法采用 [unslop](https://github.com/heydamir/unslop)（Damir Sokolovsky @heydamir，CC BY 4.0）。
- **首页与主题**：公告优先读游戏目录 `NOTICE.md`、可联网取 GitHub Release 摘要；浅色/深色双主题跟随系统。
- **下载管理/日志/清理**：下载页任务列表（进行中引擎状态 + 历史批次完成/失败/取消记录）；日志查看器（launcher/game/crash/JVM 日志列表、关键词与级别过滤搜索、导出自动脱敏）；垃圾清理（旧日志/崩溃报告/`.part`/缓存扫描大小、勾选清理、删除前复核类别防误删存档与版本文件）。
- **整合包一键安装**：Modrinth `.mrpack` 解析安装（sha1/sha512 校验、env 客户端/服务端过滤、overrides/client-overrides 解压防路径穿越、按依赖自动装 Minecraft/Fabric/Forge/NeoForge/Quilt 并创建实例）；本地 zip 导入自动识别 mrpack / CurseForge `manifest.json` / 普通 `.minecraft` 结构。CurseForge 文件无直链时需 API key（环境变量 `CURSEFORGE_API_KEY`）走官方 API，否则生成 `pending-downloads.json` 待下载清单，不瞎猜地址。
- **下载增强**：官方 / **BMCLAPI 镜像**源切换（覆盖 Mojang 元数据与 client、libraries、assets、Fabric/Forge/NeoForge/Quilt 的 meta 与 maven；登录、Modrinth、CurseForge、Adoptium 不走镜像）；多线程并发下载引擎（1–64 线程，聚合进度/速度/ETA，可暂停/取消）；断点续传（Range + `.part`）；文件补全与修复（按 version JSON 校验 client/libraries/natives/assets 缺失或哈希不符，dry-run 只报告）。
- **Fabric / Quilt**：官方 meta API 列出 loader 版本，一键安装（合并 inheritsFrom profile、下载 libraries），装完自动选中对应版本启动；整合包 Quilt 依赖自动装。
- **OptiFine**：查询可用版本并安装。OptiFine 官方无公开版本 API，索引与 jar 下载使用 BMCLAPI 镜像接口（界面/CLI 均标注来源）；可用 Java 运行官方安装器生成独立版本（无 Java 明确提示），或把 jar 放进 `mods/` 配合 Forge。
- **LiteLoader**：仅 ≤1.12.2 旧版可选入口，版本列表、生成独立 profile 安装与手动说明（官方索引站不稳定时诚实报错）。
- **版本隔离**：实例可开启隔离，独立 `mods/saves/config/resourcepacks/shaderpacks` 目录（可 copy/move 迁移现有内容、不覆盖），启动时 `--gameDir` 指向实例目录、versions/libraries/assets 共享基础目录，并有一致性检查。
- **Forge / NeoForge**：查询可用版本、下载官方 installer 并用 Java 运行 `--installClient`（需要本机 Java；installer 生成的版本随后在版本列表中选择启动）。
- **Mod / 资源包 / 光影管理**：列表、导入本地文件、启用/禁用（`.disabled` 后缀）、删除；集成 **Modrinth** 搜索并按游戏版本+加载器下载兼容文件。
- **多实例**：保存多个配置档案（名称、游戏版本、加载器、游戏目录、内存），一键切换。
- **实例导入/导出**：导入 PCL2（`.minecraft/versions/<名>` + PCL `Setup.ini` 配置识别）、HMCL（`hmcl.json`/`hmclversion.cfg`）、Prism/MultiMC（`instance.cfg` + `mmc-pack.json` 组件解析）、普通 `.minecraft`（目录或 zip，防路径穿越）；复制 mods/config/资源包/光影/存档等内容到隔离实例，不复制 versions/libraries/assets（缺失版本诚实提示需重新安装）。导出整合包 `.mrpack`（本地文件 overrides 方式，`files` 为空不编造直链，`aetheris-export.json` 附 sha1/sha512 哈希清单）；导出启动脚本 `.bat`/`.sh`（完整 java 命令，角色名/UUID/token 只写环境变量占位符，不写真实 token、不负责登录）。
- **Java 自动下载**：从 Adoptium 下载 Temurin JRE 8/17/21 到游戏目录 `runtimes/` 并设为默认 Java（解压防路径穿越）。
- **存档备份**：世界列表、一键 zip 备份、恢复（覆盖前自动备份当前世界）。
- **世界与玩家**：解析 `level.dat` NBT（纯标准库，全部标签类型）显示种子、版本、游戏模式/难度、世界时间/游戏日、出生点、生成器与玩家概要；汇总 `stats/*.json` 玩家统计（游玩小时/死亡/击杀/挖掘等，新旧格式）与 `advancements` 进度计数；存档复制/重命名（同步 `level.dat` 世界名）/删除（防穿越、必须确认、默认先备份）。
- **JVM 性能与进程**：JVM 参数预设（默认/G1GC/ZGC/低内存，按 Java 版本适配、ZGC 需 15+ 不满足自动回退提示）；按系统内存与 Mod 数自动推荐分配内存；启动前检查清单（Java/内存/磁盘/版本文件/账户）；游戏进程跟踪（PID/运行时间、强制结束，只结束本启动器登记的进程且登记不含 token）；游玩时长汇总（总时长/按版本·实例·账户，首页联动）；崩溃后自动提示首要原因与建议。
- **服务器列表与延迟检测**：收藏服务器（名称+地址，支持 SRV 记录自动解析与 IPv6），用 Server List Ping 协议并发检测在线状态、延迟、版本、在线人数与 MOTD；一键加入（1.20+ 用 `--quickPlayMultiplayer`，旧版用 `--server/--port`）。
- **截图管理**：列出 `screenshots/` 截图（尺寸/大小/时间，PNG/JPEG 文件头解析），GUI 可预览 PNG 缩略图、删除、打开截图目录；删除严格限制在截图目录内。
- **游戏设置**：查看/修改 `options.txt` 常用设置（渲染/模拟距离、FOV、亮度、帧率、垂直同步、全屏、语言、难度、粒子、画质等 25 项，带校验），保留未知键与顺序，保存前自动备份 `options.txt.bak` 并可恢复。
- **数据包管理**：按世界管理 `saves/<世界>/datapacks`（列出世界/数据包含 pack.mcmeta 描述、导入 zip 并校验结构、启用/禁用、删除，文件夹形式数据包也可列出启停删除）。
- **Mod 依赖/冲突检查**：解析 Fabric/Quilt/Forge/NeoForge 的 Mod 描述文件，报告缺失前置、版本不满足（支持 `>=`/`~`/`^`/`*`/`||`/Maven 区间等范围）、重复 Mod id、breaks/conflicts 命中与无法解析的 jar。
- **自更新检查**：查 GitHub Release（MistHowlJade/Aetheris）最新版并比较版本、按平台挑下载产物、展示更新日志，6 小时缓存+离线回退；**不自动替换运行中的程序**，下载后手动替换。
- **桌面快捷方式**：Windows `.lnk`（PowerShell COM，失败回退 `.bat`）/`.url`、macOS `.command`、Linux `.desktop`，可指向启动器本身或指定实例/服务器快速启动（不含账号/token，启动仍走正版登录）。
- **英文 i18n 基础**：语言配置 zh/en（config `language`），覆盖 GUI 全部页签标题、启动页主要标签/按钮、更新/联机页与 CLI update/shortcut/language/lan 主要输出；其余历史文案仍为简体中文（覆盖范围诚实标注，逐步迁移）。
- **联机助手**：局域网世界发现（监听组播 224.0.2.60:4445 解析 MOTD/端口，超时与防火墙/组播隔离诚实提示，一键加入）；直连助手（地址解析/SRV/延迟检测/一键加入参数）；服务器收藏分组/排序/手动移动、JSON 导入导出、与游戏 `servers.dat` NBT 互通（保留 icon/acceptTextures/hideAddress 与未知字段，导出自动备份；分组游戏不支持不写入）。P2P 陶瓦联机仅可行性说明与接口预留，未实现。
- **崩溃日志分析**：解析 `crash-reports/`、`logs/latest.log` 与 hs_err JVM 崩溃日志，识别内存不足、Java 版本不匹配、缺失前置、Mixin 冲突、重复 Mod、显卡/OpenGL、存档损坏等常见原因并给中文建议；提取异常、堆栈与疑似相关 Mod，证据自动隐藏 token（本地分析，不上传日志）。

## 快速开始

需要 Python 3.10+（核心零第三方依赖）。Web 前端构建产物 `frontend/dist` 随仓库发布，无需装 Node 即可运行；改前端时才需要 Node（`cd frontend && npm ci && npm run build`）。

```bash
cd minecraft-launcher
python -m mc_launcher            # 启动 Web 界面（本地服务 + 浏览器打开）
python -m mc_launcher --qt       # 旧 Qt 界面（需 pip install PySide6-Essentials）
python -m mc_launcher serve      # 只起本地 API 服务（Tauri sidecar 用，stdout 打印端口/token JSON）
python -m mc_launcher --version  # 查看版本
```

打包：`pyinstaller Aetheris.spec` 生成 Web 版单文件（内含 `frontend/dist`，不含 PySide6）；Tauri 壳用 `Aetheris-core.spec` 打 sidecar 后由 CI 组装（见 `docs/tauri-ci-workflow.yml`），本地尚待 CI 验证。

可选：安装 `keyring` 后，登录状态（refresh token）会存入系统钥匙串，下次免登录；不装则每次启动需重新走设备码登录，token 不落盘。

```bash
pip install keyring              # 可选
```

### 命令行用法

```bash
python -m mc_launcher list-versions --snapshots --limit 20   # 列出版本
python -m mc_launcher install 1.21.4                          # 下载安装版本
python -m mc_launcher java                                    # 检测 Java
python -m mc_launcher login --client-id <你的ClientID>        # 正版登录测试
python -m mc_launcher launch 1.21.4 --dry-run                 # 只打印启动命令（token 隐藏）
python -m mc_launcher launch 1.21.4 --install                 # 登录并启动（未装自动装）
python -m mc_launcher fabric install 1.21.4                   # 安装 Fabric（最新稳定 loader）
python -m mc_launcher forge list 1.21.4                       # 查询 Forge 版本
python -m mc_launcher neoforge install 21.4.140               # 运行 NeoForge installer（需 Java）
python -m mc_launcher quilt install 1.21.4                    # 安装 Quilt
python -m mc_launcher optifine list 1.21.4                    # 查询 OptiFine（BMCLAPI 索引）
python -m mc_launcher optifine install 1.21.4 --mode mods     # OptiFine 放进 mods 配合 Forge
python -m mc_launcher liteloader list                         # LiteLoader 旧版列表
python -m mc_launcher instances isolate 我的实例 --migrate copy  # 开启版本隔离并迁移
python -m mc_launcher launch quilt-loader-0.26.0-1.21.4 --instance 我的实例
python -m mc_launcher instances detect <PCL2/HMCL/Prism目录>   # 识别可导入实例
python -m mc_launcher instances import <目录或zip> [--name 名] [--no-saves]
python -m mc_launcher instances export-mrpack 我的实例 我的包.mrpack
python -m mc_launcher instances export-script 我的实例 launch.bat  # 或 .sh
python -m mc_launcher home [--online]                  # 首页仪表盘
python -m mc_launcher theme set --mode light --accent "#42a5f5" --background bg.png
python -m mc_launcher logs list                        # 日志列表
python -m mc_launcher logs show <日志> --level ERROR   # 过滤查看（脱敏）
python -m mc_launcher logs export <日志> out.log       # 导出脱敏日志
python -m mc_launcher cleanup scan                     # 垃圾清理扫描
python -m mc_launcher cleanup clean --yes              # 确认清理
python -m mc_launcher downloads list --detail          # 下载任务记录
python -m mc_launcher world list                       # 世界列表（版本/模式/种子）
python -m mc_launcher world info 我的世界               # 世界信息（NBT 解析）
python -m mc_launcher world stats 我的世界              # 玩家统计与进度
python -m mc_launcher world copy 我的世界 副本          # 复制（rename/delete 同理，delete 需 --yes）
python -m mc_launcher jvm presets                      # JVM 参数预设列表
python -m mc_launcher jvm set g1gc --auto-memory       # 应用预设+推荐内存
python -m mc_launcher jvm recommend                    # 内存自动推荐
python -m mc_launcher jvm check 1.21.4                 # 启动前检查清单
python -m mc_launcher process list                     # 游戏进程 PID/运行时间
python -m mc_launcher process kill <PID> --yes --force # 强制结束游戏
python -m mc_launcher playtime                         # 游玩时长汇总
python -m mc_launcher update check [--force]           # 检查启动器更新（不自动替换）
python -m mc_launcher shortcut create --instance 我的实例  # 桌面快捷方式（可加 --server）
python -m mc_launcher language set en                  # 界面语言 zh/en（重启生效）
python -m mc_launcher lan discover                     # 发现局域网开放的世界
python -m mc_launcher lan direct mc.example.com        # 直连助手（SRV/延迟/加入参数）
python -m mc_launcher lan p2p                          # P2P 联机可行性说明（未实现）
python -m mc_launcher servers add 生存服 mc.example.com --group 生存
python -m mc_launcher servers groups                   # 分组/排序 sort/移动 move
python -m mc_launcher servers export-dat               # 导出到游戏 servers.dat（自动备份）
python -m mc_launcher servers import-dat               # 从游戏 servers.dat 导入收藏
python -m mc_launcher account list                            # 多账户档案
python -m mc_launcher account add-authlib https://littleskin.cn/api/yggdrasil 你的用户名
python -m mc_launcher launch 1.21.4 --account 角色名          # 按账户启动（含外置注入）
python -m mc_launcher skin show --preview skin.png            # 皮肤/披风+预览图
python -m mc_launcher skin upload my-skin.png --variant slim  # 上传换肤
python -m mc_launcher authlib metadata https://littleskin.cn/api/yggdrasil
python -m mc_launcher mods search sodium --game-version 1.21.4 --loader fabric
python -m mc_launcher mods download sodium --game-version 1.21.4 --loader fabric
python -m mc_launcher mods list --kind resourcepacks          # 资源包/光影同理
python -m mc_launcher backup create 我的世界                   # 备份存档
python -m mc_launcher java-download 21                        # 下载 Temurin JRE 21
python -m mc_launcher instances add 生存服 --game-version 1.21.4 --loader fabric
python -m mc_launcher servers add 生存服 mc.example.com        # 收藏服务器
python -m mc_launcher servers list --ping                     # 检测全部收藏延迟
python -m mc_launcher servers ping mc.hypixel.net             # 检测单个服务器
python -m mc_launcher launch 1.21.4 --server 生存服            # 启动后直连服务器
python -m mc_launcher crash list                              # 列出崩溃报告/日志
python -m mc_launcher crash analyze                           # 分析最新崩溃（可加文件路径/--json）
python -m mc_launcher screenshots list                        # 列出截图（可加 --json）
python -m mc_launcher screenshots delete 2026-01-01_12.00.00.png
python -m mc_launcher screenshots open-dir                    # 打开截图目录
python -m mc_launcher options list                            # 常用设置（--all 全部键）
python -m mc_launcher options set renderDistance 16           # 改设置（自动备份）
python -m mc_launcher datapacks worlds                        # 列出世界
python -m mc_launcher datapacks import 我的世界 cool-pack.zip  # 导入数据包到某世界
python -m mc_launcher datapacks list 我的世界                  # 列出该世界数据包
python -m mc_launcher mods check                              # Mod 依赖/冲突检查（可加 --json）
python -m mc_launcher modpack info pack.mrpack                # 查看整合包信息（--json）
python -m mc_launcher modpack install pack.mrpack             # 一键安装整合包（建实例+下载+装加载器）
python -m mc_launcher modpack import cf-pack.zip --no-loader  # 导入本地整合包（不自动装加载器）
python -m mc_launcher download source bmclapi                 # 切换 BMCLAPI 镜像源（official 切回官方）
python -m mc_launcher repair 1.21.4 --dry-run                 # 检查版本文件缺失/损坏（去掉 --dry-run 自动修复）
python -m mc_launcher install 1.21.4 --source bmclapi --threads 16  # 镜像源+16 线程并发安装
```

常用参数：`--game-dir` 游戏目录、`--memory` 内存 MB、`--java` Java 路径、`--client-id` Azure Client ID（也可用环境变量 `MC_LAUNCHER_CLIENT_ID`）。

## 配置 Microsoft Client ID（正版登录必需）

第三方启动器登录 Minecraft 必须使用自己注册的 Azure 应用，且该应用需要通过 Mojang 的审核才能调用 Minecraft Services API（未审核的应用登录时会报 `Invalid app registration` 一类错误）。步骤：

1. 打开 [Azure 门户](https://portal.azure.com/) →「Microsoft Entra ID」→「应用注册」→「新注册」。
2. 名称填 `Aetheris`（会显示在 Microsoft 登录授权页上）；**受支持的账户类型**选「**仅个人 Microsoft 帐户**」（Minecraft 账号是个人账号，本启动器走 `consumers` 租户）。
3. 注册后在「身份验证」→「高级设置」中开启「**允许公共客户端流**」（设备码流程需要），无需添加重定向 URI，也**不要**创建客户端密码（本启动器不用）。
4. 「API 权限」无需添加任何权限：登录时启动器会直接请求 `XboxLive.signin offline_access` scope。
5. 复制「概述」页的**应用程序(客户端) ID**，填入启动器界面的 Client ID 输入框，或用 `--client-id` / 环境变量 `MC_LAUNCHER_CLIENT_ID` 传入。Client ID 不是机密，可以公开。
6. **申请 Mojang 审核**：按 [Minecraft 官方第三方启动器说明](https://help.minecraft.net/hc/en-us/articles/16254801392141) 提交应用审核表单；审核通过前，Minecraft Services 登录接口会拒绝你的应用。这是所有第三方启动器都要走的流程，无法绕过。

登录时启动器会显示一个设备码并打开 `https://www.microsoft.com/link`，在浏览器输入代码并用拥有 Java 版的 Microsoft 账号登录即可。

### Token 安全说明

- access token 只保存在内存，不写日志、不写配置文件。
- refresh token 仅在安装了 `keyring` 时存入系统钥匙串（Windows 凭据管理器 / macOS 钥匙串 / Linux Secret Service）；未安装则不持久化。
- 配置文件（`config.json`，位于各平台用户配置目录的 `mc-launcher/` 下）只存游戏目录、内存、Client ID 等非敏感设置。

## 打包成桌面程序

PyInstaller **不能交叉编译**：在哪个系统打包，就得到哪个系统的程序。当前开发环境（Linux）只能产出 Linux 版；Windows `.exe` 与 macOS `.app` 请用仓库自带的 GitHub Actions 在对应 runner 上构建。

本机打包：

```bash
pip install pyinstaller
python build.py          # 产物在 dist/ 下
```

三平台打包（推荐）：把本项目推到 GitHub 仓库的 `main` 分支（或手动运行 Actions 里的「构建三平台启动器」workflow），会在 windows / macos / ubuntu runner 上分别打包，产物上传为 Actions artifact 并自动发布到 GitHub Release（`Aetheris-windows.exe` / `Aetheris-macos.zip` / `Aetheris-linux`），直接下载对应平台文件即可。

注意：产物**未签名**。Windows 可能弹 SmartScreen 提示，macOS 需要右键「打开」或自行做签名与公证（notarization）后才能顺畅分发。

## 项目结构

```
mc_launcher/
  config.py       配置持久化（JSON）
  rules.py        Mojang rules 判断
  manifest.py     官方版本清单获取/缓存/解析
  download.py     下载引擎（哈希校验/断点续传/多线程/BMCLAPI 镜像）
  installer.py    版本安装（libraries/natives/assets）
  java_detect.py  Java 检测与版本解析
  auth.py         Microsoft 设备码登录全流程
  launch.py       classpath/启动命令构造与启动
  modloaders.py   Fabric / Quilt / Forge / NeoForge / OptiFine / LiteLoader
  isolation.py    版本隔离（独立目录/迁移/一致性检查）
  accounts.py     多账户档案 + 皮肤/披风 API
  authlib.py      authlib-injector 外置登录（Yggdrasil）
  content.py      Mod/资源包/光影管理 + Modrinth
  instances.py    多实例/配置档案
  backup.py       存档备份/恢复
  java_download.py Adoptium Temurin 自动下载
  servers.py      服务器列表/延迟检测
  crash.py        崩溃日志分析（规则匹配+脱敏）
  screenshots.py  截图管理（PNG/JPEG 头解析）
  options.py      options.txt 解析/校验/备份
  datapacks.py    按世界的数据包管理
  modcheck.py     Mod 依赖/冲突检查（Fabric/Quilt/Forge/NeoForge）
  modpack.py      整合包安装/导入（mrpack/CurseForge/普通 zip）
  porting.py      实例导入（PCL2/HMCL/Prism/MultiMC）与导出（mrpack/脚本）
  experience.py   首页仪表盘/历史/主题/下载记录/日志/清理
  worlds.py       level.dat NBT 解析/玩家统计/存档复制重命名删除
  performance.py  JVM 预设/内存推荐/启动前检查/进程管理/时长
  updater.py      自更新检查（GitHub Release/版本比较/缓存离线回退）
  shortcuts.py    桌面快捷方式（lnk/bat/url/command/desktop）
  i18n.py         英文 i18n 字符串表（zh/en，覆盖范围见模块说明）
  lan.py          联机助手（局域网发现/直连/servers.dat/P2P 预留）
  gui_qt.py       PySide6/Qt 界面（v0.24）
  cli.py          命令行入口
tests/            单元测试（python -m unittest discover -s tests -v）
Aetheris.spec / build.py / .github/workflows/build.yml   打包
```

## 对标 PCL2 / HMCL 功能总览

详细逐项状态与差距见 [ROADMAP.md](ROADMAP.md)。摘要（✅ 已实现｜🟡 部分｜⬜ 未实现｜🚫 不做）：

| 领域 | Aetheris 现状 |
|---|---|
| 账号 | Microsoft 正版 🟡（需自备 Azure Client ID+Mojang 审核）、外置登录 ✅、多账号 ✅、皮肤/披风 ✅、离线登录 🚫（正版 only） |
| 版本/加载器 | 官方版本 ✅、Fabric/Quilt ✅、Forge/NeoForge/OptiFine 🟡（官方 installer/BMCLAPI 索引）、LiteLoader 🟡、版本隔离 ✅、Java 自动下载 🟡 |
| 下载 | BMCLAPI 镜像 ✅、多线程/断点续传/暂停取消 ✅、文件补全修复 ✅、失败自动换源 🟡 |
| 整合包/内容 | mrpack 一键安装 ✅、CurseForge 🟡（需 API key）、实例导入 PCL2/HMCL/Prism ✅、mrpack/脚本导出 ✅、Modrinth ✅、Mod 依赖检查 ✅、在线整合包浏览 ⬜、Mod 更新检查 ⬜ |
| 实例/存档 | 多实例 ✅、世界 NBT 解析/统计 ✅、存档备份/复制/重命名/删除 ✅、截图/游戏设置/数据包 ✅ |
| 服务器/联机 | 收藏/延迟/SRV/一键加入 ✅、分组排序/servers.dat 互通 ✅、局域网发现 ✅、直连助手 ✅、P2P 陶瓦联机 ⬜（仅可行性说明+接口预留） |
| 体验/诊断 | 首页/主题/公告 ✅、日志/清理/下载记录 ✅、崩溃分析 ✅、JVM 预设/内存推荐/进程/时长 ✅、自更新检查 🟡（不自动替换）、桌面快捷方式 ✅、英文 i18n 🟡（核心界面）、代码签名 ⬜ |

## 已知限制

- Fabric / Quilt 已完整支持；Forge / NeoForge / OptiFine 通过官方 installer 安装（需本机 Java），installer 的实际运行结果取决于其官方程序，未在所有版本上逐一验证。OptiFine 版本索引来自 BMCLAPI 镜像（官方无公开 API）。LiteLoader 仅旧版且官方索引站不稳定。
- CurseForge 整合包的 Mod 文件需要 API key 才能通过官方 API 自动下载；无 key 时生成待下载清单需手动补齐。
- Java 自动下载提供 Temurin JRE 8/17/21；较新游戏版本需要 Java 21 或更高。
- 正版登录依赖你自己的 Azure Client ID 及 Mojang 应用审核（见上）。
- 打包产物未做代码签名/公证。
- 自更新只检查并给出下载链接，不自动替换运行中的程序（需手动下载 Release 产物替换）；英文 i18n 只覆盖核心界面（页签/启动页主要文案/更新·联机页与新 CLI），其余历史文案仍为简体中文。
- 局域网发现依赖组播（224.0.2.60:4445）：防火墙、公司/校园网组播隔离或不同网段时发现不到，请用直连助手输入房主 IP:端口；P2P 陶瓦联机未实现（需中继/打洞/虚拟网卡与原生组件，见 ROADMAP 可行性说明）。
- 服务器分组只存在启动器收藏里，游戏 `servers.dat` 无分组字段，导出时不写入（icon/acceptTextures/hideAddress 与未知字段会保留）。
- 极旧版本（1.5 以前）的 assets 布局与旧式 natives 处理未做专门兼容，重点保证 1.12+ 至最新版的启动命令构造。
