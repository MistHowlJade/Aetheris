# 更新日志

## v0.26.0（2026-12-21）
- 前端重设计（设计方案来自 Claude.ai，见 DESIGN.md §14）：弃
  Liquid Glass 毛玻璃，改实色分层——标题栏 40px + 左侧 200px
  分组侧栏（主页/游戏/内容/联机/诊断，底部账户·游戏设置·
  检查更新）+ 内容区 + 底部 28px 状态栏（连接/下载任务/游戏
  运行/Java/版本，点击展开任务面板）。草方块绿强调色
  （#418233），浅底 #F3F4F2、深底 #141615，13px 基准字号，
  圆角封顶 8px，页内无阴影只用边框，Lucide 线宽 1.75，
  动效 ≤180ms 无弹簧无错峰，尊重系统减少动画设置。
- 列表用行不用卡片网格：主页（当前版本大字+启动+已装版本/
  实例/最近游玩行列表）、实例、截图（行+缩略图）等 17 页
  同一设计系统；下载页改工具栏+版本表+右侧详情抽屉+分页。
  背景像素风景降级为可选主题（默认纯色）；深浅双主题跟随
  系统可切换。空状态诚实文案，错误给原因+可操作项。
- API 补齐真实数据：GET /api/status（版本/Java/游戏运行/任务
  计数）、GET /api/history/recent（启动历史与统计）；已装版本
  与实例带 last_played（实例另带累计游玩秒数），无记录为空，
  不造假数据。

## v0.25.0（2026-12-15）
- 界面换 Web 前端：React + Liquid Glass 17 页（`frontend/`，构建产物
  `frontend/dist` 入库），本地 API 服务（`mc_launcher/api.py`，仅绑
  127.0.0.1、token 鉴权、SSE 任务进度）同源托管；无参数启动即起服务
  并用浏览器打开带 token 的地址。旧 Qt 界面保留 `--qt` 入口，
  PySide6 改为可选依赖（`pip install .[qt]`）。
- Tauri 桌面壳（`src-tauri/`）：拉起 Python sidecar（`serve` 子命令，
  stdout JSON 握手端口/token），webview 导航到本地服务；关壳关 stdin，
  sidecar 监听 stdin EOF 自行退出防孤儿（`--no-stdin-watch` 可关，
  终端手动跑不监听）。壳与 sidecar 打包待 CI 构建验证。
- 静态文件鉴权适配浏览器导航：GET 静态/截图文件与 SSE 允许 `?token=`，
  静态以 query 通过时下发 HttpOnly cookie 供子资源（JS/CSS/chunk）使用；
  API 仍须 `X-Aetheris-Token` 请求头，cookie/query 不能调 API。
- 前端与后端真实路由逐项对齐（版本安装/修复、内容启停删、Modrinth
  下载、整合包本地导入、世界备份恢复、账户设备码+外置登录、服务器
  ping、性能预设、崩溃分析、更新/Java 下载等）；无后端能力不留假按钮
  （离线账户、假公告、Modrinth 整合包一键装均已移除/改真实流程）。
- 打包改 Web 版：`Aetheris.spec` 内含 `frontend/dist`、排除
  PySide6/tkinter；serve 的 dist 查找顺序为环境变量
  `AETHERIS_FRONTEND_DIST` > PyInstaller 冻结目录 > 仓库 `frontend/dist`。
- 真端到端体验修复：静态子资源 401 白屏（cookie 方案）、已禁用数据包
  启停/删除 404、favicon 404、性能推荐文案空格。
- CI 跨平台修复（run #31 Win/Mac test_api 失败）：静态根路径 index
  未 resolve，在 macOS 符号链接/Windows 8.3 短名临时目录下被误判
  路径穿越 403；`XDG_CONFIG_HOME` 改为全平台优先，配置/账户等
  存储在 Win/Mac 也能隔离（此前写进 runner 真实目录跨测试污染，
  导致 version_not_selected / not_logged_in 断言被旧状态干扰）。

