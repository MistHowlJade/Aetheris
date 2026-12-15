import { useState } from 'react';
import {
  Boxes,
  Download,
  ExternalLink,
  FileArchive,
  Loader2,
  Puzzle,
  Search,
  Trash2,
} from 'lucide-react';
import { api, asList, asRow, b, errMsg, fmtBytes, n, s, type Row } from '../api';
import { useApi, useToast } from '../hooks';
import { useNav } from '../nav';
import {
  Badge,
  Card,
  CardTitle,
  EmptyState,
  ErrorState,
  Field,
  PageHeader,
  RowItem,
  SkeletonRows,
  Switch,
  TaskList,
} from '../components/ui';

// api.py 内容路由：
// GET    /api/content/{mods|resourcepacks|shaderpacks} -> {kind, items:[{name,kind,enabled,size}]}
// POST   /api/content/{kind}/toggle {name} / set-enabled {name, enabled}
// DELETE /api/content/{kind}/{name}
// 数据包 kind=datapacks，另带 world（query 或 body）
// GET    /api/modrinth/search?q=&project_type=mod|resourcepack|shader|modpack
//        -> {results:[{slug,title,description,downloads,project_id,latest_version,project_type}]}
// POST   /api/modrinth/download {project, kind} -> 202 {task_id}
// POST   /api/modpack/parse {path} -> {modpack:{...}}；/api/modpack/import {path} -> 202

function ModrinthResults({
  query,
  projectType,
  actionLabel,
  onAction,
}: {
  query: string;
  projectType: string;
  actionLabel: string;
  onAction: (row: Row) => Promise<void>;
}) {
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const q = useApi(
    () =>
      query
        ? api.get(
            `/api/modrinth/search?q=${encodeURIComponent(query)}&project_type=${encodeURIComponent(projectType)}`,
          )
        : Promise.resolve({}),
    [query, projectType],
  );
  const hits = asList(q.data, 'results');

  if (!query) return null;
  if (q.loading) return <SkeletonRows rows={3} />;
  if (q.error) return <ErrorState message={q.error} onRetry={q.reload} />;
  if (hits.length === 0)
    return <EmptyState title="Modrinth 上没有找到相关结果" desc="换个关键词试试。" />;

  return (
    <div className="flex flex-col gap-2">
      {hits.map((hit, i) => {
        const id = s(hit, 'slug', 'project_id');
        const downloads = n(hit, 'downloads');
        return (
          <RowItem
            key={id || i}
            icon={<Puzzle size={16} />}
            title={s(hit, 'title', 'slug')}
            sub={s(hit, 'description') || undefined}
            right={
              <>
                {downloads != null && (
                  <span
                    className="tnum hidden text-[12px] sm:inline"
                    style={{ color: 'var(--text-2)' }}
                  >
                    {downloads.toLocaleString()} 次下载
                  </span>
                )}
                <button
                  className="btn btn-sm"
                  disabled={busy === id}
                  onClick={async () => {
                    setBusy(id);
                    try {
                      await onAction(hit);
                    } catch (e) {
                      toast(errMsg(e), 'error');
                    } finally {
                      setBusy(null);
                    }
                  }}
                >
                  {busy === id ? (
                    <Loader2 size={13} className="spin" />
                  ) : projectType === 'modpack' ? (
                    <ExternalLink size={13} />
                  ) : (
                    <Download size={13} />
                  )}
                  {actionLabel}
                </button>
              </>
            }
          />
        );
      })}
    </div>
  );
}

function SearchBox({
  placeholder,
  onSubmit,
}: {
  placeholder: string;
  onSubmit: (q: string) => void;
}) {
  const [value, setValue] = useState('');
  return (
    <form
      className="flex gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(value.trim());
      }}
    >
      <div className="relative flex-1">
        <Search
          size={15}
          className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2"
          style={{ color: 'var(--text-3)' }}
        />
        <input
          className="input w-full !pl-9"
          placeholder={placeholder}
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
      </div>
      <button type="submit" className="btn btn-primary">
        搜索
      </button>
    </form>
  );
}

// ————————————————— 整合包 —————————————————
// 后端整合包能力是本地文件导入（.mrpack / CurseForge zip / .minecraft zip）；
// Modrinth 搜索只做发现，下载 .mrpack 后在本地导入（不留假的一键安装按钮）。

