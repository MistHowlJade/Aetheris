# 更新日志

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