## v0.24.0（2026-12-15）
- 深度 QA（Xvfb 真窗口逐页操作 + 边界测试）找 bug 并全修：
  配置/实例/服务器 JSON 类型损坏不再启动崩溃或静默旧数据；
  未知 CLI 参数明确报错（新增 --version），不再误启动界面；
  Qt 外置登录 token 改存 JSON 双 token（此前下次启动必失效）；
  GUI 删除世界永远失败（未传 confirm）已修；游戏设置批量
  保存改原子写入（非法值整批不写、备份不被冲）；已禁用
  数据包可正常启用/删除；异步按钮防连点；删除备份/服务器
  加确认框；无选中操作给提示；游戏运行中隐藏「取消下载」；
  详情区不再显示 Python dict；复选框文字可点。
- 代码瘦身不损失功能：删除旧 Tkinter 界面 gui.py（3578 行，
  Qt 17 页全覆盖；其独有控件已补进 Qt：修复 dry-run、
  皮肤 classic/slim 与披风启用、检查更新强制刷新+真实下载
  链接、快捷方式实例/服务器参数），清死代码与重复逻辑。
  源码 22348 → 18752 行（-16.1%）。打包排除 tkinter。
  无 Qt 时界面明确报错提示安装 PySide6，CLI 不受影响。

## v0.23.1（2026-12-15）
- 亲自交互体验后修复（Liquid Glass 版 v0.23.0 未发布即修）：
  未登录/没 Java 点「启动游戏」不再静默后台下载——启动前
  按版本→登录→Java 顺序检查，缺什么主页明确提示并给
  一键引导（去登录/去下载 Java/去选版本）；真正下载时
  主页显示进度条+状态+取消按钮，启动按钮禁用并改文案。
- 打开后加载期关窗口不再崩溃：后台任务改 daemon 线程
  （原 QThread 在版本列表联网的十几秒内关窗会 abort），
  关窗置取消标记并断开信号；版本列表缓存先行秒填下拉，
  无缓存显示「加载中…」占位与状态提示。
- 主题切换去卡顿：只重排顶栏+当前子页（其余页打开时
  再套主题），背景/玻璃/样式表预渲染缓存，切换不叠加
  淡入动画；处理耗时由 300-750ms 降到约 35ms。
- 顺带修：大字版本号与版本下拉同步；浅色玻璃加厚
  （背景不再透进卡片抢戏）；内存滑杆点轨道只步进一档
  防误触、改完自动落盘；下载页新增「全部版本」列表
  （可搜索，旧版本有入口）。

## v0.23.0（2026-12-15）
- 界面改 Apple Liquid Glass 液态玻璃（用户指定，替代 PCL2
  方向；规范核对与落地见 DESIGN.md §13）：半透明玻璃控件层
  浮于内容之上——浮动胶囊顶栏（启动/下载/联机/设置/更多，
  选中系统蓝玻璃胶囊）、左侧玻璃面板/分类栏、玻璃卡片、
  系统蓝 tinted 玻璃胶囊「启动游戏」；高光边缘 + 渐变内
  发光描边 + 柔影模拟折射，背景为程序绘制的 Minecraft
  像素风景（白天/夜晚）让玻璃透出色彩；圆角大而连续
  （卡片 20 / 面板 24 / 顶栏胶囊），按钮/输入框胶囊化，
  深浅双主题跟随系统。Qt 无真实折射，以半透明填充 +
  高光渐变描边 + 预渲染背景模拟。17 页功能全部保留，
  下载页保留「最新版本」卡。
- 设计方法致谢：unslop by Damir Sokolovsky (@heydamir)，
  CC BY 4.0，https://github.com/heydamir/unslop 。

## v0.22.0（2026-12-14）
- 第二轮 unslop（用户试过 v0.21 后评价「还是 AI 味」，指定改
  CurseForge 启动器式布局、纯白和纯黑）：第一轮的安静编辑风
  成了新模板，本轮以 CurseForge App 为框架（见 DESIGN.md
  §11）。纯白 #FFFFFF / 纯黑 #000000 双主题，CF 橙 #F16436
  唯一强调色；最左窄图标栏 + 次左「我的版本/实例」列表栏 +
  主区封面卡网格（方块纹理封面、橙色 Play），顶部搜索，
  卡片小圆角、信息密度提高。Minecraft 性格保留：方块封面、
  带矿石与基岩的地层剖面、黄色标语、玩家腔文案。17 页功能、
  真实数据、跟随系统双主题不变。
