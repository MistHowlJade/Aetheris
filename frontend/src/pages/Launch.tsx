import { useEffect, useMemo, useState } from 'react';
import { Check, Download, Loader2, RefreshCw, Search, Wrench, X } from 'lucide-react';
import { api, asList, asRow, b, errMsg, n, s, type Row } from '../api';
import { useApi, useToast } from '../hooks';
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  Field,
  PageHeader,
  RowItem,
  SkeletonRows,
  Switch,
  TaskList,
} from '../components/ui';

// ————————————————— 启动设置 —————————————————
// config 真实字段（mc_launcher/config.py LauncherConfig）：
// game_dir / memory_mb / jvm_args / java_path / client_id / selected_version /
// loader / loader_version / show_snapshots / download_source(official|bmclapi) /
// download_threads / window_width / window_height / jvm_preset …
// GET /api/config -> {config}; PUT /api/config {字段} -> {config}
// GET /api/java -> {found, java:{path,version,major}|null, configured,
//                   candidates:[路径], supported:[8,17,21], downloaded:{major:路径|null}}

export function LaunchSettings() {
  const toast = useToast();
  const configQ = useApi(() => api.get('/api/config'));
  const javaQ = useApi(() => api.get('/api/java').catch(() => ({})));
  const [form, setForm] = useState<Row>({});
  const [saving, setSaving] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [downloadingJava, setDownloadingJava] = useState<number | null>(null);

  useEffect(() => {
    if (configQ.data) {
      setForm(asRow(asRow(configQ.data).config));
      setDirty(false);
    }
  }, [configQ.data]);

  const javaRow = asRow(javaQ.data);
  const detectedJava = asRow(javaRow.java);
  const candidates = Array.isArray(javaRow.candidates)
    ? (javaRow.candidates as unknown[]).map(String).filter(Boolean)
    : [];
  const supported = Array.isArray(javaRow.supported)
    ? (javaRow.supported as unknown[]).map(Number).filter(Boolean)
    : [];
  const downloaded = asRow(javaRow.downloaded);

  const set = (key: string, value: unknown) => {
    setForm((f) => ({ ...f, [key]: value }));
    setDirty(true);
  };

  const memoryMb = n(form, 'memory_mb') ?? 2048;

  async function save() {
    setSaving(true);
    try {
      await api.put('/api/config', {
        memory_mb: memoryMb,
        java_path: s(form, 'java_path'),
        client_id: s(form, 'client_id'),
        jvm_args: s(form, 'jvm_args'),
        game_dir: s(form, 'game_dir'),
        download_source: s(form, 'download_source') || 'official',
        download_threads: n(form, 'download_threads') ?? 8,
        window_width: n(form, 'window_width') ?? 854,
        window_height: n(form, 'window_height') ?? 480,
        show_snapshots: b(form, 'show_snapshots'),
      });
      toast('启动设置已保存', 'success');
      setDirty(false);
      configQ.reload();
      javaQ.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setSaving(false);
    }
  }

  async function downloadJava(major: number) {
    setDownloadingJava(major);
    try {
      // POST /api/java/download {major} -> 202 {task_id}，进度走 SSE
      await api.post('/api/java/download', { major });
      toast(`开始下载 Java ${major}，进度见底部状态栏`, 'success');
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setDownloadingJava(null);
    }
  }

  return (
    <div>
      <PageHeader
        title="启动设置"
        desc="内存、Java 与窗口等启动参数，保存后下次启动生效。"
        actions={
          <button
            className="btn btn-primary"
            disabled={!dirty || saving}
            onClick={save}
          >
            {saving ? <Loader2 size={15} className="spin" /> : <Check size={15} />}
            保存
          </button>
        }
      />
      {configQ.loading && !configQ.data ? (
        <SkeletonRows rows={5} />
      ) : configQ.error && !configQ.data ? (
        <ErrorState message={configQ.error} onRetry={configQ.reload} />
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card>
            <div className="flex flex-col gap-5">
              <Field
                label={`分配内存：${memoryMb} MB`}
                hint="给游戏分配的内存。装 Mod 多时可适当调高，不要超过物理内存的一半。性能页有按机器内存的推荐值。"
              >
                <input
                  type="range"
                  min={512}
                  max={16384}
                  step={256}
                  value={memoryMb}
                  onChange={(e) => set('memory_mb', Number(e.target.value))}
                />
              </Field>
              <Field
                label="Java 路径"
                hint={
                  detectedJava.path
                    ? `当前检测到 Java ${s(detectedJava, 'version')}（${s(detectedJava, 'path')}）。留空则自动检测。`
                    : '未检测到 Java。留空自动检测，或在下方自动下载。'
                }
              >
                <input
                  className="input"
                  placeholder="自动检测"
                  value={s(form, 'java_path')}
                  onChange={(e) => set('java_path', e.target.value)}
                />
              </Field>
              {candidates.length > 0 && (
                <div className="panel list-rows">
                  {candidates.map((path) => (
                    <RowItem
                      key={path}
                      title={path}
                      right={
                        s(form, 'java_path') === path ? (
                          <Badge tone="accent">使用中</Badge>
                        ) : (
                          <button
                            className="btn btn-sm"
                            onClick={() => set('java_path', path)}
                          >
                            选用
                          </button>
                        )
                      }
                    />
                  ))}
                </div>
              )}
              {supported.length > 0 && (
                <Field label="自动下载 Java" hint="下载 Temurin JRE 到游戏目录 runtimes/ 并设为默认 Java。">
                  <div className="flex flex-wrap gap-2">
                    {supported.map((major) => (
                      <button
                        key={major}
                        className="btn btn-sm"
                        disabled={downloadingJava === major}
                        onClick={() => downloadJava(major)}
                      >
                        {downloadingJava === major ? (
                          <Loader2 size={13} className="spin" />
                        ) : (
                          <Download size={13} />
                        )}
                        Java {major}
                        {downloaded[String(major)] ? '（已下载）' : ''}
                      </button>
                    ))}
                  </div>
                </Field>
              )}
              <Field
                label="Azure Client ID"
                hint="Microsoft 正版登录需要你自己注册的 Azure 应用 Client ID（非机密）。未填写时无法开始正版登录。"
              >
                <input
                  className="input"
                  placeholder="未配置"
                  value={s(form, 'client_id')}
                  onChange={(e) => set('client_id', e.target.value)}
                />
              </Field>
            </div>
          </Card>

          <Card>
            <div className="flex flex-col gap-5">
              <div className="grid grid-cols-2 gap-3">
                <Field label="窗口宽度">
                  <input
                    className="input tnum"
                    type="number"
                    min={320}
                    value={n(form, 'window_width') ?? 854}
                    onChange={(e) =>
                      set('window_width', Number(e.target.value))
                    }
                  />
                </Field>
                <Field label="窗口高度">
                  <input
                    className="input tnum"
                    type="number"
                    min={240}
                    value={n(form, 'window_height') ?? 480}
                    onChange={(e) =>
                      set('window_height', Number(e.target.value))
                    }
                  />
                </Field>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-[13.5px] font-medium">版本列表显示快照版</span>
                <Switch
                  label="版本列表显示快照版"
                  on={b(form, 'show_snapshots')}
                  onChange={(v) => set('show_snapshots', v)}
                />
              </div>
              <Field
                label="JVM 参数"
                hint="高级选项。不了解时留空，错误参数会导致游戏无法启动。"
              >
                <textarea
                  className="input font-mono !text-[12.5px]"
                  rows={3}
                  placeholder="-XX:+UseG1GC"
                  value={s(form, 'jvm_args')}
                  onChange={(e) => set('jvm_args', e.target.value)}
                />
              </Field>
              <Field label="游戏目录" hint="存档、Mod 与截图所在目录。">
                <input
                  className="input"
                  placeholder=".minecraft"
                  value={s(form, 'game_dir')}
                  onChange={(e) => set('game_dir', e.target.value)}
                />
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label="下载源">
                  <select
                    className="select"
                    value={s(form, 'download_source') || 'official'}
                    onChange={(e) => set('download_source', e.target.value)}
                  >
                    <option value="official">官方源</option>
                    <option value="bmclapi">BMCLAPI 镜像</option>
                  </select>
                </Field>
                <Field label="下载线程数">
                  <input
                    className="input tnum"
                    type="number"
                    min={1}
                    max={64}
                    value={n(form, 'download_threads') ?? 8}
                    onChange={(e) =>
                      set('download_threads', Number(e.target.value))
                    }
                  />
                </Field>
              </div>
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}

// ————————————————— 下载版本 —————————————————
// GET /api/versions?snapshots=1 -> {latest_release, latest_snapshot,
//   versions:[{id,type,release_time,installed}]}
// POST /api/versions/install {version, loader, loader_version} -> 202 {task_id}
// POST /api/versions/repair {version} -> 202 {task_id}

type Filter = 'release' | 'snapshot' | 'all';

const LOADERS = [
  ['vanilla', '原版'],
  ['fabric', 'Fabric'],
  ['quilt', 'Quilt'],
  ['forge', 'Forge'],
  ['neoforge', 'NeoForge'],
  ['optifine', 'OptiFine'],
  ['liteloader', 'LiteLoader'],
] as const;

const PAGE_SIZE = 25;

export function Downloads() {
  const toast = useToast();
  const [filter, setFilter] = useState<Filter>('release');
  const [query, setQuery] = useState('');
  const [loader, setLoader] = useState<string>('vanilla');
  const [loaderVersion, setLoaderVersion] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const [page, setPage] = useState(0);
  const [detailId, setDetailId] = useState<string | null>(null);

  const versionsQ = useApi(async () => {
    const [all, installed] = await Promise.all([
      api.get('/api/versions?snapshots=1'),
      api.get('/api/versions/installed').catch(() => ({})),
    ]);
    const row = asRow(all);
    return {
      versions: asList(all, 'versions'),
      latestRelease: s(row, 'latest_release'),
      latestSnapshot: s(row, 'latest_snapshot'),
      installedIds: new Set(
        asList(installed, 'versions')
          .filter((v) => b(v, 'installed'))
          .map((v) => s(v, 'id')),
      ),
    };
  });

  const list = useMemo(() => {
    const all = versionsQ.data?.versions ?? [];
    return all.filter((v) => {
      const type = s(v, 'type') || 'release';
      if (filter !== 'all' && type !== filter) return false;
      const id = s(v, 'id');
      return !query || id.toLowerCase().includes(query.toLowerCase());
    });
  }, [versionsQ.data, filter, query]);

  useEffect(() => {
    setPage(0);
  }, [filter, query]);

  const pageCount = Math.max(1, Math.ceil(list.length / PAGE_SIZE));
  const pageRows = list.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const detail = detailId
    ? (versionsQ.data?.versions ?? []).find((v) => s(v, 'id') === detailId)
    : undefined;

  async function install(version: string) {
    if (
      (loader === 'forge' || loader === 'neoforge') &&
      !loaderVersion.trim()
    ) {
      toast(`安装 ${loader} 需要填写加载器版本`, 'error');
      return;
    }
    setBusy('install' + version);
    try {
      await api.post('/api/versions/install', {
        version,
        loader,
        loader_version: loaderVersion.trim() || undefined,
      });
      toast(`开始下载 ${version}，进度见底部状态栏`, 'success');
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  async function repair(version: string) {
    setBusy('repair' + version);
    try {
      await api.post('/api/versions/repair', { version });
      toast(`开始修复 ${version}，进度见底部状态栏`, 'success');
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  const latestRelease = versionsQ.data?.latestRelease ?? '';
  const isInstalled = (v: Row) =>
    b(v, 'installed') || (versionsQ.data?.installedIds.has(s(v, 'id')) ?? false);

  const detailActions = (v: Row) => {
    const id = s(v, 'id');
    return isInstalled(v) ? (
      <>
        <Badge tone="success">
          <Check size={12} /> 已安装
        </Badge>
        <button
          className="btn btn-sm"
          disabled={busy === 'repair' + id}
          onClick={() => repair(id)}
        >
          {busy === 'repair' + id ? (
            <Loader2 size={13} className="spin" />
          ) : (
            <Wrench size={13} />
          )}
          修复
        </button>
      </>
    ) : (
      <button
        className="btn btn-sm"
        disabled={busy === 'install' + id}
        onClick={() => install(id)}
      >
        {busy === 'install' + id ? (
          <Loader2 size={13} className="spin" />
        ) : (
          <Download size={13} />
        )}
        安装
      </button>
    );
  };

  return (
    <div>
      <PageHeader
        title="下载版本"
        desc={
          latestRelease
            ? `最新正式版 ${latestRelease}。下载进度在底部状态栏，点击可展开任务面板。`
            : '选择要安装的 Minecraft 版本。'
        }
        actions={
          <button className="btn" onClick={versionsQ.reload}>
            <RefreshCw size={14} /> 刷新
          </button>
        }
      />

      {/* 工具栏 */}
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <div className="segmented" role="tablist" aria-label="版本类型">
          {(
            [
              ['release', '正式版'],
              ['snapshot', '快照版'],
              ['all', '全部'],
            ] as [Filter, string][]
          ).map(([key, label]) => (
            <button
              key={key}
              role="tab"
              aria-selected={filter === key}
              onClick={() => setFilter(key)}
            >
              {label}
            </button>
          ))}
        </div>
        <select
          className="select"
          value={loader}
          onChange={(e) => setLoader(e.target.value)}
          aria-label="加载器"
        >
          {LOADERS.map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
        {loader !== 'vanilla' && (
          <input
            className="input w-44"
            placeholder={
              loader === 'forge' || loader === 'neoforge'
                ? '加载器版本（必填）'
                : '加载器版本（留空取最新）'
            }
            value={loaderVersion}
            onChange={(e) => setLoaderVersion(e.target.value)}
            aria-label="加载器版本"
          />
        )}
        <div className="relative min-w-52 flex-1 sm:max-w-xs">
          <Search
            size={15}
            className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2"
            style={{ color: 'var(--text-3)' }}
          />
          <input
            className="input w-full !pl-8"
            placeholder="搜索版本号，如 1.21"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
      </div>

      <div className="mb-3">
        <TaskList />
      </div>

      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          {versionsQ.loading && !versionsQ.data ? (
            <SkeletonRows rows={8} />
          ) : versionsQ.error && !versionsQ.data ? (
            <ErrorState message={versionsQ.error} onRetry={versionsQ.reload} />
          ) : list.length === 0 ? (
            <div className="panel">
              <EmptyState
                title="没有符合条件的版本"
                desc="换个关键词或切换版本类型试试；若一直为空，可能是版本清单下载失败，点右上角刷新重试。"
              />
            </div>
          ) : (
            <>
              {/* 版本表：表头 + 行 */}
              <div className="panel overflow-hidden">
                <div
                  className="grid items-center gap-3 px-3.5 py-2 text-[11.5px] font-semibold"
                  style={{
                    gridTemplateColumns: '1fr 90px 110px 150px',
                    color: 'var(--text-3)',
                    background: 'var(--surface-2)',
                    borderBottom: '1px solid var(--border)',
                  }}
                >
                  <span>版本</span>
                  <span>类型</span>
                  <span>发布日期</span>
                  <span className="text-right">操作</span>
                </div>
                <div className="list-rows">
                  {pageRows.map((v) => {
                    const id = s(v, 'id');
                    const type = s(v, 'type') || 'release';
                    return (
                      <div
                        key={id}
                        className="grid cursor-pointer items-center gap-3 px-3.5 py-2"
                        style={{
                          gridTemplateColumns: '1fr 90px 110px 150px',
                          background:
                            detailId === id ? 'var(--accent-soft)' : undefined,
                        }}
                        onClick={() => setDetailId(id)}
                        onMouseEnter={(e) => {
                          if (detailId !== id)
                            e.currentTarget.style.background = 'var(--hover)';
                        }}
                        onMouseLeave={(e) => {
                          e.currentTarget.style.background =
                            detailId === id ? 'var(--accent-soft)' : '';
                        }}
                      >
                        <span className="flex min-w-0 items-center gap-2">
                          <span className="tnum truncate text-[13px] font-medium">
                            {id}
                          </span>
                          {id === latestRelease && (
                            <Badge tone="accent">最新正式版</Badge>
                          )}
                        </span>
                        <span style={{ color: 'var(--text-2)' }}>
                          {type === 'snapshot' ? '快照版' : '正式版'}
                        </span>
                        <span className="tnum" style={{ color: 'var(--text-2)' }}>
                          {s(v, 'release_time').slice(0, 10) || '—'}
                        </span>
                        <span
                          className="flex items-center justify-end gap-2"
                          onClick={(e) => e.stopPropagation()}
                        >
                          {detailActions(v)}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>
              {/* 分页 */}
              <div
                className="mt-2 flex items-center justify-between text-[12px]"
                style={{ color: 'var(--text-2)' }}
              >
                <span className="tnum">
                  共 {list.length} 个版本 · 第 {page + 1} / {pageCount} 页
                </span>
                <span className="flex gap-1.5">
                  <button
                    className="btn btn-sm"
                    disabled={page === 0}
                    onClick={() => setPage((p) => Math.max(0, p - 1))}
                  >
                    上一页
                  </button>
                  <button
                    className="btn btn-sm"
                    disabled={page >= pageCount - 1}
                    onClick={() =>
                      setPage((p) => Math.min(pageCount - 1, p + 1))
                    }
                  >
                    下一页
                  </button>
                </span>
              </div>
            </>
          )}
        </div>

        {/* 右侧详情抽屉 */}
        {detail && (
          <aside
            className="panel sticky top-0 w-[260px] flex-none p-4 max-lg:hidden"
            aria-label="版本详情"
          >
            <div className="flex items-start justify-between gap-2">
              <h2 className="tnum text-[18px] font-semibold leading-tight">
                {s(detail, 'id')}
              </h2>
              <button
                className="btn btn-sm !px-1.5"
                aria-label="关闭详情"
                onClick={() => setDetailId(null)}
              >
                <X size={13} />
              </button>
            </div>
            <dl className="mt-3 flex flex-col gap-2 text-[12.5px]">
              <div className="flex justify-between gap-2">
                <dt style={{ color: 'var(--text-2)' }}>类型</dt>
                <dd>{s(detail, 'type') === 'snapshot' ? '快照版' : '正式版'}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt style={{ color: 'var(--text-2)' }}>发布日期</dt>
                <dd className="tnum">
                  {s(detail, 'release_time').slice(0, 10) || '清单未提供'}
                </dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt style={{ color: 'var(--text-2)' }}>安装状态</dt>
                <dd>{isInstalled(detail) ? '已安装' : '未安装'}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt style={{ color: 'var(--text-2)' }}>加载器</dt>
                <dd>
                  {LOADERS.find(([k]) => k === loader)?.[1] ?? loader}
                  {loaderVersion.trim() ? ` ${loaderVersion.trim()}` : ''}
                </dd>
              </div>
            </dl>
            <div className="mt-4 flex flex-col gap-2">
              {isInstalled(detail) ? (
                <button
                  className="btn"
                  disabled={busy === 'repair' + s(detail, 'id')}
                  onClick={() => repair(s(detail, 'id'))}
                >
                  <Wrench size={14} /> 修复此版本
                </button>
              ) : (
                <button
                  className="btn btn-primary"
                  disabled={busy === 'install' + s(detail, 'id')}
                  onClick={() => install(s(detail, 'id'))}
                >
                  <Download size={14} /> 安装此版本
                </button>
              )}
              <p className="text-[11.5px]" style={{ color: 'var(--text-2)' }}>
                {isInstalled(detail)
                  ? '修复会校验并补齐缺失的游戏文件，不影响存档。'
                  : '安装会下载游戏本体与资源文件，进度见底部状态栏，可随时取消。'}
              </p>
            </div>
          </aside>
        )}
      </div>
    </div>
  );
}
