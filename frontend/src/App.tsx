import { lazy, Suspense, useEffect, useState, type ComponentType } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import {
  Boxes,
  Camera,
  CircleUserRound,
  Download,
  FileWarning,
  Gauge,
  Globe2,
  Home as HomeIcon,
  Layers,
  MonitorSmartphone,
  Moon,
  Package,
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
import { spring } from './components/ui';
import { AppProviders, useTasks } from './hooks';
import { NavCtx, type PageId } from './nav';
// 页面按文件懒加载，首屏只下主页代码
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

const NAV_GROUPS: { label: string; items: NavItem[] }[] = [
  {
    label: '启动',
    items: [
      { id: 'home', label: '主页', icon: HomeIcon },
      { id: 'launch-settings', label: '启动设置', icon: SlidersHorizontal },
    ],
  },
  {
    label: '内容',
    items: [
      { id: 'modpacks', label: '整合包', icon: Package },
      { id: 'mods', label: 'Mod', icon: Puzzle },
      { id: 'datapacks', label: '数据包', icon: Layers },
      { id: 'downloads', label: '下载版本', icon: Download },
    ],
  },
  {
    label: '实例',
    items: [
      { id: 'instances', label: '实例', icon: Boxes },
      { id: 'worlds', label: '世界', icon: Globe2 },
      { id: 'screenshots', label: '截图', icon: Camera },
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
    label: '设置',
    items: [
      { id: 'accounts', label: '账户', icon: CircleUserRound },
      { id: 'game-settings', label: '游戏设置', icon: Settings2 },
      { id: 'logs', label: '日志', icon: ScrollText },
      { id: 'performance', label: '性能', icon: Gauge },
      { id: 'crash', label: '崩溃分析', icon: FileWarning },
      { id: 'update', label: '检查更新', icon: RefreshCw },
    ],
  },
];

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

function ThemeControl({
  pref,
  setPref,
}: {
  pref: ThemePref;
  setPref: (p: ThemePref) => void;
}) {
  const options: { key: ThemePref; label: string; icon: ComponentType<{ size?: number | string }> }[] = [
    { key: 'system', label: '跟随系统', icon: MonitorSmartphone },
    { key: 'light', label: '浅色', icon: Sun },
    { key: 'dark', label: '深色', icon: Moon },
  ];
  return (
    <div
      className="glass-soft flex rounded-full p-1"
      role="radiogroup"
      aria-label="外观主题"
    >
      {options.map(({ key, label, icon: Icon }) => (
        <button
          key={key}
          role="radio"
          aria-checked={pref === key}
          title={label}
          className="relative flex flex-1 items-center justify-center gap-1 whitespace-nowrap rounded-full px-1.5 py-1.5 text-[11.5px] font-medium"
          style={pref === key ? undefined : { color: 'var(--text-2)' }}
          onClick={() => setPref(key)}
        >
          {pref === key && (
            <motion.span
              layoutId="theme-pill"
              transition={spring}
              className="absolute inset-0 rounded-full"
              style={{
                background: 'var(--active-pill)',
                boxShadow: '0 1px 4px rgba(0,0,0,0.14)',
              }}
            />
          )}
          <span className="relative flex items-center gap-1">
            <Icon size={13} />
            <span className="hidden xl:inline">{label}</span>
          </span>
        </button>
      ))}
    </div>
  );
}

function Sidebar({
  page,
  go,
  pref,
  setPref,
}: {
  page: PageId;
  go: (p: PageId) => void;
  pref: ThemePref;
  setPref: (p: ThemePref) => void;
}) {
  const { connected, tasks } = useTasks();
  const running = tasks.filter((t) => t.status === 'running').length;
  return (
    <aside className="glass-strong flex h-full w-[224px] flex-none flex-col rounded-[28px] p-3 max-md:w-[72px] max-md:p-2">
      <div className="flex items-center gap-2.5 px-2 pb-3 pt-1.5">
        <div
          className="flex h-9 w-9 flex-none items-center justify-center rounded-xl text-[16px] font-bold text-white"
          style={{
            background: 'var(--accent)',
            boxShadow:
              '0 4px 12px rgba(0,122,255,0.35), inset 0 1px 0 rgba(255,255,255,0.4)',
          }}
          aria-hidden="true"
        >
          A
        </div>
        <div className="min-w-0 max-md:hidden">
          <p className="truncate text-[15px] font-bold leading-tight">Aetheris</p>
          <p className="flex items-center gap-1 text-[11.5px]" style={{ color: 'var(--text-2)' }}>
            <span
              className="inline-block h-1.5 w-1.5 rounded-full"
              style={{
                background: connected ? 'var(--success)' : 'var(--text-3)',
              }}
            />
            {connected
              ? running > 0
                ? `${running} 个任务进行中`
                : '本地服务已连接'
              : '等待本地服务'}
          </p>
        </div>
      </div>

      <nav className="scroll-area min-h-0 flex-1 overflow-y-auto pr-0.5" aria-label="主导航">
        {NAV_GROUPS.map((group) => (
          <div key={group.label} className="mb-0.5">
            <p
              className="px-2.5 pb-0.5 pt-2 text-[11px] font-semibold uppercase tracking-widest max-md:hidden"
              style={{ color: 'var(--text-3)' }}
            >
              {group.label}
            </p>
            <ul className="flex flex-col gap-0.5">
              {group.items.map(({ id, label, icon: Icon }) => {
                const active = page === id;
                return (
                  <li key={id}>
                    <button
                      onClick={() => go(id)}
                      aria-current={active ? 'page' : undefined}
                      title={label}
                      className="relative flex w-full items-center gap-2.5 rounded-xl px-2.5 py-[5px] text-left text-[13.5px] transition-colors max-md:justify-center max-md:px-0"
                      style={{
                        color: active ? 'var(--accent)' : 'var(--text)',
                        fontWeight: active ? 600 : 450,
                      }}
                    >
                      {active && (
                        <motion.span
                          layoutId="nav-pill"
                          transition={spring}
                          className="absolute inset-0 rounded-xl"
                          style={{
                            background: 'var(--active-pill)',
                            boxShadow:
                              '0 1px 5px rgba(0,0,0,0.1), inset 0 1px 0 var(--glass-highlight)',
                          }}
                        />
                      )}
                      <span className="relative flex items-center gap-2.5">
                        <Icon size={17} />
                        <span className="max-md:hidden">{label}</span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      <div className="pt-3 max-md:hidden">
        <ThemeControl pref={pref} setPref={setPref} />
      </div>
      <div className="flex justify-center pt-2 md:hidden">
        <button
          className="btn btn-sm !rounded-full !px-2.5"
          aria-label="切换主题"
          onClick={() =>
            setPref(pref === 'dark' ? 'light' : pref === 'light' ? 'system' : 'dark')
          }
        >
          {pref === 'dark' ? <Moon size={14} /> : pref === 'light' ? <Sun size={14} /> : <MonitorSmartphone size={14} />}
        </button>
      </div>
    </aside>
  );
}

export default function App() {
  const [page, setPage] = useState<PageId>('home');
  const { pref, setPref } = useTheme();
  const Page = PAGES[page];

  return (
    <AppProviders>
      <NavCtx.Provider value={setPage}>
        <Background />
        <div className="flex h-full gap-3 p-3 sm:gap-4 sm:p-4">
          <Sidebar page={page} go={setPage} pref={pref} setPref={setPref} />
          <main className="scroll-area min-w-0 flex-1 overflow-y-auto rounded-[28px] px-1 py-1 sm:px-2">
            <div className="mx-auto w-full max-w-[1060px] pb-8 pt-2">
              <AnimatePresence mode="wait">
                <motion.div
                  key={page}
                  initial={{ opacity: 0, y: 10, scale: 0.995 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: -6, scale: 0.998 }}
                  transition={spring}
                >
                  <Suspense
                    fallback={
                      <div className="glass rounded-3xl p-8">
                        <div className="skeleton h-6 w-40" />
                        <div className="skeleton mt-4 h-4 w-2/3" />
                        <div className="skeleton mt-2 h-4 w-1/2" />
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
      </NavCtx.Provider>
    </AppProviders>
  );
}