- 设计方法致谢：unslop by Damir Sokolovsky (@heydamir)，
  CC BY 4.0，https://github.com/heydamir/unslop 。

## v0.21.0（2026-12-14）
- 界面定版：D4/D5 设计稿做成真软件后，再按 unslop 方法审计一遍
  （审计清单与方向见 DESIGN.md §10）。保留暖白/近黑中性底、
  发丝线、纯文字导航、衬线大版本号、黑/暖白实底启动按钮与
  草绿小面积点缀；砍掉全大写宽字距眉题、01–05 装饰编号、
  全按钮胶囊化、每个标题前的草方块图标、铺满窗口的深色夜景
  （收进主页带框地层剖面）、假「截图」图注、●○★ 符号状态、
  纸纹噪点与像素点阵装饰线。间距全部落 4px 网格，最小字号
  12px、字重上限 600，控件圆角统一 8，点缀色固定草方块绿。
- 双主题：默认跟随系统，设置页可切换跟随系统/浅色/深色并
  持久化，系统深浅变化实时跟随，切换带淡入过渡。浅色主页为
  带框地层剖面（白天），深色同构图夜晚版；其余 16 页纯中性底，
  列表行、发丝线与控件样式全站统一，全部 17 页功能保留。
- 主页读真实数据：当前版本大字、加载器/内存/Java 参数行、
  上次游玩、已安装版本/实例/最近游玩/公告列表，空状态给入口。
- 动效：页面淡入、启动按钮悬停变明度、主题切换淡入，同一条
  ease-out 曲线，无循环动画。截图自检浅/深主页、启动设置、
  内容页并迭代三轮。
- 设计方法致谢：unslop by Damir Sokolovsky (@heydamir)，
  CC BY 4.0，https://github.com/heydamir/unslop 。

## v0.20.0（2026-12-14）
- 去 AI 味改版（用户评价 v0.19「ai味太重」，诊断见 DESIGN.md §7）：
  删除紫青渐变（启动按钮/进度条/滑杆/头像）、发光星球星空 Hero、
  「下午好，旅行者」问候文案、四张 0 统计卡与 SaaS 仪表盘布局。
- 主页改 PCL2 式启动面板：左侧版本选择+纯色启动按钮常驻（底部
  深色边、轻微立体感），右侧已安装版本/实例/最近游玩/公告真实
  列表；没数据时给下载新版本/导入整合包等入口按钮，统计只在有
  记录时以一行小字出现。
- 主题色默认草方块绿 #3a9c4e，设置页可切换启动器蓝/石墨灰；
  旧紫青默认色自动迁移为绿；深色模式改中性灰黑。像素方块地形条
  （低饱和程序绘制）只出现在启动面板顶部，Logo 换草方块。
- 文案直白功能化（选择版本/启动游戏/已安装版本）；卡片圆角 8、
  控件圆角 6、阴影更轻、密度向 PCL2 靠。新增防回潮测试
  （qlineargradient/旅行者字符串断言），共 306 测试。
- Figma 设计稿「Aetheris 启动器界面设计」已建文件，画布绘制待
  审批后补上（脚本已备）。

## v0.19.0（2026-12-14）
- 界面重做：先做设计研究（DESIGN.md：PCL2/HMCL 界面分析、现代桌面
  UI 规范、旧界面诊断、框架评估），结论是 Tkinter 到不了 PCL2 质感
  （无真圆角/阴影/动画/抗锯齿），迁移到 PySide6（Qt）新 GUI
  （mc_launcher/gui_qt.py），核心逻辑全部复用，旧 Tkinter 界面保留
  为 fallback（--tk 强制，Qt 不可用自动回退）。
- 学 PCL2 的「干净」：浅色底 #EEF0F6 + 白卡片 + 大留白、真圆角
  （卡片 12/控件 8）+ 柔和阴影、字号层级（20/15/13/12）、间距
  8pt 系统；一级导航 17 项精简为 5 项（启动/内容/实例/联机/设置），
  原 17 页功能下沉为页内二级胶囊标签，一个不少；成套自绘线性图标
  （消灭 Unicode 符号图标）；页面切换淡入、启动按钮悬停动画。
