# 更新日志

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
