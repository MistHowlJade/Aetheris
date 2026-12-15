import { useState } from 'react';
import {
  Loader2,
  Play,
  Plus,
  RefreshCw,
  Server,
  Signal,
  Trash2,
  Wifi,
} from 'lucide-react';
import { api, asList, asRow, b, errMsg, n, s, type Row } from '../api';
import { useApi, useToast } from '../hooks';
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
} from '../components/ui';

// api.py: GET /api/lan -> {worlds:[{motd,port,host,address}]}
// GET /api/servers -> {servers:[{name,address,group,icon,...}], groups}
// POST /api/servers {name,address,group}; DELETE /api/servers/{name}
// POST /api/servers/ping {address} -> {status:{online,latency_ms,
//   version_name,players_online,players_max,motd,favicon,error}}
// POST /api/launch {server: 地址或收藏名}
function addressOf(row: Row): string {
  return s(row, 'address');
}

async function joinServer(address: string) {
  await api.post('/api/launch', { server: address });
}

// ————————————————— 局域网 —————————————————

export function Lan() {
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const q = useApi(() => api.get('/api/lan'));
  const found = asList(q.data, 'worlds');

  async function join(row: Row) {
    const addr = addressOf(row);
    setBusy(addr);
    try {
      await joinServer(addr);
      toast('正在启动游戏并加入局域网世界', 'success');
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  return (
    <div>
      <PageHeader
        title="局域网联机"
        desc="同一局域网内开启了「对局域网开放」的世界会自动出现在这里。"
        actions={
          <button className="btn" onClick={q.reload}>
            <RefreshCw size={14} /> 重新扫描
          </button>
        }
      />
      {q.loading && !q.data ? (
        <SkeletonRows rows={3} />
      ) : q.error && !q.data ? (
        <ErrorState message={q.error} onRetry={q.reload} />
      ) : found.length === 0 ? (
        <EmptyState
          title="未发现局域网世界"
          desc="让朋友在游戏里按 Esc → 对局域网开放，然后点「重新扫描」。确保双方连在同一个 Wi-Fi 或有线网络下。"
          action={
            <button className="btn" onClick={q.reload}>
              <Wifi size={15} /> 重新扫描
            </button>
          }
        />
      ) : (
        <div className="flex flex-col gap-2">
          {found.map((row, i) => {
            const addr = addressOf(row);
            return (
              <RowItem
                key={addr || i}
                icon={<Wifi size={16} />}
                title={s(row, 'motd') || '局域网世界'}
                sub={addr || undefined}
                right={
                  <button
                    className="btn btn-sm btn-primary"
                    disabled={busy === addr || !addr}
                    onClick={() => join(row)}
                  >
                    {busy === addr ? (
                      <Loader2 size={13} className="spin" />
                    ) : (
                      <Play size={13} fill="currentColor" />
                    )}
                    加入
                  </button>
                }
              />
            );
          })}
        </div>
      )}

      <Card className="mt-4">
        <CardTitle>自己开局域网</CardTitle>
        <ol
          className="list-decimal space-y-1.5 pl-5 text-[13.5px] leading-relaxed"
          style={{ color: 'var(--text-2)' }}
        >
          <li>从主页启动游戏，进入单人世界。</li>
          <li>按 Esc 打开菜单，选择「对局域网开放」。</li>
          <li>朋友在同一网络下打开本页扫描，或在游戏多人列表中直接加入。</li>
        </ol>
      </Card>
    </div>
  );
}

// ————————————————— 服务器 —————————————————

interface PingInfo {
  online: boolean;
  players?: string;
  latency?: number | null;
  version?: string;
  motd?: string;
}

export function Servers() {
  const toast = useToast();
  const [name, setName] = useState('');
  const [address, setAddress] = useState('');
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [pings, setPings] = useState<Record<string, PingInfo>>({});
  const q = useApi(() => api.get('/api/servers'));
  const servers = asList(q.data, 'servers');

  async function add() {
    if (!address.trim()) {
      toast('先填写服务器地址', 'error');
      return;
    }
    setAdding(true);
    try {
      await api.post('/api/servers', {
        name: name.trim() || address.trim(),
        address: address.trim(),
      });
      toast('服务器已添加', 'success');
      setName('');
      setAddress('');
      q.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setAdding(false);
    }
  }

  async function ping(row: Row) {
    const addr = addressOf(row);
    setBusy('ping' + addr);
    try {
      const res = asRow(
        asRow(await api.post('/api/servers/ping', { address: addr })).status,
      );
      const onlinePlayers = n(res, 'players_online');
      const maxPlayers = n(res, 'players_max');
      setPings((p) => ({
        ...p,
        [addr]: {
          online: b(res, 'online'),
          players:
            onlinePlayers != null
              ? `${onlinePlayers}${maxPlayers != null ? ` / ${maxPlayers}` : ''}`
              : undefined,
          latency: n(res, 'latency_ms'),
          version: s(res, 'version_name'),
          motd: s(res, 'motd') || s(res, 'error'),
        },
      }));
    } catch (e) {
      setPings((p) => ({ ...p, [addr]: { online: false } }));
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  async function remove(row: Row) {
    const serverName = s(row, 'name');
    if (!window.confirm(`确定删除收藏服务器「${serverName}」？`)) return;
    setBusy('del' + serverName);
    try {
      await api.delete(`/api/servers/${encodeURIComponent(serverName)}`);
      toast('服务器已删除', 'success');
      q.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  async function join(row: Row) {
    const addr = addressOf(row);
    setBusy('join' + addr);
    try {
      await joinServer(addr);
      toast('正在启动游戏并连接服务器', 'success');
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  return (
    <div>
      <PageHeader
        title="服务器"
        desc="保存常用服务器，点「测速」查看在线人数与延迟，点「加入」直接进服。"
      />
      <Card className="mb-4">
        <CardTitle>添加服务器</CardTitle>
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-44 flex-1">
            <Field label="名称">
              <input
                className="input w-full"
                placeholder="如：Hypixel"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </Field>
          </div>
          <div className="min-w-56 flex-[2]">
            <Field label="地址">
              <input
                className="input w-full"
                placeholder="mc.example.com 或 127.0.0.1:25565"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
              />
            </Field>
          </div>
          <button className="btn btn-primary" disabled={adding} onClick={add}>
            {adding ? <Loader2 size={15} className="spin" /> : <Plus size={15} />}
            添加
          </button>
        </div>
      </Card>

      {q.loading && !q.data ? (
        <SkeletonRows rows={4} />
      ) : q.error && !q.data ? (
        <ErrorState message={q.error} onRetry={q.reload} />
      ) : servers.length === 0 ? (
        <EmptyState
          title="暂无服务器"
          desc="在上方添加一个服务器地址，之后可以一键测速和加入。"
        />
      ) : (
        <div className="flex flex-col gap-2">
          {servers.map((row, i) => {
            const addr = addressOf(row);
            const info = pings[addr];
            const rawIcon = s(row, 'icon');
            const icon = rawIcon
              ? rawIcon.startsWith('data:')
                ? rawIcon
                : `data:image/png;base64,${rawIcon}`
              : '';
            return (
              <RowItem
                key={s(row, 'name') || addr || i}
                icon={
                  icon ? (
                    <img src={icon} alt="" className="h-9 w-9 rounded-xl" />
                  ) : (
                    <Server size={16} />
                  )
                }
                title={
                  <span className="flex items-center gap-2">
                    {s(row, 'name') || addr}
                    {info &&
                      (info.online ? (
                        <Badge tone="success">在线</Badge>
                      ) : (
                        <Badge tone="danger">离线</Badge>
                      ))}
                  </span>
                }
                sub={
                  [
                    addr,
                    s(row, 'group'),
                    info?.motd,
                    info?.players ? `玩家 ${info.players}` : '',
                    info?.latency != null ? `${Math.round(info.latency)} ms` : '',
                    info?.version,
                  ]
                    .filter(Boolean)
                    .join(' · ') || undefined
                }
                right={
                  <>
                    <button
                      className="btn btn-sm"
                      disabled={busy === 'ping' + addr}
                      onClick={() => ping(row)}
                    >
                      {busy === 'ping' + addr ? (
                        <Loader2 size={13} className="spin" />
                      ) : (
                        <Signal size={13} />
                      )}
                      测速
                    </button>
                    <button
                      className="btn btn-sm btn-primary"
                      disabled={busy === 'join' + addr}
                      onClick={() => join(row)}
                    >
                      {busy === 'join' + addr ? (
                        <Loader2 size={13} className="spin" />
                      ) : (
                        <Play size={13} fill="currentColor" />
                      )}
                      加入
                    </button>
                    <button
                      className="btn btn-sm btn-danger !px-2"
                      aria-label="删除服务器"
                      disabled={busy === 'del' + s(row, 'name')}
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