- Aetheris 神秘感保留在克制处：主页深空渐变 Hero（星点/星球辉光/
  山峦剪影程序绘制）+ 统计卡片 + 紫→青渐变胶囊启动按钮；强调色
  降饱和（#6D5DF0），青色只作点缀；深/浅双主题可切换（默认浅色）。
- 全部 17 页在 Qt 界面可打开操作（整合包/Mod/数据包/下载/实例/
  世界/截图/联机/服务器/账户/游戏设置/日志清理/性能/崩溃/更新），
  启动/登录/安装/加载器/Java 下载等核心流程接通既有模块。
- 打包：新增 PySide6-Essentials 依赖，产物预计由约 15MB 增至
  40–60MB；spec 排除未用 Qt 模块；workflow 需同步安装
  PySide6-Essentials 与 Linux Qt 运行库（见 DESIGN.md §5.3）。
- 新增 Qt GUI 冒烟测试（offscreen 遍历全部页面），共 305 测试。

## v0.18.0（2026-12-14）
- 界面大改：顶部 17 页签改为左侧分组导航栏（游玩/内容/管理/工具，
  图标+选中高亮+悬停变色+可滚动），Canvas 绘制以太星芒 Logo 与
  紫→青渐变分隔线；顶部页面标题+登录状态徽标，底部状态栏。
- 以太主题配色：深空底 #0c0e17、面板 #151827、强调色以太紫
  #7c5cff + 以太青 #38e1c6 点缀（旧默认绿自动迁移为以太紫，
  主题预设新增以太紫/以太青；深/浅色与自定义强调色保持可用）。
- 首页卡片化仪表盘：公告横幅卡（含游玩统计与快捷启动）、
  最近游玩/实例卡片、已装版本与主题设置卡。
- 启动页卡片化：版本与加载器卡、账号卡、设置卡，底部紫→青
  渐变圆角「启动游戏」大按钮+进度条+日志区。
- 全局样式统一：输入框描边聚焦高亮、按钮/滚动条/列表选中色、
  字体优先微软雅黑/PingFang/思源黑体；窗口默认 1180x740，
  最小 980x620。全部功能与页签内容逻辑不变。

## v0.17.0（2026-12-14）
- 改名：云杉启动器（Spruce Launcher）正式更名为 **Aetheris
  启动器**（源自 Aether 以太）。界面标题、CLI（prog 改为
  `aetheris`）、打包产物（Aetheris-windows.exe / Aetheris-macos.zip /
  Aetheris-linux）、spec 文件（Aetheris.spec）、pyproject 包名与
  入口、自更新检查仓库（MistHowlJade/Aetheris）、导出清单
  （aetheris-export.json）、主题强调色预设（云杉绿→以太绿）等
  全面换新名。配置目录仍为通用名 `mc-launcher`、keyring 服务名
  不变，老用户设置与登录状态不受影响、无需迁移。历史版本条目
  保留曾用名。

## v0.16.0（2026-12-13）
- 联机助手：局域网世界发现——监听 Minecraft LAN 组播
  224.0.2.60:4445，解析 `[MOTD]…[/MOTD][AD]端口[/AD]` 广播
  （去颜色码、按 host:port 去重），超时诚实提示、权限/防火墙/
  组播隔离给出排查与直连替代；一键加入（quickPlay/旧版参数）。
- 直连助手：地址解析 + SRV 解析 + 延迟检测（复用 servers SLP）
  + 一键加入参数，离线给排查提示。CLI lan discover/direct/p2p，
  GUI 新增「联机」页签（共 17 页签）。
- 服务器收藏增强：分组（add --group/groups/group/list --group）、
  排序（sort name/address/group/added）与手动移动（move）、
  JSON 导入导出；与游戏 servers.dat NBT 互通（未压缩 NBT，
  name/ip/icon/acceptTextures/hideAddress 读写、未知字段往返
  保留、导出自动备份 servers.dat.bak-*；分组游戏不支持不写入）。
  CLI servers export/import/export-dat/import-dat。
- P2P 陶瓦联机：仅可行性说明（中继/打洞/虚拟网卡/签名/合规）
  与 lan.P2PProvider 接口预留，明确未实现、不伪造可用。
- 对标收尾：ROADMAP 全面勾选更新+剩余差距清单，README 新增
  PCL2/HMCL 功能总览对标表与已知限制补充。

