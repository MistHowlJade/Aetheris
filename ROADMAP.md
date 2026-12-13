# 云杉启动器对标路线图（PCL2 / HMCL）

目标：逐步对标 PCL2（Plain Craft Launcher 2）与 HMCL（Hello Minecraft!
Launcher）的核心能力。云杉是 Python 标准库实现的全平台启动器
（Windows/macOS/Linux），定位不同：不追求像素级复刻界面，而是在
跨平台前提下补齐功能深度。

图例：✅ 已实现（有测试覆盖）｜🟡 部分实现（见说明）｜⬜ 未实现（计划中）
｜🚫 明确不做（见说明）。状态随批次更新，未实现的诚实标注，不虚报。

## 一、账号与启动

| 能力 | PCL2/HMCL | 云杉现状 | 计划 |
|---|---|---|---|
| Microsoft 正版登录 | ✅ | 🟡 设备码 OAuth 全流程已实现，需用户自备 Azure Client ID 并通过 Mojang 应用审核（所有第三方启动器同此限制） | 保持；审核通过后实测 |
| 离线登录 | ✅ | 🚫 不支持离线/盗版启动（项目定位，正版 only） | 不做 |
| 外置登录（authlib-injector / Yggdrasil） | ✅ | ✅ v0.10：元数据/authenticate/refresh/validate/角色选择，jar 下载 sha256 校验，-javaagent 注入；仅合法服务器、强制 https | — |
| 多账号切换 | ✅ | ✅ v0.10：多账户档案（Microsoft+外置），当前切换/删除，token 仅 keyring | — |
| 皮肤/披风管理 | ✅ | ✅ v0.10：Minecraft Services API 查看/预览/上传/URL 换肤/披风切换隐藏 | — |
| 启动参数（内存/JVM/窗口/游戏目录） | ✅ | ✅ | — |
| 版本隔离（每版本独立目录） | ✅ | ✅ v0.9：实例隔离开关，独立 mods/saves/config/resourcepacks/shaderpacks，copy/move 迁移，--gameDir 与基础目录拆分+一致性检查 | — |
| 快速启动/桌面快捷方式 | ✅ | ⬜ | 后续批次 |

## 二、版本与加载器安装

| 能力 | PCL2/HMCL | 云杉现状 | 计划 |
|---|---|---|---|
| 官方版本列表/安装（SHA1 校验） | ✅ | ✅ | — |
| Fabric 安装 | ✅ | ✅ meta API + profile 合并 | — |
| Forge 安装 | ✅ | 🟡 下载官方 installer 用 Java 运行（非静默解析 install_profile） | 后续批次做静默安装 |
| NeoForge 安装 | ✅ | 🟡 同上，官方 installer | 同上 |
| Quilt 安装 | ✅ | ✅ v0.9：meta.quiltmc.org profile 合并一键安装，整合包 Quilt 依赖自动装 | — |
| OptiFine 安装 | ✅ | 🟡 v0.9：BMCLAPI 索引查询（官方无公开 API，诚实标注）+ installer 运行/mods 两种方式 | — |
| LiteLoader / 旧版本特殊处理 | ✅ | 🟡 v0.9：≤1.12.2 版本列表/profile 生成安装/说明；官方索引站不稳定时报错 | — |
| Java 自动下载/多版本管理 | ✅ | 🟡 Temurin JRE 8/17/21 自动下载；无多 Java 列表管理 UI | 后续批次 |
| 按版本自动选 Java | ✅ | 🟡 按 javaVersion 提示/校验，未自动切换已装多版本 | 后续批次 |

## 三、下载

| 能力 | PCL2/HMCL | 云杉现状 | 计划 |
|---|---|---|---|
| 镜像源切换（BMCLAPI 等） | ✅ | ✅ v0.8：官方/BMCLAPI，覆盖 Mojang 元数据/client/libraries/assets、Fabric/Forge/NeoForge/Quilt meta 与 maven；登录、Modrinth、CurseForge、Adoptium、Forge promotions 不走镜像 | 后续可加 MCBBS 等更多源 |
| 多线程并发下载 | ✅ | ✅ v0.8：任务队列+worker 池（1–64 线程），聚合进度/速度/ETA | — |
| 断点续传 | ✅ | ✅ v0.8：Range + .part，服务器不支持 Range 时自动重下 | — |
| 暂停/取消下载 | ✅ | ✅ v0.8：引擎 pause/resume/cancel，GUI 下载页按钮 | — |
| 文件补全与修复 | ✅ | ✅ v0.8：按 version JSON 校验 client/libraries/natives/assets，dry-run 报告+自动重下 | — |
| 下载失败自动换源重试 | ✅ | 🟡 整合包多下载源自动切换；游戏文件失败需手动切源重试 | 后续批次 |

