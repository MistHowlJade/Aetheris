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