## v0.15.0（2026-12-13）
- 自更新检查：GitHub Release API 查 MistHowlJade/Spruce-Launcher
  最新版，版本比较（v 前缀/CI -build 后缀/预发布排序）、按平台
  挑下载产物、更新日志展示、6 小时缓存+离线回退旧缓存；
  不自动替换运行中的程序，诚实说明手动替换。CLI update check。
- 桌面快捷方式：Windows .lnk（PowerShell WScript.Shell COM，
  失败回退 .bat）与 .url、macOS .command（.app 别名需已有应用包，
  诚实说明）、Linux .desktop（Exec 转义+可执行位）；可指向
  启动器或指定实例/服务器/版本快速启动，不含账号/token。
  CLI shortcut create；launch 版本参数改为可选（按实例/已选
  版本解析，方便快捷方式直达）。
- 英文 i18n 基础：config language zh/en，核心字符串表覆盖 GUI
  全部页签标题、启动页主要标签/按钮、更新/联机页与 CLI
  update/shortcut/language/lan 主要输出；其余历史文案仍简体
  中文，覆盖范围在界面与文档诚实标注。CLI language show/set，
  GUI 新增「更新/快捷方式」页签（含语言切换，重启生效）。

## v0.14.0（2026-12-13）
- JVM 参数预设：默认/G1GC（Aikar 风格调优）/ZGC/低内存，持久化在
  config.json（jvm_preset），启动命令自动注入（用户自定义参数在其后
  可覆盖）；按 Java 版本适配——ZGC 需 Java 15+（21+ 自动分代 ZGC）、
  Java 8 用精简 G1 参数，不满足时中文提示并回退可用参数。
- 内存自动推荐：按系统总/可用内存（Linux /proc/meminfo、macOS
  sysctl、Windows GlobalMemoryStatusEx）与 Mod 数量估算并封顶，
  给出理由；GUI 一键应用推荐内存。
- 启动前检查清单：Java 版本/内存/磁盘剩余/版本文件完整性
  （可含 assets 明细）/账户状态，只读不联网；CLI/GUI 启动时
  自动提示警告（不阻断），jvm check 看完整清单（有错误退出码 1）。
- 游戏进程管理：启动后跟踪 PID 与运行时间，登记 processes.json
  （只含 PID/版本/实例/账户名/java 路径，绝不含完整命令/token），
  CLI process list/kill（只结束已登记 PID、必须 --yes、--force
  强制）、GUI 性能/进程页强制结束按钮；死 PID 登记自动清理。
- 游玩时长：playtime 汇总总时长/平均单次/按版本·实例·账户拆分，
  首页统计与实例卡片联动显示游玩小时；游戏崩溃后自动提示
  首要原因与建议（复用崩溃分析，指向报告文件）。
- GUI 新增「性能/进程」页签（共 15 页签）；CLI jvm presets/show/
  set [--auto-memory]/recommend/check、process list/kill、playtime。

## v0.13.0（2026-12-13）
- level.dat NBT 解析器（纯标准库）：gzip/未压缩、全部 13 种标签
  （Compound/List/数值/字符串/ByteArray/IntArray/LongArray），
  深度与大小上限防损坏文件；读种子（WorldGenSettings.seed/旧
  RandomSeed）、版本/DataVersion、游戏模式/难度/极限/作弊、
  世界时间/游戏日、出生点、生成器、天气、上次游玩与单人玩家
  概要（生命/饱食/经验/维度/位置）。
