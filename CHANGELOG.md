# 更新日志

## v0.10.0（2026-12-13）
- 多账户档案：accounts.json 存非敏感档案（Microsoft/authlib 类型、
  显示名、uuid、外置服务器/用户名），当前账户切换、删除（连带清
  keyring token）；token 不明文落盘——refresh/access token 仅进系统
  keyring（每账户一个条目），无 keyring 不持久化。CLI
  `account list/add-microsoft/add-authlib/use/remove`，
  `launch --account <id/角色名> [--role]`。
- 皮肤/披风：Minecraft Services API 客户端（profile/skins/capes）：
  查看当前皮肤/披风与可用披风、预览图下载、上传皮肤 PNG 文件
  （multipart）/URL 更换（classic/slim）、重置皮肤、披风切换/隐藏；
  无正版 token 明确提示。CLI `skin show [--preview]/upload/url/reset/
  cape/hide-cape`，GUI 新增「账户」页签（含皮肤预览图）。
- authlib-injector 外置登录：用户自填合法 Yggdrasil 服务器（强制
  https，localhost 除外），元数据获取、authenticate/refresh/validate/
  invalidate/signout、角色选择；启动自动下载 authlib-injector jar
  （latest.json 元数据 + sha256 校验）并注入
  `-javaagent:<jar>=<服务器>`。密码只用于当次登录、不落盘不写日志；
  明确不支持离线/盗版绕过。CLI `authlib metadata/login/validate/download`。
- 单元测试增至 208 个（账户存储/皮肤 API/authlib 全 mock）。

## v0.9.0（2026-12-13）
- Quilt 一键安装：meta.quiltmc.org/v3 loader 列表（beta 识别稳定版）+
  profile 合并（与 Fabric 共用逻辑）+ libraries 下载；整合包 Quilt
  依赖接通自动装；GUI 加载器下拉新增 quilt，CLI `quilt list-loaders/install`。
- OptiFine：版本查询与安装入口。官方无公开版本 API，索引与 jar 下载
  使用 BMCLAPI 镜像接口并诚实标注；installer 方式下载 jar 用 Java
  运行官方安装器（无 Java 明确提示且不白下载），mods 方式放进 mods/
  配合 Forge。CLI `optifine list/install [--patch] [--mode]`，GUI 同入口。
- LiteLoader 旧版可选入口（≤1.12.2）：versions.json 解析、生成独立
  profile（LaunchWrapper+LiteLoaderTweaker）安装、安装说明；官方索引
  站不稳定时诚实报错。CLI `liteloader list/info/install`。
- 版本隔离完善：实例 isolated 开关 + 隔离目录子集（mods/saves/config/
  resourcepacks/shaderpacks），迁移现有内容 copy/move（不覆盖已有），
  启动 --gameDir 指向实例目录而 versions/libraries/assets 共享基础
  目录，gameDir 一致性检查。CLI `instances add --isolated` /
  `instances isolate [--migrate] [--disable]` / `instances check` /
  `launch --instance`；GUI 实例页隔离勾选+迁移方式+应用按钮，
  启动自动用当前隔离实例。
- 单元测试增至 191 个（Quilt/OptiFine/LiteLoader mock 元数据、隔离
  迁移与启动一致性）。

## v0.8.0（2026-12-13）
- 下载增强：BMCLAPI 镜像源切换（配置 download_source + GUI 下载页签
  + CLI `download source` / `--source`；URL 重写覆盖 piston-meta/
  piston-data/launchermeta/launcher、resources.download→/assets、
  libraries.minecraft.net 与 Fabric/Forge/NeoForge/Quilt maven→/maven、
  Fabric/Quilt meta；登录/Modrinth/CurseForge/Adoptium/Forge
  promotions 不走镜像，诚实标注）。
- 多线程并发下载引擎 DownloadEngine：任务队列、1–64 worker、聚合
  进度/速度/ETA、pause/resume/cancel；版本安装与整合包下载接入，
  旧 download_file 签名兼容。GUI 下载页签（源/线程设置、暂停/继续/
  取消、修复入口），CLI `--threads`。
- 断点续传：.part + Range 请求，服务器回 206 追加、回 200 重下，
  哈希失败删 .part，取消保留 .part。
- 文件补全与修复：按 version JSON 校验 client/libraries/natives/
  asset index/assets objects 缺失或哈希不符并重下，dry-run 报告
  （CLI `repair <版本> [--dry-run] [--json]`，退出码区分健康与否）。
