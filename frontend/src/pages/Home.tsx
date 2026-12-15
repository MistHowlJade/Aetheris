import { useEffect, useMemo, useState } from 'react';
import { motion } from 'framer-motion';
import {
  Boxes,
  ChevronRight,
  CircleUserRound,
  Download,
  Loader2,
  Play,
} from 'lucide-react';
import { api, asList, asRow, b, errMsg, s, type Row } from '../api';
import { useApi, useTasks, useToast } from '../hooks';
import { useNav } from '../nav';
import {
  Badge,
  Card,
  CardTitle,
  EmptyState,
  ErrorState,
  RowItem,
  SkeletonRows,
  TaskList,
  spring,
} from '../components/ui';

interface HomeData {
  config: Row;
  installed: Row[];
  instances: Row[];
  activeInstance: string;
  currentAccount: Row | null;
}

async function loadHome(): Promise<HomeData> {
  // api.py: GET /api/config -> {config}; /api/versions/installed -> {versions};
  // /api/instances -> {instances, active: 名称}; /api/accounts -> {accounts, active: id}
  const [config, installed, instances, accounts] = await Promise.all([
    api.get('/api/config').catch(() => ({})),
    api.get('/api/versions/installed'),
    api.get('/api/instances').catch(() => ({})),
    api.get('/api/accounts').catch(() => ({})),
  ]);
  const accountList = asList(accounts, 'accounts');
  const activeId = s(asRow(accounts), 'active');
  const current =
    accountList.find((a) => a.active === true || s(a, 'id') === activeId) ??
    accountList[0] ??
    null;
  return {
    config: asRow(asRow(config).config),
    installed: asList(installed, 'versions'),
    instances: asList(instances, 'instances'),
    activeInstance: s(asRow(instances), 'active'),
    currentAccount: current,
  };
}