- 玩家统计：stats/*.json 汇总（1.13+ 与旧格式，游玩小时/死亡/
  击杀/跳跃/移动距离/挖掘合成等分类总量）+ advancements 进度
  完成计数（每玩家与合计）。
- 存档复制/重命名/删除：防路径穿越与符号链接、Windows 保留名
  校验、目标重名保护；复制跳过 session.lock 并同步 level.dat
  世界名（带类型 NBT 回写、其余标签原样保留），重命名同理；
  删除必须显式确认（CLI --yes/GUI 确认框），默认先 zip 备份
  到 backups/ 再删（备份失败不删）。
- GUI「存档备份」页升级为「存档/世界」（列表含版本/模式/种子，
  世界信息/玩家统计/复制/重命名/删除）；CLI world list/info/
  stats/copy/rename/delete（--json）。
- 单元测试增至 269 个（批次 7+8 新增 35：构造 NBT fixture 覆盖
  全部标签、统计/进度、存档操作防穿越、预设适配、内存推荐、
  启动前检查、真实子进程跟踪/强制结束、时长与崩溃提示）；
  GUI 15 页签 Xvfb 冒烟通过。

## v0.12.0（2026-12-13）
- 首页仪表盘：启动历史（history.json 记录版本/实例/账户名/时长/
  退出码，不含 token，CLI/GUI 启动结束自动记录）、最近游玩、
  实例卡片（版本/加载器/Mod 数/上次游玩）、已安装版本列表、
  公告位（优先游戏目录 NOTICE.md，其次 GitHub Release 摘要，
  6 小时缓存+离线回退，获取失败诚实显示暂无公告）。
- 主题系统：深色/浅色模式、强调色预设（云杉绿/天空蓝/紫罗兰/
  落日橙/樱花粉/石墨灰）或自定义 #rrggbb、自定义背景图路径
  （PNG/GIF，首页显示），持久化在 config.json，GUI 即时应用
  （ttk 样式+Listbox/Text 配色遍历刷新）。CLI theme show/set。
- 下载管理完善：下载引擎批次自动记录（版本/整合包下载，
  download-tasks.json 限量保留），下载页任务列表显示进行中
  引擎状态与历史批次（完成/部分失败/取消、文件数、字节数），
  可清空；CLI downloads list [--detail]/clear。
- 日志查看器：launcher/game/crash/JVM 日志列表（大小/时间）、
  关键词+级别过滤搜索、.gz 归档日志读取、导出自动脱敏
  （复用崩溃分析脱敏规则）。GUI「日志 / 清理」页签；
  CLI logs list/show/export。
- 垃圾清理：扫描旧日志（归档/按日期）/崩溃报告/JVM 崩溃/
  .part 残片/缓存目录（大小+类别汇总，可设天数阈值），
  GUI 勾选+确认清理，CLI cleanup scan / clean --yes；
  删除前逐项复核在游戏目录内且属可清理类别，saves/versions/
  mods/libraries/assets/latest.log/options.txt 永不删除。
- 单元测试增至 234 个（历史/主题/公告缓存/仪表盘/下载记录/
  日志过滤脱敏/清理防误删）；GUI 14 页签 Xvfb 冒烟通过
  （含浅色主题切换）。

## v0.11.0（2026-12-13）
- 实例导入：识别 PCL2（versions/<名> 结构 + PCL/Setup.ini 配置、
  版本隔离内容目录）、HMCL（hmcl.json configurations/gameDir +
  hmclversion.cfg）、Prism/MultiMC（instance.cfg + mmc-pack.json
  组件 uid 解析 minecraft/fabric/quilt/forge/neoforge/liteloader）、
  普通 .minecraft（多版本候选、直指 versions/<名>）；目录与 zip
  （安全解压防穿越、单层包裹剥离）均可。导入建隔离实例并复制
  mods/config/resourcepacks/shaderpacks/kubejs/scripts/saves/
  options.txt 等，不复制 versions/libraries/assets，缺失版本与
  未知游戏版本诚实提示；重名保护、--no-copy/--no-saves/--overwrite。
- 实例导出：.mrpack（modrinth.index.json dependencies 含
  minecraft+加载器，本地文件 overrides 方式、files 为空不编造
  下载直链，spruce-export.json 记录 sha1/sha512/大小，可被自家
  整合包解析器读回；默认不含存档，--include-saves 可选）；
  启动脚本 .bat/.sh（完整 java 命令含 classpath/内存/JVM 参数，
  角色名/UUID/token 为 MC_PLAYER_NAME/MC_PLAYER_UUID/
  MC_ACCESS_TOKEN 环境变量占位符，绝不写真实 token，脚本不登录）。
- GUI 实例页新增导入（目录/zip）/导出 mrpack/导出脚本按钮；
  CLI instances detect/import/export-mrpack/export-script。
- 单元测试增至 221 个（四种来源 fixture、导入复制、mrpack 往返、
  脚本占位符与跨平台 classpath 分隔符）。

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
