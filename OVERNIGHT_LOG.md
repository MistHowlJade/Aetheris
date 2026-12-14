# 云杉启动器夜间开发日志（2026-12-11 夜）

用户指令：持续开发新功能+测试，周限额接近 100% 或次日 08:00 HKT 停。
起始用量 25%（23:21 HKT），12-13 19:47 HKT 重置。路线图 a–l 按序推进。

## 第 1 轮 23:21 HKT — 路线图 a：服务器列表与延迟检测（v0.3.0）
- 新增 `mc_launcher/servers.py`：Server List Ping 协议（VarInt、握手、
  Status、Ping/Pong 延迟）、地址解析（host:port / [IPv6]:port / 带协议头容错）、
  DNS SRV（_minecraft._tcp）手写解析、MOTD 聊天组件转纯文本（去 § 颜色码）、
  收藏服务器持久化（servers.json，原子写、损坏条目容错）、并发 ping_many、
  一键加入参数（1.20+ --quickPlayMultiplayer，旧版 --server/--port）。
- CLI：`servers list/add/remove/ping`（list --ping 并发检测）；`launch --server`
  支持收藏名或地址直连。GUI 新增「服务器」页签（添加/删除/检测全部延迟/一键加入）。
- 测试：新增 tests/test_servers.py 24 个（含本地假服务器完整协议流程），
  全套 82 个测试通过（原 58）。
- 未验证：真实服务器延迟——本机沙箱拦截原始 TCP（连接被注入提示文本），
  协议由假服务器测试覆盖；SRV 真实查询同理未验证。
- GitHub：workflow 已由浏览器任务提交（head 28d212f「添加三平台构建 workflow」），
  Actions/Release 产物待后续轮次核实。本轮改动推送见下。
- 推送状态：第 1 轮 push-files 两次因服务重启未完成，远端 head 仍为
  28d212f，改动未上 GitHub；下一轮先核对远端再重试推送（manifest 在
  ~/workspace/spruce-paths.bin）。本轮结束用量 70%（含写小说软件并行消耗）。

