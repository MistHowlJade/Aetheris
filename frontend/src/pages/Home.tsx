import { useEffect, useMemo, useState } from 'react';
import {
  Boxes,
  ChevronRight,
  CircleUserRound,
  Download,
  History,
  Loader2,
  Play,
} from 'lucide-react';
import { api, asList, asRow, b, errMsg, fmtTime, n, s, type Row } from '../api';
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
} from '../components/ui';

interface HomeData {
  config: Row;
  installed: Row[];
  instances: Row[];
  activeInstance: string;
  currentAccount: Row | null;
  recent: Row[];
}

async function loadHome(): Promise<HomeData> {
  const [config, installed, instances, accounts, history] = await Promise.all([
    api.get('/api/config').catch(() => ({})),
    api.get('/api/versions/installed'),
    api.get('/api/instances').catch(() => ({})),
    api.get('/api/accounts').catch(() => ({})),
    api.get('/api/history/recent?limit=5').catch(() => ({})),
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
    recent: asList(history, 'records'),
  };
}

function durationLabel(seconds: number | null): string {
  if (seconds == null) return '';
  if (seconds < 60) return `游玩 ${Math.round(seconds)} 秒`;
  if (seconds < 3600) return `游玩 ${Math.round(seconds / 60)} 分钟`;
  return `游玩 ${(seconds / 3600).toFixed(1)} 小时`;
}

export default function Home() {
  const nav = useNav();
  const toast = useToast();
  const { tasks } = useTasks();
  const { data, loading, error, reload } = useApi(loadHome);
  const [selected, setSelected] = useState('');
  const [launching, setLaunching] = useState(false);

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
  const selectedRow = (data?.installed ?? []).find((v) => s(v, 'id') === selected);
  const gameRunning = tasks.some(
    (t) => t.status === 'running' && t.label.startsWith('启动'),
  );

  async function launch() {
    if (!selected) return;
    setLaunching(true);
    try {
      await api.post('/api/launch', { version: selected });
      toast(`正在启动 Minecraft ${selected}，进度见底部状态栏`, 'success');
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setLaunching(false);
    }
  }

  if (loading && !data) {
    return (
      <div className="flex flex-col gap-4">
        <div className="panel p-5">
          <div className="skeleton h-3.5 w-28" />
          <div className="skeleton mt-3 h-10 w-56" />
          <div className="skeleton mt-4 h-10 w-40" />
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
      {/* 启动区：当前版本大字 + 启动按钮，数据全部来自本地 API */}
      <Card className="!p-5">
        <div className="flex flex-wrap items-end justify-between gap-5">
          <div className="min-w-0">
            <p
              className="text-[11.5px] font-semibold uppercase tracking-wider"
              style={{ color: 'var(--text-3)' }}
            >
              Minecraft Java 版 · 当前版本
            </p>
            <h1 className="tnum mt-1 truncate text-[36px] font-semibold leading-none">
              {selected || '未安装版本'}
            </h1>
            <p className="mt-2 text-[12.5px]" style={{ color: 'var(--text-2)' }}>
              {selected
                ? [
                    s(selectedRow, 'type') === 'snapshot'
                      ? '快照版'
                      : s(selectedRow, 'type') === 'release'
                        ? '正式版'
                        : s(selectedRow, 'type'),
                    s(selectedRow, 'inherits_from')
                      ? `基于 ${s(selectedRow, 'inherits_from')}`
                      : '',
                    s(selectedRow, 'last_played')
                      ? `上次游玩 ${fmtTime(s(selectedRow, 'last_played'))}`
                      : '尚未游玩过这个版本',
                  ]
                    .filter(Boolean)
                    .join(' · ')
                : '先下载一个版本，安装完成后回到这里启动。'}
            </p>
            <div className="mt-4 flex flex-wrap items-center gap-2">
              <select
                className="select min-w-44"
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
                <Download size={14} /> 下载版本
              </button>
              <button className="btn" onClick={() => nav('launch-settings')}>
                启动设置
              </button>
            </div>
          </div>

          <div className="flex w-56 flex-col items-stretch gap-2 max-sm:w-full">
            <button
              className="btn btn-primary !h-11 !text-[15px]"
              disabled={!selected || launching || gameRunning}
              onClick={launch}
            >
              {launching ? (
                <Loader2 size={17} className="spin" />
              ) : (
                <Play size={17} fill="currentColor" />
              )}
              {gameRunning ? '游戏运行中' : launching ? '正在启动…' : '启动游戏'}
            </button>
            <button className="btn justify-between" onClick={() => nav('accounts')}>
              <span className="flex min-w-0 items-center gap-1.5">
                <CircleUserRound size={15} />
                <span className="truncate">
                  {accountName
                    ? `${accountName}${accountKindLabel ? ` · ${accountKindLabel}` : ''}`
                    : '未登录，点击添加账户'}
                </span>
              </span>
              <ChevronRight size={14} style={{ color: 'var(--text-3)' }} />
            </button>
          </div>
        </div>
      </Card>

      {/* 已装版本（行列表） */}
      <section>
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
              desc="下载一个 Minecraft 版本后，它会出现在这里，可以直接选用启动。"
              action={
                <button className="btn btn-primary" onClick={() => nav('downloads')}>
                  <Download size={14} /> 去下载版本
                </button>
              }
            />
        ) : (
          <div className="panel list-rows">
            {(data?.installed ?? []).slice(0, 8).map((v) => {
              const id = s(v, 'id');
              const complete = b(v, 'installed');
              return (
                <RowItem
                  key={id}
                  selected={id === selected}
                  title={<span className="tnum">{id}</span>}
                  sub={
                    [
                      s(v, 'type') === 'snapshot'
                        ? '快照版'
                        : s(v, 'type') === 'release'
                          ? '正式版'
                          : s(v, 'type'),
                      s(v, 'inherits_from') ? `基于 ${s(v, 'inherits_from')}` : '',
                      s(v, 'last_played')
                        ? `上次游玩 ${fmtTime(s(v, 'last_played'))}`
                        : s(v, 'release_time')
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
                      <button className="btn btn-sm" onClick={() => setSelected(id)}>
                        选用
                      </button>
                    )
                  }
                />
              );
            })}
          </div>
        )}
      </section>

      <div className="grid gap-4 lg:grid-cols-2">
        {/* 实例（行列表） */}
        <section>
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
                    <Boxes size={14} /> 新建实例
                  </button>
                }
              />
          ) : (
            <div className="panel list-rows">
              {(data?.instances ?? []).slice(0, 6).map((inst, i) => (
                <RowItem
                  key={s(inst, 'name') || i}
                  icon={<Boxes size={15} />}
                  title={s(inst, 'name') || '未命名实例'}
                  sub={
                    [
                      s(inst, 'game_version'),
                      s(inst, 'loader') === 'vanilla' ? '原版' : s(inst, 'loader'),
                      s(inst, 'last_played')
                        ? `上次 ${fmtTime(s(inst, 'last_played'))}`
                        : '',
                    ]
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
        </section>

        {/* 最近游玩（启动历史，真实记录） */}
        <section>
          <CardTitle>最近游玩</CardTitle>
          {(data?.recent.length ?? 0) === 0 ? (
            <EmptyState
                title="还没有游玩记录"
                desc="从这里启动一次游戏后，记录会出现在这里。"
              />
          ) : (
            <div className="panel list-rows">
              {(data?.recent ?? []).map((r, i) => (
                <RowItem
                  key={i}
                  icon={<History size={15} />}
                  title={
                    <span className="tnum">
                      {s(r, 'instance') || s(r, 'version') || '未知版本'}
                      {s(r, 'instance') && s(r, 'version')
                        ? ` · ${s(r, 'version')}`
                        : ''}
                    </span>
                  }
                  sub={
                    [
                      s(r, 'started_at') ? fmtTime(s(r, 'started_at')) : '',
                      durationLabel(n(r, 'duration_seconds')),
                      n(r, 'exit_code') != null && n(r, 'exit_code') !== 0
                        ? `退出码 ${n(r, 'exit_code')}`
                        : '',
                    ]
                      .filter(Boolean)
                      .join(' · ') || undefined
                  }
                />
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
