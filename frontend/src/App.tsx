import {
  lazy,
  Suspense,
  useEffect,
  useState,
  type ComponentType,
} from 'react';
import { AnimatePresence, MotionConfig, motion } from 'framer-motion';
import {
  Boxes,
  Camera,
  ChevronUp,
  CircleUserRound,
  Download,
  FileWarning,
  Gauge,
  Globe2,
  Home as HomeIcon,
  Image as ImageIcon,
  Layers,
  Loader2,
  MonitorSmartphone,
  Moon,
  Package,
  Play,
  Puzzle,
  RefreshCw,
  ScrollText,
  Server,
  Settings2,
  SlidersHorizontal,
  Sun,
  Wifi,
} from 'lucide-react';
import Background from './components/Background';
import { TaskList, ease } from './components/ui';
import { AppProviders, useApi, useTasks } from './hooks';
import { api, asRow, b, n, s } from './api';
import { NavCtx, type PageId } from './nav';

const Home = lazy(() => import('./pages/Home'));
const LaunchSettings = lazy(() =>
  import('./pages/Launch').then((m) => ({ default: m.LaunchSettings })),
);
const Downloads = lazy(() =>
  import('./pages/Launch').then((m) => ({ default: m.Downloads })),
);
const Modpacks = lazy(() =>
  import('./pages/Content').then((m) => ({ default: m.Modpacks })),
);
const Mods = lazy(() =>
  import('./pages/Content').then((m) => ({ default: m.Mods })),
);
const Datapacks = lazy(() =>
  import('./pages/Content').then((m) => ({ default: m.Datapacks })),
);
const Instances = lazy(() =>
  import('./pages/Instances').then((m) => ({ default: m.Instances })),
);
const Worlds = lazy(() =>
  import('./pages/Instances').then((m) => ({ default: m.Worlds })),
);
const Screenshots = lazy(() =>
  import('./pages/Instances').then((m) => ({ default: m.Screenshots })),
);
const Lan = lazy(() =>
  import('./pages/Network').then((m) => ({ default: m.Lan })),
);
const Servers = lazy(() =>
  import('./pages/Network').then((m) => ({ default: m.Servers })),
);
const Accounts = lazy(() =>
  import('./pages/Settings').then((m) => ({ default: m.Accounts })),
);
const GameSettings = lazy(() =>
  import('./pages/Settings').then((m) => ({ default: m.GameSettings })),
);
const Logs = lazy(() =>
  import('./pages/Settings').then((m) => ({ default: m.Logs })),
);
const Performance = lazy(() =>
  import('./pages/Settings').then((m) => ({ default: m.Performance })),
);
const Crash = lazy(() =>
  import('./pages/Settings').then((m) => ({ default: m.Crash })),
);
const Update = lazy(() =>
  import('./pages/Settings').then((m) => ({ default: m.Update })),
);

interface NavItem {
  id: PageId;
  label: string;
  icon: ComponentType<{ size?: number | string }>;
}

/** 分组侧栏（Claude 方案）：主页 / 游戏 / 内容 / 联机 / 诊断，底部账户·游戏设置·检查更新 */
const NAV_GROUPS: { label: string; items: NavItem[] }[] = [
  { label: '', items: [{ id: 'home', label: '主页', icon: HomeIcon }] },
  {
    label: '游戏',
    items: [
      { id: 'launch-settings', label: '启动设置', icon: SlidersHorizontal },
      { id: 'downloads', label: '下载版本', icon: Download },
      { id: 'instances', label: '实例', icon: Boxes },
      { id: 'worlds', label: '世界', icon: Globe2 },
      { id: 'screenshots', label: '截图', icon: Camera },
    ],
  },
  {
    label: '内容',
    items: [
      { id: 'modpacks', label: '整合包', icon: Package },
      { id: 'mods', label: 'Mod', icon: Puzzle },
      { id: 'datapacks', label: '数据包', icon: Layers },
    ],
  },
  {
    label: '联机',
    items: [
      { id: 'lan', label: '局域网', icon: Wifi },
      { id: 'servers', label: '服务器', icon: Server },
    ],
  },
  {
    label: '诊断',
    items: [
      { id: 'logs', label: '日志', icon: ScrollText },
      { id: 'performance', label: '性能', icon: Gauge },
      { id: 'crash', label: '崩溃分析', icon: FileWarning },
    ],
  },
];