## 第 2 轮 01:21 HKT — 路线图 b：崩溃日志分析（v0.4.0）
- 新增 `mc_launcher/crash.py`：发现 crash-reports/*.txt、logs/latest.log、
  logs/*.log.gz、hs_err_pid*.log（按时间倒序，分析优先最新崩溃报告）；
  解析崩溃描述/时间/游戏与 Java 版本/操作系统/异常/堆栈顶部；
  22 条规则识别内存不足（堆/本地）、Java 版本太旧（class file version 换算
  所需 Java）/不匹配、缺失类、Mixin 注入失败、重复 Mod、缺失前置、
  Mod 加载失败、显卡/OpenGL、JVM 本地崩溃、登录失效、网络、磁盘满、
  权限、jar 损坏、Watchdog、栈溢出、存档损坏、渲染崩溃、LWJGL natives、
  并发修改、空指针，给中文解释+建议+证据行；从堆栈/Mod File 推测疑似 Mod；
  证据自动脱敏（accessToken/Bearer/JWT 等）；超大日志只读头+尾（4MB 上限）。
- CLI：`crash list`、`crash analyze [文件] [--json]`（不给文件分析最新崩溃）；
  `__main__` CLI 命令表补 crash。GUI 新增「崩溃分析」页签（列表/双击分析/
  分析最新/结果文本区）。
- 测试：新增 tests/test_crash.py 16 个，全套 98 个通过（原 82）；
  CLI 冒烟（list/analyze/--json）用临时游戏目录验证通过。
- 源码包 ~/workspace/your_files/spruce-launcher.zip 已更新；
  Linux 版未重打（本机环境无 PyInstaller），靠 GitHub Actions 三平台构建。
- GitHub：远端 head 28d212f（workflow 已存在，push 到 main 会触发三平台
  构建+Release）；本轮连同第 1 轮未推的服务器功能一起推送，结果见下行追加。
- 本轮开始用量 70%，结束约 72%。
- 推送结果：第 2 轮 push-files 两次均因服务重启未完成，远端 head 仍为
  28d212f，第 1+2 轮改动都未上 GitHub；manifest 在 ~/workspace/spruce-paths.bin
  （33 文件，排除 workflow），下一轮先核对远端再重试。结束时用量已跳至 97%
  （含写小说软件并行消耗），接近 98% 停止线；若下一轮 >=98%，按指令删任务
  并做最终汇报，推送失败情况须在汇报中明说。

## 收尾 05:34 HKT — 用量达 98%，停止夜间开发
- 本轮开始时用量 97%，随后升至 98%，触发停止线，未再开发新功能
  （刚起草的截图/options 模块已撤销，工作区保持 v0.4.0 完整状态）。
- 全套 98 个测试复跑通过。定时任务 spruce-launcher-overnight 已删除
  （cron.list 核实不存在）。
- GitHub：MistHowlJade/321 远端仍停在 workflow 提交 28d212f，
  v0.3+v0.4 改动在本地与源码包 ~/workspace/your_files/spruce-launcher.zip，
  待下次重试推送；三平台 Release 产物尚未确认。

## 路线图 c（2026-12-13 晚）— 截图管理 + 游戏设置（v0.5.0）
- 新增 `mc_launcher/screenshots.py`：列出 screenshots/ 图片（修改时间倒序）、
  PNG/JPEG 纯标准库读文件头解析尺寸、按名称/去扩展名查找、删除防路径穿越
  与符号链接逃逸（只删目录内直接子图片）、跨平台打开目录命令构造
  （explorer/open/xdg-open，runner 可注入）。
- 新增 `mc_launcher/options.py`：options.txt 解析保留未知键/注释/空行/顺序，
  25 项常用设置元数据（渲染/模拟距离、FOV、亮度、帧率、垂直同步、全屏、
  语言、难度、粒子、画质等，bool/int/float/enum + 范围/别名），校验格式化，
  保存前自动备份 options.txt.bak、原子写、恢复备份。
- CLI：`screenshots list/delete/open-dir`、`options list/get/set`（--json）；
  `__main__` 命令表同步。GUI 新增「截图」页签（列表/详情/PNG 缩略图预览/
  删除/打开目录）与「游戏设置」页签（两列表单/保存/恢复备份提示）。
- 测试：新增 tests/test_screenshots_options.py 28 个，全套 126 个通过；
  CLI 冒烟与 Xvfb GUI 冒烟（页签构建、截图预览、设置保存）通过。
- 版本升 0.5.0（__init__/pyproject/README/CHANGELOG）。
- 未推送 GitHub，待主 agent 推送（本批不改 workflows 与打包文件）。

## 路线图 d（2026-12-13 晚）— 数据包管理 + Mod 依赖检查（v0.6.0）
- 新增 `mc_launcher/datapacks.py`：按世界管理 saves/<世界>/datapacks
  （世界列表复用 backup.list_worlds；列出 zip 与含 pack.mcmeta 的文件夹
  数据包并解析描述/pack_format；导入 zip 校验根目录 pack.mcmeta、重名
  不覆盖；启用/禁用 .disabled；删除/启停防路径穿越与符号链接）。
- 新增 `mc_launcher/modcheck.py`：解析 fabric.mod.json / quilt.mod.json /
  META-INF/mods.toml / neoforge.mods.toml（tomllib，3.10 走极简 TOML
  子集解析）；报告缺失前置、版本不满足、重复 Mod id、breaks（错误）/
  conflicts（警告）命中、无法解析 jar；版本范围支持 >=、>、<=、<、=、
  !=、~、^、*、x 通配、|| 或、空格/逗号与、Maven 区间 [a,b) 与 Fabric
  数组形式；provides 别名、可选依赖版本警告、禁用 jar 跳过；
  minecraft/加载器本体未给版本时不误报。
- CLI：`datapacks worlds/list/import/enable/disable/delete`（--json）、
  `mods check [--json] [--minecraft-version] [--loader-version]`
  （有错误退出码 1）；`__main__` 命令表补 datapacks。
  GUI 新增「数据包」页签（世界选择+列表+导入/启停/删除），
  Mod 页签新增「检查依赖」按钮（后台线程，结果输出到日志）。
- 测试：新增 tests/test_datapacks_modcheck.py 19 个，全套 145 个通过；
  CLI 冒烟（数据包导入/启停/JSON、mods check 缺失前置退出码 1）与
  Xvfb GUI 冒烟（9 页签构建、数据包启停、检查依赖输出）通过。
- 版本升 0.6.0（__init__/pyproject/README/CHANGELOG）。
- 未推送 GitHub，待主 agent 推送（本批不改 workflows 与打包文件）。
- 未验证：真实游戏内数据包生效、真实 Mod 组合（用构造 jar/zip 覆盖解析
  与检查逻辑）；Windows/macOS 打开截图目录命令仅构造层测试。

## 2026-12-13 晚 — 限额重置后继续
- v0.3+v0.4 推送成功 commit f318b1b；路线图 c 截图管理+options 编辑器
  (v0.5.0)、d 数据包管理+Mod 依赖检查 (v0.6.0) 完成，145 测试通过，
  推送 commit bf9cc76。仓库已改名为 MistHowlJade/Spruce-Launcher。
- Actions 构建 #2/#3 失败：Windows/macOS 单元测试失败（Linux 通过），
  无 Release。加 CI annotation 诊断定位：DownloadJavaTest 路径 resolve
  不一致（mac /private、Win 短路径名）、截图 open_dir 测试分隔符。
  已修复并重新推送（见 git 历史），构建结果待核实。
- workflow 里 Release 名称/tag 仍写 v0.2.0（集成无 workflows 权限，
  需浏览器更新）；产物文件名不受影响。
- 构建 #8 成功（commit 7d25da1）：三平台测试+打包全过，Release
  v0.2.0-build.8 发布（tag 名为 workflow 写死，实际代码 v0.6.0）：
  windows.exe 14.5MB / macos.zip 12.7MB / linux 35.2MB。
  https://github.com/MistHowlJade/Spruce-Launcher/releases/tag/v0.2.0-build.8

## 对标 PCL2/HMCL 批次 1+2（2026-12-13 晚）— 整合包 + 下载增强（v0.7/v0.8）
- 新增 ROADMAP.md：PCL2/HMCL 对标清单（账号/版本加载器/下载/整合包
  内容/实例存档/诊断体验），✅/🟡/⬜/🚫 诚实标注，批次 1+2 已勾选。
- v0.7 整合包（mc_launcher/modpack.py）：mrpack 解析安装（files 下载
  sha1/sha512 校验、多源切换、env 过滤、overrides/client-overrides
  防穿越、依赖记录+自动装加载器、建实例）；本地 zip 识别 mrpack/
  CurseForge manifest/普通 .minecraft 结构；CF 无直链无 API key 生成
  pending-downloads.json，有 key 走官方 API；GUI 整合包页签；
  CLI modpack info/install/import。修复空 InstanceStore 因 __len__
  假值被忽略的 bug（测试污染真实 instances.json，已清理）。
- v0.8 下载增强（download.py 重写，旧 API 兼容）：BMCLAPI 镜像重写
  （Mojang 元数据/client/libraries/assets、Fabric/Forge/NeoForge/
  Quilt meta+maven；登录/Modrinth/CF/Adoptium/promotions 不覆盖）；
  DownloadEngine 多线程（进度/速度/ETA/暂停/取消）；Range+.part
  断点续传；installer 文件补全与修复（check/repair，dry-run 报告，
  asset index 缺失时 assets_unchecked 诚实标注）；配置
  download_source/download_threads；GUI 下载页签；CLI download
  source/file、repair、--source/--threads。
- 测试：新增 test_modpack.py 13 个 + test_download.py 16 个（本地
  构造 fixture、mock 下载、127.0.0.1 HTTP 服务器验 Range/并发），
  全套 174 个通过（原 145）；CLI 冒烟（modpack import/instances/
  download source/repair dry-run JSON）与 Xvfb GUI 冒烟（11 页签）
  通过。
- 版本升 0.8.0（__init__/pyproject/README/CHANGELOG v0.7+v0.8）。
- 未验证：真实 mrpack/CF 整合包联网下载、BMCLAPI 镜像真实拉取
  （仅 URL 重写规则+本地服务器验证）、Quilt 自动安装（未实现，
  记录依赖）、Forge/NeoForge installer 在整合包流程中的真实运行。
- 推送与 Release 见下方追加记录（tag v0.2.0-build.N 为 workflow
  写死文案，无法经集成修改，实际代码版本以 __init__ 为准）。

## 对标 PCL2/HMCL 批次 3（2026-12-13 晚）— 加载器补全+版本隔离（v0.9）
- 先重试推送 v0.7+v0.8：成功，commit d873bed（44 文件），远端
  MistHowlJade/Spruce-Launcher main 更新，Actions/Release 待核实。
- Quilt：meta.quiltmc.org/v3 列表/profile（元数据实测 200，profile
  形状与 Fabric 一致），与 Fabric 共用 _install_profile_loader；
  整合包 Quilt 依赖改自动装。OptiFine：BMCLAPI 索引实测
  （1.21.4 HD_U J3，下载 URL Range 实测为 jar），官方无公开 API
  诚实标注；installer（需 Java）/mods 两方式。LiteLoader：
  versions.json 解析+profile 生成；官方站实测 500，失败诚实报错。
- 版本隔离 isolation.py：实例 isolated 开关/目录子集、copy/move
  迁移不覆盖、launch game_directory 拆分（--gameDir=实例目录，
  versions/libraries/assets=基础目录）、一致性检查；CLI/GUI 入口。
- 测试 191/191 通过（新增 17）。未验证：Quilt/OptiFine/LiteLoader
  真实下载安装与启动、OptiFine 安装器 GUI、LiteLoader 官方索引
  （站 500）。

## 对标 PCL2/HMCL 批次 4（2026-12-13 晚）— 账户皮肤+外置登录（v0.10）
- v0.9 推送成功 commit 4b2528d（46 文件），Actions/Release 待核实。
- accounts.py：多账户档案（accounts.json 无 token/密码、防御性剥离
  秘密字段）、当前切换/删除连带清 keyring、SkinClient（Minecraft
  Services profile/skins/capes、multipart 上传、URL 换肤、预览图
  PNG 校验、无 token 明确提示）。auth.py TokenStore 多 key，
  Microsoft 登录按 ms:<uuid> 存 refresh。
- authlib.py：Yggdrasil 元数据/authenticate/refresh/validate/
  invalidate/signout、角色选择、https 强制、latest.json 元数据
  实测（1.2.8 build 56 + sha256）、jar 下载 sha256 校验、
  -javaagent 注入。CLI account/skin/authlib + launch --account；
  GUI「账户」页签（12 页签 Xvfb 冒烟通过），启动按当前账户登录。
- 测试 208/208 通过（新增 17，mock HTTP）；CLI dry-run 外置注入
  冒烟通过。未验证：真实正版皮肤 API、真实 Yggdrasil 服务器登录
  与游戏内注入（无真实账号，按约束不测）。
- v0.10 推送：首次因服务重启中断（核实远端未应用），重试审批超时
  未执行；远端停在 v0.9 commit 4b2528d，v0.10 在本地+源码包，
  manifest ~/workspace/spruce-paths.bin（49 文件），待用户批准重试。

## 对标 PCL2/HMCL 批次 5（2026-12-13 晚）— 实例导入导出（v0.11）
- v0.10 推送重试成功（用户批准）：commit f7eb3a2（49 文件），
  远端 main 已更新；Release 页核实最新仍为 v0.2.0-build.8
  （7d25da1），v0.9/v0.10 构建产物待 CI 完成后再核实。
- porting.py：PCL2（versions/<名>+PCL/Setup.ini 容忍 :/=、
  隔离内容目录）、HMCL（hmcl.json configurations/gameDir/
  selectedMinecraftVersion + hmclversion.cfg）、Prism/MultiMC
  （instance.cfg + mmc-pack.json uid 组件）、普通 .minecraft
  （多候选/直指版本目录）识别；目录/zip 导入（防穿越、剥离包裹层）
  建隔离实例复制内容目录（不复制 versions/libraries/assets，
  缺失版本提示）；mrpack 导出 overrides 方式（files 空、哈希清单
  spruce-export.json、自家解析器往返验证）；启动脚本 bat/sh
  （完整命令、MC_* 环境变量占位符、无真实 token、跨平台
  classpath 分隔符）。CLI instances detect/import/export-*；
  GUI 实例页导入/导出按钮。
- 测试 221/221 通过（新增 13）。未验证：真实 PCL2/HMCL/Prism
  安装目录实测（按公开结构构造 fixture）、导出脚本在 Windows
  实机运行、mrpack 在 Modrinth/其他启动器导入。
- 待推清单（用户休息，审批等明早统一处理，今晚不发起推送）：
  批次 5 v0.11.0 本地完成，待与批次 6 一并推送（manifest 见
  批次 6 记录，~/workspace/spruce-paths.bin）。

## 对标 PCL2/HMCL 批次 6（2026-12-13 晚）— 界面与体验（v0.12）
- experience.py：启动历史（history.json，CLI/GUI 启动结束记录
  版本/实例/账户/时长/退出码，无 token）、首页仪表盘（最近游玩/
  实例卡片 Mod 数与上次游玩/已安装版本/公告 NOTICE 优先+
  GitHub Release 摘要缓存离线回退）、主题（深浅/强调色预设与
  自定义/背景图 PNG·GIF，config 持久化，GUI 即时应用遍历
  Listbox/Text 配色）、下载任务记录（引擎 record_label 批次
  记录 download-tasks.json，下载页任务列表含进行中状态）、
  日志查看器（launcher/game/crash/JVM 列表、关键词/级别过滤、
  .gz 读取、导出脱敏）、垃圾清理（旧日志/崩溃/.part/缓存扫描
  大小、勾选清理、删除复核防误删 saves/versions/latest.log）。
- CLI home/theme/logs/cleanup/downloads；GUI 新增首页（首位）
  与日志/清理页签，共 14 页签。
- 测试 234/234 通过（批次 5+6 新增 26）；Xvfb GUI 冒烟通过
  （14 页签、浅色+天空蓝主题切换）；CLI 冒烟通过（Prism 导入→
  mrpack/脚本导出→home/logs/cleanup/theme/downloads）。
- 未验证：GitHub Release 公告真实联网获取（mock fetcher 验证）、
  背景图真实图片显示（代码路径+冒烟无图状态）、下载记录在真实
  大批量下载下的表现。

## 对标 PCL2/HMCL 批次 7（2026-12-13 晚）— 世界与玩家（v0.13）
- worlds.py：level.dat NBT 解析器（gzip/未压缩、全部 13 种标签、
  深度/大小/长度上限防损坏文件），种子（WorldGenSettings.seed/
  旧 RandomSeed）、版本/DataVersion、模式/难度/极限/作弊、
  世界时间/游戏日、出生点、生成器、天气、单人玩家概要；
  stats/*.json 玩家统计汇总（1.13+ 与旧格式：游玩小时/死亡/
  击杀/跳跃/距离/挖掘合成等分类总量）+ advancements 进度计数；
  存档复制（跳过 session.lock、拒绝符号链接）/重命名（带类型
  NBT 回写同步 LevelName、其余标签原样保留）/删除（必须显式
  确认、默认先 zip 备份、备份失败不删），防穿越/Windows 保留名/
  重名保护。GUI 存档页升级「存档/世界」（列表含版本/模式/种子，
  信息/统计/复制/重命名/删除）；CLI world list/info/stats/
  copy/rename/delete（--json/--yes/--no-backup）。
- 未验证：真实游戏生成的 level.dat（构造 NBT fixture 覆盖全部
  标签与新旧种子字段）、超大存档复制性能。

## 对标 PCL2/HMCL 批次 8（2026-12-13 晚）— JVM/性能+进程（v0.14）
- performance.py：JVM 预设默认/G1GC（Aikar 风格）/ZGC/低内存，
  config.jvm_preset 持久化，启动命令注入（用户参数在后可覆盖），
  Java 版本适配（ZGC 需 15+、21+ 分代 ZGC、Java 8 精简 G1，
  不满足中文提示并回退）；内存自动推荐（Linux /proc/meminfo、
  macOS sysctl、Windows GlobalMemoryStatusEx 读系统内存，
  按 Mod 数估算并封顶给理由）；启动前检查清单（Java/预设适配/
  内存/磁盘/版本文件完整性/账户，只读不联网，CLI/GUI 启动自动
  提示警告不阻断）；游戏进程管理（launch_game 登记 PID 到
  processes.json——只含 PID/版本/实例/账户/java 路径无 token，
  CLI process list/kill 只结束已登记 PID 且必须 --yes，
  GUI 强制结束，死 PID 自动清理）；游玩时长 playtime 汇总
  （总/平均/按版本·实例·账户）与首页统计/实例卡片联动；
  崩溃后自动提示首要原因+建议。GUI 新增「性能/进程」页签
  （共 15 页签）；CLI jvm presets/show/set --auto-memory/
  recommend/check、process、playtime。
- 测试：批次 7+8 新增 35 个（test_worlds/test_performance：
  NBT fixture、统计/进度、存档防穿越、预设适配、内存推荐、
  预检、真实子进程跟踪/强制结束、时长/崩溃提示、启动命令
  联动），全套 269/269 通过；CLI 冒烟（world 全流程含未确认
  删除拒绝、jvm set/show/recommend/check、process/playtime）
  与 Xvfb GUI 冒烟（15 页签、世界信息、预设落盘、预检）通过。
- 未验证：真实游戏进程的强制结束与崩溃提示（用构造子进程/
  崩溃报告验证）、Windows/macOS 系统内存读取与 PID 存活判断
  （代码路径已写，本机 Linux 无法实测）、ZGC/G1GC 参数在真实
  JVM 上的启动效果（本机无 Java）。

## 对标 PCL2/HMCL 批次 9（2026-12-13 晚）— 自更新/快捷方式/i18n（v0.15）
- updater.py：GitHub Release API 查 MistHowlJade/Spruce-Launcher
  最新版，版本比较（v 前缀、CI -build 后缀同版本、预发布排序）、
  按平台挑下载产物、更新日志展示、6 小时缓存+离线回退旧缓存、
  无缓存离线诚实报错；不自动替换运行中程序（诚实说明手动替换）。
- shortcuts.py：Windows .lnk（PowerShell WScript.Shell COM，失败
  回退 .bat）/.url、macOS .command（.app 别名需已有应用包诚实
  说明）、Linux .desktop（Exec 转义、可执行位、桌面目录 XDG
  解析）；指向启动器/指定实例/服务器/版本，不含 token；
  launch 版本参数改可选（按实例/已选版本解析）。
- i18n.py：config language zh/en，核心字符串表（GUI 全部页签
  标题、启动页主要标签/按钮、更新/联机页、CLI 新命令主要输出），
  覆盖范围诚实标注，历史文案仍中文。GUI 新增「更新/快捷方式」
  页（共 16 页签）；CLI update check、shortcut create、
  language show/set。
- 未验证：真实 GitHub Release 联网检查（mock fetcher 验证）、
  Windows .lnk 实机创建与 macOS .command 双击（本机 Linux，
  内容生成与回退逻辑有测试）。

## 对标 PCL2/HMCL 批次 10（2026-12-13 晚）— 联机助手+对标收尾（v0.16）
- lan.py：局域网世界发现（组播 224.0.2.60:4445 监听、MOTD/端口
  解析去颜色码、去重、超时/权限/防火墙诚实提示、一键加入）、
  直连助手（地址解析/SRV/延迟复用 servers、加入参数）、
  servers.dat NBT 互通（未压缩、icon/acceptTextures/hideAddress、
  未知字段往返保留、导出自动备份）；P2P 陶瓦联机仅可行性说明
  （中继/打洞/虚拟网卡/签名/合规）+ P2PProvider 接口预留，
  未实现不伪造。servers 增强：分组/排序/移动/JSON 导入导出。
  GUI 新增「联机」页（共 17 页签）；CLI lan discover/direct/p2p
  与 servers groups/group/sort/move/export/import/export-dat/
  import-dat。
- 对标收尾：ROADMAP 全面勾选（快捷方式/自更新🟡/多语言🟡/
  服务器分组与 servers.dat/局域网/直连/P2P⬜）+剩余差距清单
  8 项；README 功能总览对标表+已知限制补充（自更新不自动替换、
  i18n 覆盖、组播限制、P2P 未实现、分组不入 servers.dat）。
- 测试：批次 9+10 新增 32 个（版本比较/更新缓存离线、快捷方式
  三平台内容与回退、i18n 覆盖与配置持久化、LAN 报文构造解析与
  假 socket 发现去重、直连 SRV/延迟注入、分组排序导入导出、
  servers.dat 往返/未知字段/备份、P2P 未实现诚实），全套
  301/301 通过；CLI 冒烟（language en、shortcut .desktop、
  servers 分组/export/export-dat/import-dat、lan direct、
  lan discover 真实组播监听超时诚实返回）与 Xvfb GUI 冒烟
  （中/英 17 页签、Launch game 英文按钮）通过。
- 未验证：真实局域网游戏广播发现与加入（构造报文+假 socket
  验证，本机无第二台设备/游戏）、真实 servers.dat 游戏内显示
  （按游戏 NBT 格式构造往返验证）、Windows/macOS 快捷方式实机、
  真实 Release 联网更新检查。

## 待推清单（2026-12-13 晚，用户休息，明早统一审批）
- 已推送：v0.10.0 commit f7eb3a2（49 文件，用户已批准）；
  远端 main = f7eb3a2。Release 最新仍 v0.2.0-build.8
  （7d25da1），v0.9/v0.10 的 CI/Release 待明早核实。
- 待审批待推：批次 5 v0.11.0 + 批次 6 v0.12.0 + 批次 7
  v0.13.0 + 批次 8 v0.14.0 + 批次 9 v0.15.0 + 批次 10
  v0.16.0（本地完成，合并一次 snapshot 推送即可）。
  manifest ~/workspace/spruce-paths.bin（63 文件，NUL 分隔，
  排除 .github/workflows/*）；源码包
  ~/workspace/your_files/spruce-launcher.zip 已更新至 v0.16。
  测试 301/301 通过。今晚未发起推送审批（用户已睡觉，
  审批等 2026-12-14），明早用户批准后推送并核实
  Actions/Release，CI 失败再修复。

## v0.11–v0.16 推送（2026-12-14，用户批准）
- 一次性 snapshot 推送 63 文件：commit 5ee91fe，远端 main
  已读回验证 __version__ = 0.16.0。
- Actions run #12：macOS/Linux 测试+打包成功，Windows 2 个
  测试失败（ping 拒绝在 Windows 防火墙下表现为超时；
  CurseForge 待下载清单测试 read_text 未指定 utf-8，
  Windows cp1252 解码中文报错）。已修复测试后重推。
- Release tag 文案 v0.2.0-build.N 为 workflow 写死，
  集成无 workflows 权限修改，如实记录。
- 修复重推 commit 4c4ba0f，Actions run #13 三平台全部成功，
  Release v0.2.0-build.13 已发布（实际代码 v0.16.0）：
  Windows 14.1MB / macOS 12.4MB / Linux 33.8MB。

## 改名 Aetheris v0.17.0（2026-12-14，用户选定）
- 云杉启动器（Spruce Launcher）更名为 Aetheris 启动器
  （源自 Aether 以太）：界面/CLI（prog aetheris）/spec
  （Aetheris.spec）/pyproject/build.py/README/ROADMAP/i18n/
  自更新仓库（MistHowlJade/Aetheris）/导出清单
  （aetheris-export.json）/强调色预设（以太绿）全量换名；
  配置目录 mc-launcher 与 keyring 服务名不变，无需迁移。
- 本地 .github/workflows/build.yml 已同步产物名/spec 名/
  Release 标题为 Aetheris（集成无 workflows 权限推送，
  待经浏览器改远端 workflow 并把仓库改名为 Aetheris）。
- 测试 301/301 通过，Xvfb GUI 冒烟标题「Aetheris 启动器」。
- 源码包改名 ~/workspace/your_files/aetheris.zip；
  旧 spruce-launcher.zip（v0.16）保留。

## v0.21.0 界面定版（2026-12-14）
- D4/D5 设计稿落地为真软件后，按 unslop（Damir Sokolovsky
  @heydamir，CC BY 4.0，github.com/heydamir/unslop）审计收尾：
  审计清单与方向五句记在 DESIGN.md §10。砍眉题/装饰编号/胶囊化/
  全屏夜景/假图注/符号状态/噪点装饰，保留暖中性底、发丝线、
  纯文字导航、衬线大版本号、地层剖面一处色彩时刻。
- 双主题跟随系统/浅/深持久化；306/306 测试通过；截图
  v021-*.png 六张。推送 commit d2a68a31（含此前未推送的
  v0.20 改动），源码包 aetheris.zip 已更新。