## 四、整合包与内容

| 能力 | PCL2/HMCL | 云杉现状 | 计划 |
|---|---|---|---|
| Modrinth .mrpack 一键安装 | ✅ | ✅ v0.7：index 解析、sha1/sha512 校验、env 过滤、overrides/client-overrides 防穿越、依赖记录+自动装加载器、建实例 | — |
| CurseForge 整合包导入 | ✅ | 🟡 v0.7：manifest 解析+overrides；无 API key 且无直链时生成待下载清单（有 key 走官方 API，有直链字段直接下） | 后续批次内置 key 申请引导 |
| 普通 .minecraft zip 导入 | ✅ | ✅ v0.7：结构识别、顶层目录剥离、防穿越 | — |
| 整合包导出（mrpack/CF） | ✅ | ⬜ | 后续批次 |
| 在线整合包浏览/搜索安装 | ✅ | ⬜（Modrinth 单 Mod 搜索下载已有） | 后续批次 |
| Mod/资源包/光影管理+Modrinth 下载 | ✅ | ✅ 列表/导入/启停/删除/搜索下载 | — |
| CurseForge Mod 搜索下载 | ✅ | ⬜ 需 API key | 后续批次 |
| Mod 更新检查 | ✅ | ⬜ | 后续批次 |
| Mod 依赖/冲突检查 | 🟡 | ✅ Fabric/Quilt/Forge/NeoForge 描述解析+版本范围 | — |
| 数据包管理 | 🟡 | ✅ 按世界导入/启停/删除 | — |

## 五、实例与存档

| 能力 | PCL2/HMCL | 云杉现状 | 计划 |
|---|---|---|---|
| 多实例/配置档案 | ✅ | ✅ | — |
| 实例导入/导出 | ✅ | ⬜ | 后续批次 |
| 存档备份/恢复 | ✅ | ✅ zip 备份、恢复前自动备份 | — |
| 世界解析（种子/版本/难度等 NBT） | ✅ | ⬜ | 后续批次 |
| 截图管理 | 🟡 | ✅ 列表/预览/删除/打开目录 | — |
| 游戏设置编辑（options.txt） | 🟡 | ✅ 25 项常用设置+备份恢复 | — |
| 服务器列表/延迟/一键加入 | ✅ | ✅ SLP 协议+SRV+并发检测 | — |

## 六、诊断与体验

| 能力 | PCL2/HMCL | 云杉现状 | 计划 |
|---|---|---|---|
| 崩溃日志分析 | ✅ | ✅ 规则匹配+中文建议+脱敏 | — |
| 游戏日志实时显示 | ✅ | ✅ | — |
| 首页/公告/主题/背景自定义 | ✅ | ⬜ 深色固定主题 | 后续批次 |
| 启动器自更新 | ✅ | ⬜ 靠 GitHub Release 手动下载 | 后续批次 |
| 多语言 | ✅ | ⬜ 简体中文 | 视需求 |
| 代码签名/公证 | 🟡 | ⬜ 产物未签名（SmartScreen/Gatekeeper 提示） | 需证书，暂缓 |

## 批次记录

- [x] 批次 1（v0.7.0）：整合包一键安装——mrpack 解析安装、本地 zip
  导入（mrpack/CurseForge/普通结构）、CurseForge manifest 基础解析
  （无 key 生成待下载清单）、GUI 整合包页签、CLI modpack
  info/install/import。
- [x] 批次 2（v0.8.0）：下载增强——BMCLAPI 镜像源切换、多线程并发
  下载引擎（进度/速度/ETA/暂停/取消）、断点续传、文件补全与修复
  （dry-run 报告）、GUI 下载页签、CLI download/repair。
- [x] 批次 3（v0.9.0）：加载器补全+版本隔离——Quilt 一键安装（整合包
  自动装接通）、OptiFine 查询/安装（BMCLAPI 索引诚实标注，
  installer/mods 两方式）、LiteLoader 旧版入口、实例版本隔离
  （独立目录/迁移/gameDir 一致性）。
- [x] 批次 4（v0.10.0）：账户与皮肤+外置登录——多账户档案切换、
  皮肤/披风预览与更换（Minecraft Services API）、authlib-injector
  外置登录（Yggdrasil 全流程 + javaagent 注入）。
- [ ] 后续批次候选：实例导入导出、世界 NBT 解析、
  JVM 预设、首页/主题、启动器自更新、Forge/NeoForge 静默安装、
  整合包导出、Mod 更新检查。