const NAV_BOTTOM: NavItem[] = [
  { id: 'accounts', label: '账户', icon: CircleUserRound },
  { id: 'game-settings', label: '游戏设置', icon: Settings2 },
  { id: 'update', label: '检查更新', icon: RefreshCw },
];

const PAGE_LABELS: Record<PageId, string> = Object.fromEntries(
  [...NAV_GROUPS.flatMap((g) => g.items), ...NAV_BOTTOM].map((i) => [
    i.id,
    i.label,
  ]),
) as Record<PageId, string>;

const PAGES: Record<PageId, ComponentType> = {
  home: Home,
  'launch-settings': LaunchSettings,
  modpacks: Modpacks,
  mods: Mods,
  datapacks: Datapacks,
  downloads: Downloads,
  instances: Instances,
  worlds: Worlds,
  screenshots: Screenshots,
  lan: Lan,
  servers: Servers,
  accounts: Accounts,
  'game-settings': GameSettings,
  logs: Logs,
  performance: Performance,
  crash: Crash,
  update: Update,
};

type ThemePref = 'system' | 'light' | 'dark';

function useTheme() {
  const [pref, setPref] = useState<ThemePref>(() => {
    try {
      const v = localStorage.getItem('aetheris-theme');
      return v === 'light' || v === 'dark' || v === 'system' ? v : 'system';
    } catch {
      return 'system';
    }
  });

  useEffect(() => {
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const apply = () => {
      const dark = pref === 'dark' || (pref === 'system' && mq.matches);
      document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    };
    apply();
    try {
      localStorage.setItem('aetheris-theme', pref);
    } catch {
      /* 忽略 */
    }
    mq.addEventListener('change', apply);
    return () => mq.removeEventListener('change', apply);
  }, [pref]);

  return { pref, setPref };
}

/** 背景图是可选主题，默认纯色 */
function useBackground() {
  const [on, setOn] = useState(() => {
    try {
      return localStorage.getItem('aetheris-background') === 'scene';
    } catch {
      return false;
    }
  });
  const toggle = () => {
    setOn((v) => {
      try {
        localStorage.setItem('aetheris-background', v ? 'solid' : 'scene');
      } catch {
        /* 忽略 */
      }
      return !v;
    });
  };
  return { on, toggle };
}

function TitleBar({
  page,
  pref,
  setPref,
  bgOn,
  toggleBg,
}: {
  page: PageId;
  pref: ThemePref;
  setPref: (p: ThemePref) => void;
  bgOn: boolean;
  toggleBg: () => void;
}) {
  const themes: {
    key: ThemePref;
    label: string;
    icon: ComponentType<{ size?: number | string }>;
  }[] = [
    { key: 'system', label: '跟随系统', icon: MonitorSmartphone },
    { key: 'light', label: '浅色', icon: Sun },
    { key: 'dark', label: '深色', icon: Moon },
  ];
  return (
    <header
      className="flex h-10 flex-none items-center gap-3 px-3"
      style={{
        background: 'var(--chrome)',
        borderBottom: '1px solid var(--border)',
      }}
    >
      {/* 草方块标记：绿顶 + 泥土身，纯色块无渐变 */}
      <div
        className="flex-none overflow-hidden"
        style={{ width: 20, height: 20, borderRadius: 4 }}
        aria-hidden="true"
      >
        <div style={{ height: 7, background: '#4c9a3f' }} />
        <div style={{ height: 13, background: '#7a5a3e' }} />
      </div>
      <span className="text-[13.5px] font-semibold">Aetheris</span>
      <span style={{ color: 'var(--border-strong)' }} aria-hidden="true">
        |
      </span>
      <span className="text-[13px]" style={{ color: 'var(--text-2)' }}>
        {PAGE_LABELS[page]}
      </span>
      <div className="flex-1" />
      <button
        className="btn btn-sm"
        onClick={toggleBg}
        aria-pressed={bgOn}
        title={bgOn ? '背景：像素风景（点击切回纯色）' : '背景：纯色（点击启用像素风景）'}
      >
        <ImageIcon size={13} />
        {bgOn ? '风景背景' : '纯色背景'}
      </button>
      <div className="segmented" role="radiogroup" aria-label="外观主题">
        {themes.map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            role="radio"
            aria-checked={pref === key}
            title={label}
            onClick={() => setPref(key)}
          >
            <Icon size={13} />
            <span className="max-lg:hidden">{label}</span>
          </button>
        ))}
      </div>
    </header>
  );
}