export default function Home() {
  const nav = useNav();
  const toast = useToast();
  const { tasks } = useTasks();
  const { data, loading, error, reload } = useApi(loadHome);
  const [selected, setSelected] = useState('');
  const [launching, setLaunching] = useState(false);

  // 只有 installed=true（jar+json 齐全）的版本可启动
  const launchableIds = useMemo(
    () =>
      (data?.installed ?? [])
        .filter((v) => b(v, 'installed'))
        .map((v) => s(v, 'id'))
        .filter(Boolean),
    [data],
  );

  useEffect(() => {
    if (!data) return;
    const fromConfig = s(data.config, 'selected_version');
    setSelected(
      launchableIds.includes(fromConfig) ? fromConfig : (launchableIds[0] ?? ''),
    );
  }, [data, launchableIds]);

  const accountName = data?.currentAccount ? s(data.currentAccount, 'name') : '';
  const accountKind = data?.currentAccount ? s(data.currentAccount, 'kind') : '';
  const accountKindLabel =
    accountKind === 'microsoft'
      ? 'Microsoft 正版'
      : accountKind === 'authlib'
        ? '外置登录'
        : accountKind;
  const running = tasks.some((t) => t.status === 'running');

  async function launch() {
    if (!selected) return;
    setLaunching(true);
    try {
      // POST /api/launch {version}; 未登录/无 Java 等由后端中文报错
      await api.post('/api/launch', { version: selected });
      toast(`正在启动 Minecraft ${selected}`, 'success');
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setLaunching(false);
    }
  }

  if (loading && !data) {
    return (
      <div className="flex flex-col gap-4">
        <div className="glass rounded-3xl p-8">
          <div className="skeleton h-4 w-24" />
          <div className="skeleton mt-4 h-12 w-64" />
          <div className="skeleton mt-6 h-12 w-48 rounded-2xl" />
        </div>
        <SkeletonRows rows={3} />
      </div>
    );
  }

  if (error && !data) {
    return <ErrorState message={error} onRetry={reload} />;
  }

  return (
    <div className="flex flex-col gap-4">
      {/* 启动区（无公告后端，不显示假公告） */}
      <Card strong className="!p-7">
        <div className="flex flex-wrap items-end justify-between gap-5">
          <div className="min-w-0">
            <p
              className="text-[12.5px] font-medium uppercase tracking-widest"
              style={{ color: 'var(--text-2)' }}
            >
              Minecraft Java 版
            </p>
            <h1 className="tnum mt-1 truncate text-[44px] font-bold leading-none tracking-tight">
              {selected || '未安装版本'}
            </h1>
            <div className="mt-4 flex flex-wrap items-center gap-2">
              <select
                className="select !h-10 min-w-44 text-[14px]"
                value={selected}
                onChange={(e) => setSelected(e.target.value)}
                aria-label="选择游戏版本"
                disabled={launchableIds.length === 0}
              >
                {launchableIds.length === 0 && <option value="">暂无已装版本</option>}
                {launchableIds.map((id) => (
                  <option key={id} value={id}>
                    {id}
                  </option>
                ))}
              </select>
              <button className="btn" onClick={() => nav('downloads')}>
                <Download size={15} /> 下载版本
              </button>
              <button className="btn" onClick={() => nav('launch-settings')}>
                启动设置
              </button>
            </div>
          </div>

          <div className="flex flex-col items-stretch gap-2">
            <motion.button
              whileTap={{ scale: 0.96 }}
              transition={spring}
              className="btn btn-primary !h-14 !rounded-2xl !px-10 !text-[17px] !font-semibold"
              disabled={!selected || launching}
              onClick={launch}
            >
              {launching ? (
                <Loader2 size={20} className="spin" />
              ) : (
                <Play size={20} fill="currentColor" />
              )}
              {launching ? '正在启动…' : '启动游戏'}
            </motion.button>
            <button
              className="btn !h-9 justify-between"
              onClick={() => nav('accounts')}
            >
              <span className="flex items-center gap-1.5">
                <CircleUserRound size={15} />
                {accountName
                  ? `${accountName}${accountKindLabel ? ` · ${accountKindLabel}` : ''}`
                  : '未登录'}
              </span>
              <ChevronRight size={14} style={{ color: 'var(--text-3)' }} />
            </button>
          </div>
        </div>

        {(running || tasks.length > 0) && (
          <div className="mt-5">
            <TaskList />
          </div>
        )}
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardTitle
            action={
              <button className="btn btn-sm" onClick={() => nav('downloads')}>
                全部版本
              </button>
            }
          >
            已装版本
          </CardTitle>
          {(data?.installed.length ?? 0) === 0 ? (
            <EmptyState
              title="还没有安装任何版本"
              desc="先下载一个 Minecraft 版本，再回到这里启动。"
              action={
                <button
                  className="btn btn-primary"
                  onClick={() => nav('downloads')}
                >
                  <Download size={15} /> 去下载版本
                </button>
              }
            />
          ) : (
            <div className="flex flex-col gap-2">
              {(data?.installed ?? []).slice(0, 6).map((v) => {
                const id = s(v, 'id');
                const complete = b(v, 'installed');
                return (
                  <RowItem
                    key={id}
                    title={<span className="tnum">{id}</span>}
                    sub={
                      [
                        s(v, 'type') === 'snapshot'
                          ? '快照版'
                          : s(v, 'type') === 'release'
                            ? '正式版'
                            : s(v, 'type'),
                        s(v, 'inherits_from')
                          ? `基于 ${s(v, 'inherits_from')}`
                          : '',
                        s(v, 'release_time')
                          ? `发布于 ${s(v, 'release_time').slice(0, 10)}`
                          : '',
                      ]
                        .filter(Boolean)
                        .join(' · ') || undefined
                    }
                    right={
                      !complete ? (
                        <Badge tone="warning">未完整安装</Badge>
                      ) : id === selected ? (
                        <Badge tone="accent">当前</Badge>
                      ) : (
                        <button
                          className="btn btn-sm"
                          onClick={() => setSelected(id)}
                        >
                          选用
                        </button>
                      )
                    }
                  />
                );
              })}
            </div>
          )}
        </Card>

        <Card>
          <CardTitle
            action={
              <button className="btn btn-sm" onClick={() => nav('instances')}>
                管理实例
              </button>
            }
          >
            实例
          </CardTitle>
          {(data?.instances.length ?? 0) === 0 ? (
            <EmptyState
              title="暂无实例"
              desc="实例可以把不同版本的 Mod、存档和设置分开管理。"
              action={
                <button className="btn" onClick={() => nav('instances')}>
                  <Boxes size={15} /> 新建实例
                </button>
              }
            />
          ) : (
            <div className="flex flex-col gap-2">
              {(data?.instances ?? []).slice(0, 6).map((inst, i) => (
                <RowItem
                  key={s(inst, 'name') || i}
                  icon={<Boxes size={16} />}
                  title={s(inst, 'name') || '未命名实例'}
                  sub={
                    [s(inst, 'game_version'), s(inst, 'loader') === 'vanilla' ? '原版' : s(inst, 'loader')]
                      .filter(Boolean)
                      .join(' · ') || undefined
                  }
                  right={
                    s(inst, 'name') === data?.activeInstance ? (
                      <Badge tone="accent">当前</Badge>
                    ) : undefined
                  }
                />
              ))}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