- 新增 ROADMAP.md：PCL2/HMCL 对标清单、现状/差距/计划，批次勾选。
- 单元测试增至 174 个（本地 HTTP 服务器验续传/并发，修复全流程）。

## v0.7.0（2026-12-13）
- 整合包一键安装：Modrinth .mrpack 解析（modrinth.index.json）、
  files 并发下载 + sha1/sha512 校验 + 多下载源自动切换、env
  client/server 过滤、overrides/client-overrides 解压防路径穿越、
  dependencies 记录 Minecraft/Fabric/Forge/Quilt/NeoForge 并尽量
  调用现有安装逻辑自动装（Quilt 暂手动）、自动创建实例。
- 本地整合包 zip 导入：自动识别 mrpack / CurseForge manifest.json /
  普通 .minecraft 结构（顶层单目录包裹自动剥离）。
- CurseForge manifest 基础解析：files projectID/fileID、modLoaders、
  overrides；有直链字段直接下载，有 API key（CURSEFORGE_API_KEY）
  走官方 API，无 key 明确提示并生成 pending-downloads.json 待下载
  清单。
- GUI 新增「整合包」页签（选文件/看信息/一键安装）；CLI
  `modpack info/install/import`。

## v0.6.0（2026-12-13）
- 数据包管理：按世界列出/导入（校验 pack.mcmeta）/启用/禁用/删除
  saves/<世界>/datapacks 数据包（zip 与文件夹形式，防路径穿越）；
  CLI `datapacks worlds/list/import/enable/disable/delete`，
  GUI 新增「数据包」页签（世界选择+列表+导入/启停/删除）。
- Mod 依赖/冲突检查：解析 fabric.mod.json / quilt.mod.json /
  META-INF/mods.toml / neoforge.mods.toml，报告缺失前置、版本不满足
  （>=、>、<=、<、=、!=、~、^、*、x 通配、||、空格与、Maven 区间）、
  重复 Mod id、breaks/conflicts 命中、无法解析的 jar，禁用 jar 跳过；
  CLI `mods check [--json] [--minecraft-version] [--loader-version]`
  （有错误退出码 1），GUI Mod 页签新增「检查依赖」按钮。
- 单元测试增至 145 个。

## v0.5.0（2026-12-13）
- 截图管理：列出 screenshots/ 图片（PNG/JPEG 纯标准库读头解析尺寸）、
  删除（防路径穿越/符号链接逃逸）、跨平台打开目录、按名称查找；
  CLI `screenshots list/delete/open-dir`，GUI「截图」页签（PNG 预览）。
- 游戏设置：options.txt 解析保留未知键/注释/顺序，25 项常用设置元数据
  （中文名、类型、范围/枚举）与校验格式化，保存自动备份 options.txt.bak、
  原子写、可恢复备份；CLI `options list/get/set`，GUI「游戏设置」页签。
- 单元测试增至 126 个。

## v0.4.0（2026-12-12 夜）
- 崩溃日志分析：解析 crash-reports / logs/latest.log / hs_err JVM 崩溃日志，
  识别内存不足、Java 版本不匹配、缺失依赖、Mixin 冲突、重复 Mod、
  显卡/OpenGL、存档损坏、网络/权限/磁盘等常见原因，给出中文解释与建议；
  提取崩溃描述、异常、堆栈顶部与疑似相关 Mod，证据自动脱敏 token。
  CLI：`crash list` / `crash analyze [文件] [--json]`；GUI 新增「崩溃分析」页签。

## v0.3.0（2026-12-11 夜）
- 服务器列表与延迟检测：Server List Ping 协议（握手/状态/Ping-Pong）、
  SRV 记录解析、MOTD 纯文本化、收藏服务器持久化、并发检测、
  一键加入（`launch --server`、GUI「服务器」页签）。
- 单元测试增至 82 个（含本地假服务器协议测试）。

## v0.2.0
- Fabric/Forge/NeoForge、Mod/资源包/光影管理（Modrinth）、多实例、
  Java 自动下载（Temurin）、存档备份/恢复。

## v0.1.0
- 官方版本列表/安装（SHA1 校验）、Java 检测、Microsoft 正版登录、
  启动命令构造、Tkinter GUI + CLI、三平台 CI 打包。