function NavButton({
  item,
  active,
  go,
}: {
  item: NavItem;
  active: boolean;
  go: (p: PageId) => void;
}) {
  const Icon = item.icon;
  return (
    <button
      onClick={() => go(item.id)}
      aria-current={active ? 'page' : undefined}
      title={item.label}
      className="relative flex h-[30px] w-full items-center gap-2 px-2.5 text-left text-[13px] max-md:justify-center max-md:px-0"
      style={{
        borderRadius: 6,
        background: active ? 'var(--accent-soft)' : undefined,
        color: active ? 'var(--accent-text)' : 'var(--text)',
        fontWeight: active ? 600 : 400,
        transition: 'background 0.12s ease-out',
      }}
      onMouseEnter={(e) => {
        if (!active) e.currentTarget.style.background = 'var(--hover)';
      }}
      onMouseLeave={(e) => {
        e.currentTarget.style.background = active ? 'var(--accent-soft)' : '';
      }}
    >
      {active && (
        <span
          className="absolute left-0 top-1/2 -translate-y-1/2"
          style={{
            width: 3,
            height: 16,
            borderRadius: 2,
            background: 'var(--accent)',
          }}
          aria-hidden="true"
        />
      )}
      <Icon size={16} />
      <span className="max-md:hidden">{item.label}</span>
    </button>
  );
}

function Sidebar({
  page,
  go,
}: {
  page: PageId;
  go: (p: PageId) => void;
}) {
  return (
    <aside
      className="flex w-[200px] flex-none flex-col max-md:w-[52px]"
      style={{
        background: 'var(--chrome)',
        borderRight: '1px solid var(--border)',
      }}
    >
      <nav
        className="scroll-area min-h-0 flex-1 overflow-y-auto px-2 py-2"
        aria-label="主导航"
      >
        {NAV_GROUPS.map((group, gi) => (
          <div key={group.label || gi} className={gi > 0 ? 'mt-3' : ''}>
            {group.label && (
              <p
                className="px-2.5 pb-1 text-[11px] font-semibold tracking-wider max-md:hidden"
                style={{ color: 'var(--text-3)' }}
              >
                {group.label}
              </p>
            )}
            <div className="flex flex-col gap-px">
              {group.items.map((item) => (
                <NavButton
                  key={item.id}
                  item={item}
                  active={page === item.id}
                  go={go}
                />
              ))}
            </div>
          </div>
        ))}
      </nav>
      <div
        className="flex flex-col gap-px px-2 py-2"
        style={{ borderTop: '1px solid var(--border)' }}
      >
        {NAV_BOTTOM.map((item) => (
          <NavButton key={item.id} item={item} active={page === item.id} go={go} />
        ))}
      </div>
    </aside>
  );
}

