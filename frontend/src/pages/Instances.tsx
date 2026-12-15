import { useState } from 'react';
import { motion } from 'framer-motion';
import {
  ArchiveRestore,
  Boxes,
  Camera,
  Globe2,
  HardDriveDownload,
  ImageOff,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  Trash2,
} from 'lucide-react';
import {
  api,
  asList,
  asRow,
  b,
  errMsg,
  fmtBytes,
  fmtTime,
  n,
  s,
  withToken,
  type Row,
} from '../api';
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
  spring,
} from '../components/ui';

// api.py: GET /api/instances -> {instances:[{name,game_version,loader,
//   loader_version,memory_mb,isolated,...}], active: 名称}
// POST /api/instances {name, game_version, loader}; POST /api/instances/{name}/activate
// DELETE /api/instances/{name}; POST /api/launch {instance: 名称}

export function Instances() {
  const toast = useToast();
  const [name, setName] = useState('');
  const [version, setVersion] = useState('');
  const [loader, setLoader] = useState('vanilla');
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const q = useApi(async () => {
    const [instances, installed] = await Promise.all([
      api.get('/api/instances'),
      api.get('/api/versions/installed').catch(() => ({})),
    ]);
    return {
      instances: asList(instances, 'instances'),
      active: s(asRow(instances), 'active'),
      versions: asList(installed, 'versions')
        .filter((v) => b(v, 'installed'))
        .map((v) => s(v, 'id')),
    };
  });

  async function create() {
    if (!name.trim()) {
      toast('先给实例起个名字', 'error');
      return;
    }
    setCreating(true);
    try {
      await api.post('/api/instances', {
        name: name.trim(),
        game_version: version || q.data?.versions[0] || '',
        loader,
      });
      toast('实例已创建', 'success');
      setName('');
      q.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setCreating(false);
    }
  }

  async function launchInstance(inst: Row) {
    const instName = s(inst, 'name');
    setBusy(instName);
    try {
      await api.post('/api/launch', { instance: instName });
      toast(`正在启动实例「${instName}」`, 'success');
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  async function setCurrent(inst: Row) {
    const instName = s(inst, 'name');
    setBusy(instName);
    try {
      await api.post(`/api/instances/${encodeURIComponent(instName)}/activate`);
      toast('已设为当前实例', 'success');
      q.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  async function remove(inst: Row) {
    const instName = s(inst, 'name');
    if (!window.confirm(`确定删除实例「${instName}」？实例配置将被移除。`)) return;
    setBusy(instName);
    try {
      await api.delete(`/api/instances/${encodeURIComponent(instName)}`);
      toast('实例已删除', 'success');
      q.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  const instances = q.data?.instances ?? [];
  const versions = q.data?.versions ?? [];

  return (
    <div>
      <PageHeader
        title="实例"
        desc="每个实例独立存放版本、Mod、存档与设置，互不干扰。"
      />
      <Card className="mb-4">
        <CardTitle>新建实例</CardTitle>
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-52 flex-1">
            <Field label="实例名称">
              <input
                className="input w-full"
                placeholder="如：生存服专用"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </Field>
          </div>
          <div className="min-w-44">
            <Field label="游戏版本">
              <select
                className="select w-full"
                value={version || versions[0] || ''}
                onChange={(e) => setVersion(e.target.value)}
                disabled={versions.length === 0}
              >
                {versions.length === 0 && <option value="">暂无已装版本</option>}
                {versions.map((v) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </Field>
          </div>
          <div className="min-w-36">
            <Field label="加载器">
              <select
                className="select w-full"
                value={loader}
                onChange={(e) => setLoader(e.target.value)}
              >
                <option value="vanilla">原版</option>
                <option value="fabric">Fabric</option>
                <option value="quilt">Quilt</option>
                <option value="forge">Forge</option>
                <option value="neoforge">NeoForge</option>
              </select>
            </Field>
          </div>
          <button
            className="btn btn-primary"
            disabled={creating}
            onClick={create}
          >
            {creating ? <Loader2 size={15} className="spin" /> : <Plus size={15} />}
            创建
          </button>
        </div>
      </Card>

      {q.loading && !q.data ? (
        <SkeletonRows rows={4} />
      ) : q.error && !q.data ? (
        <ErrorState message={q.error} onRetry={q.reload} />
      ) : instances.length === 0 ? (
        <EmptyState
          title="暂无实例"
          desc="在上方新建一个，或去整合包页导入整合包生成实例。"
        />
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          {instances.map((inst, i) => {
            const instName = s(inst, 'name');
            const isCurrent = instName === q.data?.active;
            return (
              <motion.div
                key={instName || i}
                layout
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={spring}
                className="glass rounded-3xl p-5"
              >
                <div className="flex items-start justify-between gap-2">
                  <div
                    className="flex h-10 w-10 items-center justify-center rounded-2xl"
                    style={{ background: 'var(--accent-soft)', color: 'var(--accent)' }}
                  >
                    <Boxes size={19} />
                  </div>
                  {isCurrent && <Badge tone="accent">当前实例</Badge>}
                </div>
                <h3 className="mt-3 truncate text-[16px] font-semibold">
                  {instName || '未命名实例'}
                </h3>
                <p
                  className="mt-1 text-[12.5px]"
                  style={{ color: 'var(--text-2)' }}
                >
                  {[
                    s(inst, 'game_version'),
                    s(inst, 'loader') && s(inst, 'loader') !== 'vanilla'
                      ? `${s(inst, 'loader')} ${s(inst, 'loader_version')}`.trim()
                      : '原版',
                    n(inst, 'memory_mb') ? `${n(inst, 'memory_mb')} MB` : '',
                    b(inst, 'isolated') ? '版本隔离' : '',
                  ]
                    .filter(Boolean)
                    .join(' · ') || '—'}
                </p>
                <div className="mt-4 flex gap-2">
                  <button
                    className="btn btn-primary btn-sm flex-1"
                    disabled={busy === instName}
                    onClick={() => launchInstance(inst)}
                  >
                    {busy === instName ? (
                      <Loader2 size={13} className="spin" />
                    ) : (
                      <Play size={13} fill="currentColor" />
                    )}
                    启动
                  </button>
                  {!isCurrent && (
                    <button
                      className="btn btn-sm flex-1"
                      disabled={busy === instName}
                      onClick={() => setCurrent(inst)}
                    >
                      设为当前
                    </button>
                  )}
                  <button
                    className="btn btn-sm btn-danger !px-2"
                    aria-label="删除实例"
                    disabled={busy === instName}
                    onClick={() => remove(inst)}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </motion.div>
            );
          })}
        </div>
      )}
    </div>
  );
}

// ————————————————— 世界 —————————————————
// GET /api/worlds -> {worlds:[{name,modified,size,info:{level_name,version_name,
//   game_type_label,difficulty_label,hardcore,last_played_ms,...}|null}]}
// POST /api/worlds/{name}/backup; DELETE /api/worlds/{name}?confirm=true
// GET /api/worlds/backups -> {backups:[{name,size,modified,world}]}
// POST /api/worlds/backups/restore {name, overwrite}; DELETE /api/worlds/backups/{name}

export function Worlds() {
  const nav = useNav();
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const q = useApi(async () => {
    const [worlds, backups] = await Promise.all([
      api.get('/api/worlds'),
      api.get('/api/worlds/backups').catch(() => ({})),
    ]);
    return {
      worlds: asList(worlds, 'worlds'),
      backups: asList(backups, 'backups'),
    };
  });
  const worlds = q.data?.worlds ?? [];
  const backups = q.data?.backups ?? [];

  async function backup(world: Row) {
    const name = s(world, 'name');
    setBusy(name + 'backup');
    try {
      await api.post(`/api/worlds/${encodeURIComponent(name)}/backup`);
      toast(`已备份世界「${name}」`, 'success');
      q.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  async function removeWorld(world: Row) {
    const name = s(world, 'name');
    if (
      !window.confirm(
        `确定删除世界「${name}」？删除前会自动备份一次，存档将被移除。`,
      )
    )
      return;
    setBusy(name + 'delete');
    try {
      await api.delete(`/api/worlds/${encodeURIComponent(name)}?confirm=true`);
      toast('世界已删除（已自动备份）', 'success');
      q.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  async function restore(backupRow: Row) {
    const name = s(backupRow, 'name');
    const world = s(backupRow, 'world');
    if (
      !window.confirm(
        `用备份「${name}」恢复${world ? `世界「${world}」` : ''}？同名世界当前存档会被覆盖（覆盖前自动备份）。`,
      )
    )
      return;
    setBusy(name + 'restore');
    try {
      await api.post('/api/worlds/backups/restore', {
        name,
        overwrite: true,
      });
      toast('恢复完成', 'success');
      q.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  async function removeBackup(backupRow: Row) {
    const name = s(backupRow, 'name');
    if (!window.confirm(`确定删除备份「${name}」？`)) return;
    setBusy(name + 'delbackup');
    try {
      await api.delete(`/api/worlds/backups/${encodeURIComponent(name)}`);
      toast('备份已删除', 'success');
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
        title="世界"
        desc="单人存档列表。可以备份或删除（删除前自动备份），备份可在下方恢复。"
        actions={
          <button className="btn" onClick={q.reload}>
            <RefreshCw size={14} /> 刷新
          </button>
        }
      />
      {q.loading && !q.data ? (
        <SkeletonRows rows={4} />
      ) : q.error && !q.data ? (
        <ErrorState message={q.error} onRetry={q.reload} />
      ) : worlds.length === 0 ? (
        <EmptyState
          title="还没有世界"
          desc="启动游戏并创建一个单人世界后，会出现在这里。"
          action={
            <button className="btn btn-primary" onClick={() => nav('home')}>
              回主页启动游戏
            </button>
          }
        />
      ) : (
        <div className="flex flex-col gap-2">
          {worlds.map((w, i) => {
            const name = s(w, 'name');
            const info = asRow(w.info);
            const size = n(w, 'size');
            const played = n(info, 'last_played_ms') ?? n(w, 'modified');
            return (
              <RowItem
                key={name || i}
                icon={<Globe2 size={16} />}
                title={
                  s(info, 'level_name') && s(info, 'level_name') !== name
                    ? `${s(info, 'level_name')}（${name}）`
                    : name || '未命名世界'
                }
                sub={
                  [
                    s(info, 'game_type_label'),
                    b(info, 'hardcore') ? '极限模式' : '',
                    s(info, 'version_name'),
                    size != null ? fmtBytes(size) : '',
                    played ? `上次游玩 ${fmtTime(played)}` : '',
                  ]
                    .filter(Boolean)
                    .join(' · ') || undefined
                }
                right={
                  <>
                    <button
                      className="btn btn-sm"
                      disabled={busy === name + 'backup'}
                      onClick={() => backup(w)}
                    >
                      {busy === name + 'backup' ? (
                        <Loader2 size={13} className="spin" />
                      ) : (
                        <HardDriveDownload size={13} />
                      )}
                      备份
                    </button>
                    <button
                      className="btn btn-sm btn-danger !px-2"
                      aria-label="删除世界"
                      disabled={busy === name + 'delete'}
                      onClick={() => removeWorld(w)}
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
        <CardTitle>世界备份</CardTitle>
        {backups.length === 0 ? (
          <p className="text-[13px]" style={{ color: 'var(--text-2)' }}>
            暂无备份。在上方世界行点「备份」生成 zip 备份。
          </p>
        ) : (
          <div className="flex flex-col gap-2">
            {backups.map((bk, i) => {
              const name = s(bk, 'name');
              const size = n(bk, 'size');
              const modified = n(bk, 'modified');
              return (
                <RowItem
                  key={name || i}
                  icon={<ArchiveRestore size={16} />}
                  title={name}
                  sub={
                    [
                      s(bk, 'world') ? `世界 ${s(bk, 'world')}` : '',
                      size != null ? fmtBytes(size) : '',
                      modified ? fmtTime(modified) : '',
                    ]
                      .filter(Boolean)
                      .join(' · ') || undefined
                  }
                  right={
                    <>
                      <button
                        className="btn btn-sm"
                        disabled={busy === name + 'restore'}
                        onClick={() => restore(bk)}
                      >
                        {busy === name + 'restore' ? (
                          <Loader2 size={13} className="spin" />
                        ) : (
                          <ArchiveRestore size={13} />
                        )}
                        恢复
                      </button>
                      <button
                        className="btn btn-sm btn-danger !px-2"
                        aria-label="删除备份"
                        disabled={busy === name + 'delbackup'}
                        onClick={() => removeBackup(bk)}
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
      </Card>
    </div>
  );
}

// ————————————————— 截图 —————————————————
// GET /api/screenshots -> {screenshots:[{name,size,modified,width,height,format}]}
// 文件：GET /api/screenshots/{name}/file（<img> 用 ?token=）；DELETE /api/screenshots/{name}

export function Screenshots() {
  const nav = useNav();
  const toast = useToast();
  const q = useApi(() => api.get('/api/screenshots'));
  const shots = asList(q.data, 'screenshots');
  const [broken, setBroken] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<string | null>(null);

  async function remove(name: string) {
    if (!window.confirm(`确定删除截图「${name}」？`)) return;
    setBusy(name);
    try {
      await api.delete(`/api/screenshots/${encodeURIComponent(name)}`);
      toast('截图已删除', 'success');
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
        title="截图"
        desc="游戏内按 F2 拍的截图会保存在这里，点击可查看原图。"
        actions={
          <button className="btn" onClick={q.reload}>
            <RefreshCw size={14} /> 刷新
          </button>
        }
      />
      {q.loading && !q.data ? (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className="skeleton aspect-video rounded-3xl" />
          ))}
        </div>
      ) : q.error && !q.data ? (
        <ErrorState message={q.error} onRetry={q.reload} />
      ) : shots.length === 0 ? (
        <EmptyState
          title="暂无截图"
          desc="进入游戏后按 F2 截图，再回到这里查看。"
          action={
            <button className="btn btn-primary" onClick={() => nav('home')}>
              <Camera size={15} /> 回主页启动游戏
            </button>
          }
        />
      ) : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {shots.map((shot, i) => {
            const name = s(shot, 'name') || `截图 ${i + 1}`;
            const src = withToken(
              `/api/screenshots/${encodeURIComponent(s(shot, 'name'))}/file`,
            );
            const modified = n(shot, 'modified');
            const size = n(shot, 'size');
            const width = n(shot, 'width');
            const height = n(shot, 'height');
            return (
              <motion.div
                key={name + i}
                layout
                initial={{ opacity: 0, scale: 0.98 }}
                animate={{ opacity: 1, scale: 1 }}
                transition={spring}
                className="glass group overflow-hidden rounded-3xl"
              >
                <a href={src} target="_blank" rel="noreferrer" className="block">
                  <div
                    className="flex aspect-video items-center justify-center overflow-hidden"
                    style={{ background: 'var(--control)' }}
                  >
                    {!broken.has(name) ? (
                      <img
                        src={src}
                        alt={name}
                        loading="lazy"
                        className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-[1.03]"
                        onError={() =>
                          setBroken((prev) => new Set(prev).add(name))
                        }
                      />
                    ) : (
                      <ImageOff size={22} style={{ color: 'var(--text-3)' }} />
                    )}
                  </div>
                </a>
                <div className="flex items-start justify-between gap-2 px-4 py-3">
                  <div className="min-w-0">
                    <p className="truncate text-[13px] font-medium">{name}</p>
                    <p
                      className="mt-0.5 text-[12px]"
                      style={{ color: 'var(--text-2)' }}
                    >
                      {[
                        modified ? fmtTime(modified) : '',
                        width && height ? `${width}×${height}` : '',
                        size != null ? fmtBytes(size) : '',
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </p>
                  </div>
                  <button
                    className="btn btn-sm btn-danger !px-2"
                    aria-label="删除截图"
                    disabled={busy === name}
                    onClick={() => remove(s(shot, 'name'))}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </motion.div>
            );
          })}
        </div>
      )}
    </div>
  );
}