export function Modpacks() {
  const nav = useNav();
  const toast = useToast();
  const [query, setQuery] = useState('');
  const [path, setPath] = useState('');
  const [parsed, setParsed] = useState<Row | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const instancesQ = useApi(() => api.get('/api/instances').catch(() => ({})));
  const instances = asList(instancesQ.data, 'instances');
  const activeInstance = s(asRow(instancesQ.data), 'active');

  async function parse() {
    if (!path.trim()) {
      toast('先填写整合包文件路径', 'error');
      return;
    }
    setBusy('parse');
    try {
      const res = asRow(await api.post('/api/modpack/parse', { path: path.trim() }));
      setParsed(asRow(res.modpack));
    } catch (e) {
      setParsed(null);
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  async function importPack() {
    if (!path.trim()) return;
    setBusy('import');
    try {
      await api.post('/api/modpack/import', { path: path.trim() });
      toast('已开始导入整合包，进度见下方', 'success');
      instancesQ.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  return (
    <div>
      <PageHeader
        title="整合包"
        desc="导入本地整合包文件（.mrpack / CurseForge zip），安装后会成为一个独立实例。"
      />

      <Card className="mb-4">
        <CardTitle>导入本地整合包</CardTitle>
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-64 flex-1">
            <Field label="整合包文件路径" hint="本机上的 .mrpack / .zip 文件完整路径。">
              <input
                className="input w-full"
                placeholder="/path/to/pack.mrpack"
                value={path}
                onChange={(e) => {
                  setPath(e.target.value);
                  setParsed(null);
                }}
              />
            </Field>
          </div>
          <button className="btn" disabled={busy === 'parse'} onClick={parse}>
            {busy === 'parse' ? (
              <Loader2 size={15} className="spin" />
            ) : (
              <FileArchive size={15} />
            )}
            解析
          </button>
          <button
            className="btn btn-primary"
            disabled={busy === 'import' || !path.trim()}
            onClick={importPack}
          >
            {busy === 'import' ? (
              <Loader2 size={15} className="spin" />
            ) : (
              <Download size={15} />
            )}
            导入安装
          </button>
        </div>
        {parsed && (
          <div className="mt-4">
            <RowItem
              icon={<FileArchive size={16} />}
              title={s(parsed, 'name') || '整合包'}
              sub={
                [
                  s(parsed, 'format'),
                  s(parsed, 'minecraft_version')
                    ? `Minecraft ${s(parsed, 'minecraft_version')}`
                    : '',
                  s(parsed, 'loader') && s(parsed, 'loader') !== 'vanilla'
                    ? `${s(parsed, 'loader')} ${s(parsed, 'loader_version')}`.trim()
                    : '',
                  n(parsed, 'client_file_count') != null
                    ? `${n(parsed, 'client_file_count')} 个客户端文件`
                    : '',
                  s(parsed, 'summary'),
                ]
                  .filter(Boolean)
                  .join(' · ') || undefined
              }
            />
          </div>
        )}
        <div className="mt-4">
          <TaskList />
        </div>
      </Card>

      <Card className="mb-4">
        <CardTitle>在 Modrinth 发现整合包</CardTitle>
        <p className="mb-3 text-[13px] leading-relaxed" style={{ color: 'var(--text-2)' }}>
          搜索结果点「打开页面」到 Modrinth 下载 .mrpack 文件，再用上方本地导入安装。
        </p>
        <SearchBox placeholder="输入整合包名称，如 Fabulously Optimized" onSubmit={setQuery} />
        {query && (
          <div className="mt-4">
            <ModrinthResults
              query={query}
              projectType="modpack"
              actionLabel="打开页面"
              onAction={async (hit) => {
                const slug = s(hit, 'slug', 'project_id');
                window.open(`https://modrinth.com/modpack/${encodeURIComponent(slug)}`, '_blank');
              }}
            />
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
          已安装（实例）
        </CardTitle>
        {instancesQ.loading && !instancesQ.data ? (
          <SkeletonRows rows={3} />
        ) : instances.length === 0 ? (
          <EmptyState
            title="还没有整合包实例"
            desc="在上方导入整合包，或到实例页手动新建。"
            action={
              <button className="btn" onClick={() => nav('instances')}>
                <Boxes size={15} /> 新建实例
              </button>
            }
          />
        ) : (
          <div className="flex flex-col gap-2">
            {instances.map((inst, i) => (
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
                  s(inst, 'name') === activeInstance ? (
                    <Badge tone="accent">当前</Badge>
                  ) : undefined
                }
              />
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

// ————————————————— Mod / 资源包 / 光影 —————————————————

const CONTENT_KINDS = [
  ['mods', 'Mod', 'mod'],
  ['resourcepacks', '资源包', 'resourcepack'],
  ['shaderpacks', '光影包', 'shader'],
] as const;

export function Mods() {
  const toast = useToast();
  const [kind, setKind] = useState<string>('mods');
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const q = useApi(() => api.get(`/api/content/${kind}`), [kind]);
  const items = asList(q.data, 'items');
  const kindLabel = CONTENT_KINDS.find(([k]) => k === kind)?.[1] ?? kind;
  const projectType = CONTENT_KINDS.find(([k]) => k === kind)?.[2] ?? 'mod';

  async function toggle(row: Row, enabled: boolean) {
    const name = s(row, 'name');
    setBusy(name);
    try {
      await api.post(`/api/content/${kind}/set-enabled`, { name, enabled });
      q.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  async function remove(row: Row) {
    const name = s(row, 'name');
    if (!window.confirm(`确定删除「${name}」？此操作不可恢复。`)) return;
    setBusy(name);
    try {
      await api.delete(`/api/content/${kind}/${encodeURIComponent(name)}`);
      toast('已删除', 'success');
      q.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  return (
    <div>
      <PageHeader
        title="Mod 与资源"
        desc="管理游戏目录的 Mod、资源包与光影包，开关即时生效。"
      />
      <div className="glass-soft mb-4 inline-flex rounded-full p-1" role="tablist">
        {CONTENT_KINDS.map(([key, label]) => (
          <button
            key={key}
            role="tab"
            aria-selected={kind === key}
            className="rounded-full px-4 py-1.5 text-[13px] font-medium transition-colors"
            style={
              kind === key
                ? {
                    background: 'var(--active-pill)',
                    boxShadow: '0 1px 4px rgba(0,0,0,0.12)',
                  }
                : { color: 'var(--text-2)' }
            }
            onClick={() => setKind(key)}
          >
            {label}
          </button>
        ))}
      </div>

      {q.loading && !q.data ? (
        <SkeletonRows rows={5} />
      ) : q.error && !q.data ? (
        <ErrorState message={q.error} onRetry={q.reload} />
      ) : items.length === 0 ? (
        <EmptyState
          title={`暂无${kindLabel}`}
          desc={`在下方从 Modrinth 搜索添加，或把文件放入游戏目录的 ${kind} 文件夹。`}
        />
      ) : (
        <div className="flex flex-col gap-2">
          {items.map((row, i) => {
            const name = s(row, 'name');
            const enabled = b(row, 'enabled');
            const size = n(row, 'size');
            return (
              <RowItem
                key={name || i}
                icon={<Puzzle size={16} />}
                title={name}
                sub={
                  [size != null ? fmtBytes(size) : '', enabled ? '' : '已禁用']
                    .filter(Boolean)
                    .join(' · ') || undefined
                }
                right={
                  <>
                    <Switch
                      label={`${enabled ? '禁用' : '启用'} ${name}`}
                      on={enabled}
                      disabled={busy === name}
                      onChange={(v) => toggle(row, v)}
                    />
                    <button
                      className="btn btn-sm btn-danger !px-2"
                      aria-label="删除"
                      disabled={busy === name}
                      onClick={() => remove(row)}
                    >
                      <Trash2 size={14} />
                    </button>
                  </>
                }
              />
            );
          })}
        </div>
      )}

      <Card className="mt-4">
        <CardTitle>从 Modrinth 添加{kindLabel}</CardTitle>
        <SearchBox placeholder={`搜索${kindLabel}名称`} onSubmit={setQuery} />
        {query && (
          <div className="mt-4">
            <ModrinthResults
              query={query}
              projectType={projectType}
              actionLabel="添加"
              onAction={async (hit) => {
                await api.post('/api/modrinth/download', {
                  project: s(hit, 'slug', 'project_id'),
                  kind,
                });
                toast('已开始下载，进度见主页', 'success');
                window.setTimeout(q.reload, 3000);
              }}
            />
          </div>
        )}
        <div className="mt-4">
          <TaskList />
        </div>
      </Card>
    </div>
  );
}

// ————————————————— 数据包 —————————————————
// GET /api/content/datapacks?world= -> {items:[{name,world,enabled,size,is_dir,pack_format,description}]}
// POST /api/content/datapacks/set-enabled {name, enabled, world}
// DELETE /api/content/datapacks/{name}?world=

export function Datapacks() {
  const nav = useNav();
  const toast = useToast();
  const [world, setWorld] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const worldsQ = useApi(() => api.get('/api/worlds'));
  const worlds = asList(worldsQ.data, 'worlds');
  const activeWorld =
    world || (worlds[0] ? s(worlds[0], 'name') : '');

  const packsQ = useApi(
    () =>
      activeWorld
        ? api.get(`/api/content/datapacks?world=${encodeURIComponent(activeWorld)}`)
        : Promise.resolve({}),
    [activeWorld],
  );
  const packs = asList(packsQ.data, 'items');

  async function toggle(row: Row, enabled: boolean) {
    const name = s(row, 'name');
    setBusy(name);
    try {
      await api.post('/api/content/datapacks/set-enabled', {
        name,
        enabled,
        world: activeWorld,
      });
      packsQ.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  async function remove(row: Row) {
    const name = s(row, 'name');
    if (!window.confirm(`确定删除数据包「${name}」？`)) return;
    setBusy(name);
    try {
      await api.delete(
        `/api/content/datapacks/${encodeURIComponent(name)}?world=${encodeURIComponent(activeWorld)}`,
      );
      toast('已删除', 'success');
      packsQ.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  return (
    <div>
      <PageHeader
        title="数据包"
        desc="数据包按世界存放，先选一个世界再管理其中的数据包。"
        actions={
          worlds.length > 0 ? (
            <select
              className="select min-w-44"
              value={activeWorld}
              onChange={(e) => setWorld(e.target.value)}
              aria-label="选择世界"
            >
              {worlds.map((w) => {
                const name = s(w, 'name');
                return (
                  <option key={name} value={name}>
                    {name}
                  </option>
                );
              })}
            </select>
          ) : undefined
        }
      />
      {worldsQ.loading && !worldsQ.data ? (
        <SkeletonRows rows={4} />
      ) : worldsQ.error && !worldsQ.data ? (
        <ErrorState message={worldsQ.error} onRetry={worldsQ.reload} />
      ) : worlds.length === 0 ? (
        <EmptyState
          title="还没有世界"
          desc="先启动游戏创建一个世界，数据包会存放在该世界的 datapacks 文件夹里。"
          action={
            <button className="btn btn-primary" onClick={() => nav('home')}>
              回主页启动游戏
            </button>
          }
        />
      ) : packsQ.loading && !packsQ.data ? (
        <SkeletonRows rows={4} />
      ) : packsQ.error && !packsQ.data ? (
        <ErrorState message={packsQ.error} onRetry={packsQ.reload} />
      ) : packs.length === 0 ? (
        <EmptyState
          title={`「${activeWorld}」暂无数据包`}
          desc="把数据包 zip 放入该世界的 datapacks 文件夹后刷新即可看到。"
          action={
            <button className="btn" onClick={packsQ.reload}>
              刷新
            </button>
          }
        />
      ) : (
        <div className="flex flex-col gap-2">
          {packs.map((row, i) => {
            const name = s(row, 'name');
            const enabled = b(row, 'enabled');
            const size = n(row, 'size');
            return (
              <RowItem
                key={name || i}
                icon={<Puzzle size={16} />}
                title={name}
                sub={
                  [
                    s(row, 'description'),
                    b(row, 'is_dir') ? '文件夹' : size != null ? fmtBytes(size) : '',
                    enabled ? '' : '已禁用',
                  ]
                    .filter(Boolean)
                    .join(' · ') || undefined
                }
                right={
                  <>
                    <Switch
                      label={`${enabled ? '禁用' : '启用'} ${name}`}
                      on={enabled}
                      disabled={busy === name}
                      onChange={(v) => toggle(row, v)}
                    />
                    <button
                      className="btn btn-sm btn-danger !px-2"
                      aria-label="删除"
                      disabled={busy === name}
                      onClick={() => remove(row)}
                    >
                      <Trash2 size={14} />
                    </button>
                  </>
                }
              />
            );
          })}
        </div>
      )}
    </div>
  );
}