/** 底部 28px 状态栏：连接 / 任务 / 游戏运行 / Java / 版本，点击展开任务面板 */
function StatusBar() {
  const { connected, tasks } = useTasks();
  const [open, setOpen] = useState(false);
  const statusQ = useApi(() => api.get('/api/status').catch(() => ({})), []);
  const status = asRow(statusQ.data);
  const java = asRow(status.java);
  const javaFound = b(java, 'found');
  const javaMajor = n(java, 'major');
  const version = s(status, 'version');
  const running = tasks.filter((t) => t.status === 'running');
  const first = running[0];
  const gameRunning =
    b(status, 'game_running') ||
    tasks.some((t) => t.status === 'running' && t.label.startsWith('启动'));

  // 任务变化时刷新 Java/版本/运行状态
  const taskSig = tasks.map((t) => `${t.id}:${t.status}`).join(',');
  useEffect(() => {
    if (taskSig) statusQ.reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [taskSig]);

  return (
    <div className="relative flex-none">
      <AnimatePresence>
        {open && (
          <motion.div
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 4 }}
            transition={ease}
            className="absolute bottom-full right-2 z-40 mb-1.5 w-[380px] max-w-[calc(100vw-16px)]"
            style={{ boxShadow: 'var(--overlay-shadow)', borderRadius: 8 }}
          >
            {tasks.length > 0 ? (
              <TaskList />
            ) : (
              <div className="panel px-3.5 py-3 text-[12.5px]" style={{ color: 'var(--text-2)' }}>
                当前没有下载或启动任务。开始下载版本后，进度会显示在这里。
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>
      <button
        className="flex h-7 w-full items-center gap-4 px-3 text-left text-[12px]"
        style={{
          background: 'var(--chrome)',
          borderTop: '1px solid var(--border)',
          color: 'var(--text-2)',
          cursor: 'pointer',
        }}
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        title="点击展开任务面板"
      >
        <span className="flex items-center gap-1.5">
          <span
            className="inline-block h-1.5 w-1.5 rounded-full"
            style={{ background: connected ? 'var(--success)' : 'var(--danger)' }}
          />
          {connected ? '本地服务已连接' : '等待本地服务'}
        </span>
        <span className="flex min-w-0 items-center gap-1.5">
          {first ? (
            <>
              <Loader2 size={12} className="spin flex-none" style={{ color: 'var(--accent-text)' }} />
              <span className="truncate">
                {first.label}
                {first.percent != null ? ` · ${Math.round(first.percent)}%` : ''}
                {running.length > 1 ? `（共 ${running.length} 个任务）` : ''}
              </span>
            </>
          ) : (
            '无进行中任务'
          )}
        </span>
        <span className="flex items-center gap-1.5 max-sm:hidden">
          <Play size={11} />
          {gameRunning ? '游戏运行中' : '游戏未运行'}
        </span>
        <div className="flex-1" />
        <span className="tnum max-sm:hidden">
          {javaFound
            ? `Java ${javaMajor ?? s(java, 'version')}`
            : '未检测到 Java'}
        </span>
        {version && <span className="tnum">Aetheris v{version}</span>}
        <ChevronUp
          size={13}
          style={{
            transform: open ? 'rotate(180deg)' : undefined,
            transition: 'transform 0.16s ease-out',
          }}
        />
      </button>
    </div>
  );
}

export default function App() {
  const [page, setPage] = useState<PageId>('home');
  const { pref, setPref } = useTheme();
  const bg = useBackground();
  const Page = PAGES[page];

  return (
    <MotionConfig reducedMotion="user">
      <AppProviders>
        <NavCtx.Provider value={setPage}>
          {bg.on && <Background />}
          <div className="relative flex h-full flex-col">
            <TitleBar
              page={page}
              pref={pref}
              setPref={setPref}
              bgOn={bg.on}
              toggleBg={bg.toggle}
            />
            <div className="flex min-h-0 flex-1">
              <Sidebar page={page} go={setPage} />
              <main
                className="scroll-area min-w-0 flex-1 overflow-y-auto"
                style={{ background: bg.on ? 'transparent' : 'var(--bg)' }}
              >
                <div className="mx-auto w-full max-w-[980px] px-5 pb-8 pt-4">
                  <AnimatePresence mode="wait">
                    <motion.div
                      key={page}
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      exit={{ opacity: 0 }}
                      transition={ease}
                    >
                      <Suspense
                        fallback={
                          <div className="panel p-4">
                            <div className="skeleton h-5 w-32" />
                            <div className="skeleton mt-3 h-3.5 w-2/3" />
                            <div className="skeleton mt-2 h-3.5 w-1/2" />
                          </div>
                        }
                      >
                        <Page />
                      </Suspense>
                    </motion.div>
                  </AnimatePresence>
                </div>
              </main>
            </div>
            <StatusBar />
          </div>
        </NavCtx.Provider>
      </AppProviders>
    </MotionConfig>
  );
}
