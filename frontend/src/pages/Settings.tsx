import { useEffect, useMemo, useRef, useState } from 'react';
import {
  CircleUserRound,
  Copy,
  Download,
  ExternalLink,
  FileWarning,
  Gauge,
  Loader2,
  RefreshCw,
  ScrollText,
  ShieldCheck,
  Trash2,
} from 'lucide-react';
import {
  ApiError,
  api,
  asList,
  asRow,
  b,
  errMsg,
  fmtBytes,
  fmtTime,
  n,
  s,
  type Row,
} from '../api';
import { useApi, useToast } from '../hooks';
import {
  Badge,
  Card,
  CardTitle,
  EmptyState,
  ErrorState,
  Field,
  PageHeader,
  ProgressBar,
  RowItem,
  SkeletonRows,
  Switch,
  TaskList,
} from '../components/ui';

// ————————————————— 账户 —————————————————
// api.py: GET /api/accounts -> {accounts:[{id,name,kind,uuid,active}], active}
// POST /api/accounts/microsoft/device-code -> 202 {login_id,user_code,
//   verification_uri,interval,expires_in,status:pending}
// GET  /api/accounts/microsoft/device-code/{login_id} -> {status,account,error}
// POST /api/accounts/authlib/login {server_url,username,password[,role]}
//   多角色时 409 {error, profiles:[{id,name}]}，选角色后带 role 重发
// POST /api/accounts/{id}/activate | /refresh; DELETE /api/accounts/{id}
// 后端不支持离线账户（正版/外置登录），不提供假入口。

function isRowLike(v: unknown): v is Row {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

interface DeviceLogin {
  loginId: string;
  userCode: string;
  verificationUri: string;
}

export function Accounts() {
  const toast = useToast();
  const [device, setDevice] = useState<DeviceLogin | null>(null);
  const [loginState, setLoginState] = useState('');
  const [starting, setStarting] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const pollRef = useRef<number | null>(null);

  // 外置登录表单
  const [serverUrl, setServerUrl] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [roles, setRoles] = useState<Row[]>([]);
  const [authlibBusy, setAuthlibBusy] = useState(false);

  const q = useApi(() => api.get('/api/accounts'));
  const accounts = asList(q.data, 'accounts');
  const activeId = s(asRow(q.data), 'active');

  useEffect(
    () => () => {
      if (pollRef.current) window.clearInterval(pollRef.current);
    },
    [],
  );

  async function startMicrosoftLogin() {
    setStarting(true);
    setLoginState('');
    try {
      const res = asRow(await api.post('/api/accounts/microsoft/device-code'));
      const info: DeviceLogin = {
        loginId: s(res, 'login_id'),
        userCode: s(res, 'user_code'),
        verificationUri: s(res, 'verification_uri') || 'https://microsoft.com/link',
      };
      setDevice(info);
      setLoginState('等待你在浏览器中完成授权…');
      if (pollRef.current) window.clearInterval(pollRef.current);
      pollRef.current = window.setInterval(async () => {
        try {
          const st = asRow(
            await api.get(
              `/api/accounts/microsoft/device-code/${encodeURIComponent(info.loginId)}`,
            ),
          );
          const status = s(st, 'status').toLowerCase();
          if (status === 'done') {
            if (pollRef.current) window.clearInterval(pollRef.current);
            setDevice(null);
            setLoginState('');
            toast('Microsoft 账户登录成功', 'success');
            q.reload();
          } else if (status === 'error') {
            if (pollRef.current) window.clearInterval(pollRef.current);
            setDevice(null);
            setLoginState(
              s(asRow(st.error), 'message') || '登录失败或验证码已过期，请重试。',
            );
          }
        } catch {
          // 轮询失败先不打断，下一轮再试
        }
      }, 3000);
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setStarting(false);
    }
  }

  async function authlibLogin(role?: string) {
    if (!serverUrl.trim() || !username.trim() || !password) {
      toast('填写外置登录服务器、账号与密码', 'error');
      return;
    }
    setAuthlibBusy(true);
    try {
      await api.post('/api/accounts/authlib/login', {
        server_url: serverUrl.trim(),
        username: username.trim(),
        password,
        role: role || undefined,
      });
      toast('外置登录成功', 'success');
      setPassword('');
      setRoles([]);
      q.reload();
    } catch (e) {
      // 多角色：后端 409 {error, profiles:[{id,name}]}，点选角色后带 role 重发
      if (e instanceof ApiError && Array.isArray(e.data.profiles)) {
        setRoles(e.data.profiles.filter(isRowLike));
        toast('该账号有多个角色，请选择要登录的角色', 'error');
      } else {
        toast(errMsg(e), 'error');
      }
    } finally {
      setAuthlibBusy(false);
    }
  }

  async function activate(acc: Row) {
    const id = s(acc, 'id');
    setBusy(id);
    try {
      await api.post(`/api/accounts/${encodeURIComponent(id)}/activate`);
      toast('已切换当前账户', 'success');
      q.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  async function refresh(acc: Row) {
    const id = s(acc, 'id');
    setBusy(id);
    try {
      await api.post(`/api/accounts/${encodeURIComponent(id)}/refresh`);
      toast('登录状态已刷新', 'success');
      q.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setBusy(null);
    }
  }

  async function remove(acc: Row) {
    const id = s(acc, 'id');
    if (!window.confirm(`确定删除账户「${s(acc, 'name')}」？保存的登录状态会一并清除。`))
      return;
    setBusy(id);
    try {
      await api.delete(`/api/accounts/${encodeURIComponent(id)}`);
      toast('账户已删除', 'success');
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
        title="账户"
        desc="Microsoft 正版登录或外置登录（authlib-injector）。本启动器不支持离线账户。"
      />

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="flex flex-col gap-4">
          <Card>
            <CardTitle>Microsoft 正版登录</CardTitle>
            {device ? (
              <div className="flex flex-col gap-3">
                <p className="text-[13.5px] leading-relaxed" style={{ color: 'var(--text-2)' }}>
                  打开下面的链接，输入验证码并登录你的 Microsoft 账户，完成后这里会自动更新。
                </p>
                <div className="glass-soft flex items-center justify-between rounded-2xl px-4 py-3">
                  <span className="tnum text-[22px] font-bold tracking-[0.2em]">
                    {device.userCode || '—'}
                  </span>
                  <button
                    className="btn btn-sm"
                    onClick={() => {
                      navigator.clipboard
                        ?.writeText(device.userCode)
                        .then(() => toast('验证码已复制', 'success'))
                        .catch(() => toast('复制失败，请手动输入', 'error'));
                    }}
                  >
                    <Copy size={13} /> 复制
                  </button>
                </div>
                <a
                  className="btn btn-primary w-fit"
                  href={device.verificationUri}
                  target="_blank"
                  rel="noreferrer"
                >
                  <ExternalLink size={15} /> 打开 {device.verificationUri.replace(/^https?:\/\//, '')}
                </a>
                {loginState && (
                  <p className="flex items-center gap-2 text-[13px]" style={{ color: 'var(--text-2)' }}>
                    <Loader2 size={14} className="spin" /> {loginState}
                  </p>
                )}
              </div>
            ) : (
              <div className="flex flex-col gap-3">
                <p className="text-[13.5px] leading-relaxed" style={{ color: 'var(--text-2)' }}>
                  使用设备验证码登录，不需要在启动器里输入密码。需要先在启动设置里填 Azure Client ID。
                </p>
                <button
                  className="btn btn-primary w-fit"
                  disabled={starting}
                  onClick={startMicrosoftLogin}
                >
                  {starting ? (
                    <Loader2 size={15} className="spin" />
                  ) : (
                    <ShieldCheck size={15} />
                  )}
                  登录 Microsoft 账户
                </button>
                {loginState && (
                  <p className="text-[13px]" style={{ color: 'var(--danger)' }}>
                    {loginState}
                  </p>
                )}
              </div>
            )}
          </Card>

          <Card>
            <CardTitle>外置登录</CardTitle>
            <div className="flex flex-col gap-3">
              <Field label="服务器地址" hint="合法 Yggdrasil 服务器（如皮肤站），须为 https。">
                <input
                  className="input w-full"
                  placeholder="https://example.com/api/yggdrasil"
                  value={serverUrl}
                  onChange={(e) => setServerUrl(e.target.value)}
                />
              </Field>
              <div className="grid grid-cols-2 gap-3">
                <Field label="账号">
                  <input
                    className="input w-full"
                    placeholder="邮箱或用户名"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                  />
                </Field>
                <Field label="密码" hint="只用于当次登录，不保存。">
                  <input
                    className="input w-full"
                    type="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                  />
                </Field>
              </div>
              {roles.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {roles.map((r) => (
                    <button
                      key={s(r, 'id', 'name')}
                      className="btn btn-sm"
                      onClick={() => authlibLogin(s(r, 'name'))}
                    >
                      以 {s(r, 'name')} 登录
                    </button>
                  ))}
                </div>
              )}
              <button
                className="btn w-fit"
                disabled={authlibBusy}
                onClick={() => authlibLogin()}
              >
                {authlibBusy && <Loader2 size={15} className="spin" />}
                外置登录
              </button>
            </div>
          </Card>
        </div>

        <Card>
          <CardTitle
            action={
              <button className="btn btn-sm" onClick={q.reload}>
                <RefreshCw size={13} /> 刷新
              </button>
            }
          >
            已保存账户
          </CardTitle>
          {q.loading && !q.data ? (
            <SkeletonRows rows={3} />
          ) : q.error && !q.data ? (
            <ErrorState message={q.error} onRetry={q.reload} />
          ) : accounts.length === 0 ? (
            <EmptyState
              title="暂无账户"
              desc="在左侧登录 Microsoft 正版账户，或使用外置登录。"
            />
          ) : (
            <div className="flex flex-col gap-2">
              {accounts.map((acc, i) => {
                const id = s(acc, 'id');
                const name = s(acc, 'name');
                const kind = s(acc, 'kind');
                const isCurrent = acc.active === true || id === activeId;
                return (
                  <RowItem
                    key={id || name || i}
                    icon={<CircleUserRound size={16} />}
                    title={name || '未命名账户'}
                    sub={
                      [
                        kind === 'microsoft'
                          ? 'Microsoft 正版'
                          : kind === 'authlib'
                            ? '外置登录'
                            : kind,
                        s(acc, 'uuid'),
                      ]
                        .filter(Boolean)
                        .join(' · ') || undefined
                    }
                    right={
                      <>
                        {isCurrent ? (
                          <Badge tone="accent">当前</Badge>
                        ) : (
                          <button
                            className="btn btn-sm"
                            disabled={busy === id}
                            onClick={() => activate(acc)}
                          >
                            切换
                          </button>
                        )}
                        <button
                          className="btn btn-sm"
                          disabled={busy === id}
                          onClick={() => refresh(acc)}
                        >
                          刷新登录
                        </button>
                        <button
                          className="btn btn-sm btn-danger !px-2"
                          aria-label="删除账户"
                          disabled={busy === id}
                          onClick={() => remove(acc)}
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
    </div>
  );
}

// ————————————————— 游戏设置（options.txt） —————————————————
// GET /api/options -> {values:{键:typed值}, raw:{键:字符串}}
// PUT /api/options {values:{...}} -> {updated, values}

const OPTION_LABELS: Record<string, string> = {
  fov: '视野（FOV）',
  renderDistance: '渲染距离',
  simulationDistance: '模拟距离',
  graphicsMode: '画质',
  particles: '粒子效果',
  vsync: '垂直同步',
  fullscreen: '全屏',
  lang: '语言',
  sensitivity: '鼠标灵敏度',
  soundCategory_master: '主音量',
  maxFps: '帧率上限',
  bobView: '视角晃动',
  autoJump: '自动跳跃',
  guiScale: '界面尺寸',
  clouds: '云',
  entityShadows: '实体阴影',
  mipmapLevels: '纹理细节（Mipmap）',
  ao: '平滑光照',
  biomeBlendRadius: '生物群系过渡',
  gamma: '亮度',
};

export function GameSettings() {
  const toast = useToast();
  const q = useApi(() => api.get('/api/options'));
  const [form, setForm] = useState<Row>({});
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [filter, setFilter] = useState('');

  useEffect(() => {
    if (q.data) {
      setForm(asRow(asRow(q.data).values));
      setDirty(false);
    }
  }, [q.data]);

  const entries = useMemo(
    () =>
      Object.entries(form).filter(
        ([k]) =>
          !filter ||
          k.toLowerCase().includes(filter.toLowerCase()) ||
          (OPTION_LABELS[k] ?? '').includes(filter),
      ),
    [form, filter],
  );

  async function save() {
    setSaving(true);
    try {
      await api.put('/api/options', { values: form });
      toast('游戏设置已保存，下次启动生效', 'success');
      setDirty(false);
      q.reload();
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setSaving(false);
    }
  }

  return (
    <div>
      <PageHeader
        title="游戏设置"
        desc="直接编辑游戏的 options 设置，保存后下次启动生效（保存前自动备份）。"
        actions={
          <button className="btn btn-primary" disabled={!dirty || saving} onClick={save}>
            {saving && <Loader2 size={15} className="spin" />}
            保存
          </button>
        }
      />
      {q.loading && !q.data ? (
        <SkeletonRows rows={6} />
      ) : q.error && !q.data ? (
        <ErrorState message={q.error} onRetry={q.reload} />
      ) : Object.keys(form).length === 0 ? (
        <EmptyState
          title="暂无游戏设置"
          desc="先启动一次游戏生成设置文件，再回到这里调整。"
        />
      ) : (
        <>
          <input
            className="input mb-4 w-full max-w-sm"
            placeholder="搜索设置项，如 渲染距离 / fov"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
          <Card>
            <div className="grid gap-x-8 gap-y-4 md:grid-cols-2">
              {entries.map(([key, value]) => (
                <div key={key} className="flex items-center justify-between gap-4">
                  <div className="min-w-0">
                    <p className="truncate text-[13.5px] font-medium">
                      {OPTION_LABELS[key] ?? key}
                    </p>
                    {OPTION_LABELS[key] && (
                      <p className="truncate text-[11.5px]" style={{ color: 'var(--text-3)' }}>
                        {key}
                      </p>
                    )}
                  </div>
                  {typeof value === 'boolean' ? (
                    <Switch
                      label={OPTION_LABELS[key] ?? key}
                      on={value}
                      onChange={(v) => {
                        setForm((f) => ({ ...f, [key]: v }));
                        setDirty(true);
                      }}
                    />
                  ) : typeof value === 'number' ? (
                    <input
                      className="input tnum w-28 text-right"
                      type="number"
                      step="any"
                      value={value}
                      onChange={(e) => {
                        setForm((f) => ({ ...f, [key]: Number(e.target.value) }));
                        setDirty(true);
                      }}
                    />
                  ) : (
                    <input
                      className="input w-40 text-right"
                      value={String(value ?? '')}
                      onChange={(e) => {
                        setForm((f) => ({ ...f, [key]: e.target.value }));
                        setDirty(true);
                      }}
                    />
                  )}
                </div>
              ))}
            </div>
            {entries.length === 0 && (
              <p className="py-6 text-center text-[13px]" style={{ color: 'var(--text-2)' }}>
                没有匹配「{filter}」的设置项。
              </p>
            )}
          </Card>
        </>
      )}
    </div>
  );
}

// ————————————————— 日志 —————————————————
// GET /api/logs -> {logs:[{name,path,kind,size,modified_at}]}
// GET /api/logs/read?path=&tail=&keyword=&level= -> {name, lines:[字符串]}

const LOG_KIND_LABELS: Record<string, string> = {
  launcher: '启动器',
  game: '游戏',
  crash: '崩溃',
  jvm: 'JVM',
};

export function Logs() {
  const toast = useToast();
  const [filter, setFilter] = useState('');
  const [selectedPath, setSelectedPath] = useState('');
  const listQ = useApi(() => api.get('/api/logs'));
  const logs = asList(listQ.data, 'logs');
  const activePath = selectedPath || (logs[0] ? s(logs[0], 'path') : '');

  const contentQ = useApi(
    () =>
      activePath
        ? api.get(
            `/api/logs/read?path=${encodeURIComponent(activePath)}&tail=500`,
          )
        : Promise.resolve({}),
    [activePath],
  );
  const rawLines = asRow(contentQ.data).lines;
  const lines = (Array.isArray(rawLines) ? rawLines.map(String) : []).map(
    (text) => ({
      text,
      level: /ERROR|FATAL/.test(text)
        ? 'ERROR'
        : /WARN/.test(text)
          ? 'WARN'
          : 'INFO',
    }),
  );
  const shown = lines.filter(
    (l) => !filter || l.text.toLowerCase().includes(filter.toLowerCase()),
  );

  return (
    <div>
      <PageHeader
        title="日志"
        desc="启动器与游戏的日志文件，出问题时先看这里（内容自动脱敏）。"
        actions={
          <>
            <button
              className="btn"
              onClick={() => {
                navigator.clipboard
                  ?.writeText(shown.map((l) => l.text).join('\n'))
                  .then(() => toast('日志已复制', 'success'))
                  .catch(() => toast('复制失败', 'error'));
              }}
            >
              <Copy size={14} /> 复制
            </button>
            <button
              className="btn"
              onClick={() => {
                listQ.reload();
                contentQ.reload();
              }}
            >
              <RefreshCw size={14} /> 刷新
            </button>
          </>
        }
      />
      {listQ.loading && !listQ.data ? (
        <SkeletonRows rows={6} />
      ) : listQ.error && !listQ.data ? (
        <ErrorState message={listQ.error} onRetry={listQ.reload} />
      ) : logs.length === 0 ? (
        <EmptyState
          title="暂无日志"
          desc="启动一次游戏后，日志会出现在这里。"
        />
      ) : (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <select
              className="select min-w-64"
              value={activePath}
              onChange={(e) => setSelectedPath(e.target.value)}
              aria-label="选择日志文件"
            >
              {logs.map((log) => (
                <option key={s(log, 'path')} value={s(log, 'path')}>
                  {LOG_KIND_LABELS[s(log, 'kind')] ?? s(log, 'kind')} · {s(log, 'name')}
                  {n(log, 'size') != null ? `（${fmtBytes(n(log, 'size'))}）` : ''}
                </option>
              ))}
            </select>
            <input
              className="input w-full max-w-xs"
              placeholder="过滤关键词，如 ERROR"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
          </div>
          {contentQ.loading && !contentQ.data ? (
            <SkeletonRows rows={6} />
          ) : contentQ.error && !contentQ.data ? (
            <ErrorState message={contentQ.error} onRetry={contentQ.reload} />
          ) : shown.length === 0 ? (
            <EmptyState
              title="日志为空"
              desc={filter ? `没有包含「${filter}」的日志行。` : '该日志文件暂无内容。'}
            />
          ) : (
            <Card className="!p-0">
              <div className="scroll-area max-h-[62vh] overflow-auto px-4 py-3 font-mono text-[12px] leading-relaxed">
                {shown.map((l, i) => (
                  <div
                    key={i}
                    className="flex gap-2 whitespace-pre-wrap break-all py-0.5"
                    style={{
                      color:
                        l.level === 'ERROR' || l.level === 'FATAL'
                          ? 'var(--danger)'
                          : l.level === 'WARN'
                            ? 'var(--warning)'
                            : 'var(--text-2)',
                    }}
                  >
                    <ScrollText size={12} className="mt-1 flex-none opacity-40" />
                    <span>{l.text}</span>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </>
      )}
    </div>
  );
}

// ————————————————— 性能 —————————————————
// GET /api/performance -> {memory:{total_mb,available_mb},
//   recommendation:{recommended_mb,minimum_mb,maximum_mb,reason},
//   memory_mb, jvm_preset, presets:[{preset,label,description,min_java,args,warnings}],
//   prelaunch:{version,ok,items:[{name,status,detail}]}}
// PUT /api/performance/preset {preset, memory_mb}
// 后端无实时 FPS/CPU 采样，不显示假数据。

const CHECK_STATUS: Record<string, { label: string; tone: 'success' | 'warning' | 'danger' | 'neutral' }> = {
  ok: { label: '通过', tone: 'success' },
  warn: { label: '警告', tone: 'warning' },
  error: { label: '错误', tone: 'danger' },
  info: { label: '提示', tone: 'neutral' },
};

export function Performance() {
  const toast = useToast();
  const q = useApi(() => api.get('/api/performance'));
  const [busy, setBusy] = useState<string | null>(null);
  const row = asRow(q.data);
  const memory = asRow(row.memory);
  const recommendation = asRow(row.recommendation);
  const presets = asList(row, 'presets');
  const prelaunch = asRow(row.prelaunch);
  const checkItems = asList(prelaunch, 'items');
  const totalMb = n(memory, 'total_mb');
  const availableMb = n(memory, 'available_mb');
  const currentMemory = n(row, 'memory_mb');
  const recommendedMb = n(recommendation, 'recommended_mb');

  async function applyPreset(preset: string, memoryMb?: number) {
    setBusy(preset + (memoryMb ?? ''));
    try {
      await api.put('/api/performance/preset', {
        preset,
        memory_mb: memoryMb,
      });
      toast('性能设置已保存', 'success');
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
        title="性能"
        desc="系统内存、分配内存推荐、JVM 预设与启动前检查。"
        actions={
          <button className="btn" onClick={q.reload}>
            <RefreshCw size={14} /> 重新检查
          </button>
        }
      />
      {q.loading && !q.data ? (
        <SkeletonRows rows={4} />
      ) : q.error && !q.data ? (
        <ErrorState message={q.error} onRetry={q.reload} />
      ) : (
        <div className="flex flex-col gap-4">
          <div className="grid gap-4 md:grid-cols-2">
            <Card>
              <CardTitle>系统内存</CardTitle>
              <p className="tnum text-[32px] font-bold leading-none">
                {totalMb != null ? `${(totalMb / 1024).toFixed(1)} GB` : '—'}
                <span className="ml-2 text-[14px] font-medium" style={{ color: 'var(--text-2)' }}>
                  {availableMb != null
                    ? `可用 ${(availableMb / 1024).toFixed(1)} GB`
                    : '可用量未知'}
                </span>
              </p>
              {totalMb != null && availableMb != null && totalMb > 0 && (
                <div className="mt-5">
                  <ProgressBar percent={((totalMb - availableMb) / totalMb) * 100} />
                  <p className="mt-2 text-[12px]" style={{ color: 'var(--text-2)' }}>
                    已用 {Math.round(((totalMb - availableMb) / totalMb) * 100)}%
                  </p>
                </div>
              )}
            </Card>
            <Card>
              <CardTitle>分配内存</CardTitle>
              <p className="tnum text-[32px] font-bold leading-none">
                {currentMemory != null ? `${currentMemory} MB` : '—'}
                <span className="ml-2 text-[14px] font-medium" style={{ color: 'var(--text-2)' }}>
                  当前设置
                </span>
              </p>
              {recommendedMb != null && (
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <p className="text-[13px]" style={{ color: 'var(--text-2)' }}>
                    推荐 {recommendedMb} MB
                    {s(recommendation, 'reason')
                      ? `（${s(recommendation, 'reason')}）`
                      : ''}
                  </p>
                  {recommendedMb !== currentMemory && (
                    <button
                      className="btn btn-sm"
                      disabled={busy === s(row, 'jvm_preset') + recommendedMb}
                      onClick={() =>
                        applyPreset(s(row, 'jvm_preset') || 'default', recommendedMb)
                      }
                    >
                      采用推荐值
                    </button>
                  )}
                </div>
              )}
            </Card>
          </div>

          <Card>
            <CardTitle>JVM 预设</CardTitle>
            <div className="flex flex-col gap-2">
              {presets.map((preset) => {
                const key = s(preset, 'preset');
                const isCurrent = key === s(row, 'jvm_preset');
                const warnings = Array.isArray(preset.warnings)
                  ? (preset.warnings as unknown[]).map(String)
                  : [];
                return (
                  <RowItem
                    key={key}
                    icon={<Gauge size={16} />}
                    title={s(preset, 'label') || key}
                    sub={
                      [s(preset, 'description'), ...warnings]
                        .filter(Boolean)
                        .join(' · ') || undefined
                    }
                    right={
                      isCurrent ? (
                        <Badge tone="accent">使用中</Badge>
                      ) : (
                        <button
                          className="btn btn-sm"
                          disabled={busy === key}
                          onClick={() => applyPreset(key)}
                        >
                          {busy === key && <Loader2 size={13} className="spin" />}
                          选用
                        </button>
                      )
                    }
                  />
                );
              })}
            </div>
          </Card>

          <Card>
            <CardTitle>
              启动前检查{s(prelaunch, 'version') ? `（${s(prelaunch, 'version')}）` : ''}
            </CardTitle>
            {checkItems.length === 0 ? (
              <p className="text-[13px]" style={{ color: 'var(--text-2)' }}>
                暂无检查结果。先在主页选择已安装版本。
              </p>
            ) : (
              <div className="flex flex-col gap-2">
                {checkItems.map((item, i) => {
                  const st = CHECK_STATUS[s(item, 'status')] ?? CHECK_STATUS.info;
                  return (
                    <RowItem
                      key={s(item, 'name') || i}
                      title={s(item, 'name')}
                      sub={s(item, 'detail', 'message') || undefined}
                      right={<Badge tone={st.tone}>{st.label}</Badge>}
                    />
                  );
                })}
              </div>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}

// ————————————————— 崩溃分析 —————————————————
// GET /api/crash/latest -> {report:{path,kind,description,exception,
//   game_version,java_version,time_text,suspected_mods,findings:[{code,title,
//   severity,explanation,suggestions,evidence}],looks_like_crash,summary}}
// 无崩溃文件时后端 409 operation_failed（中文提示），按空状态展示。

export function Crash() {
  const q = useApi(() => api.get('/api/crash/latest'));
  const report = asRow(asRow(q.data).report);
  const findings = asList(report, 'findings');
  const suspected = Array.isArray(report.suspected_mods)
    ? (report.suspected_mods as unknown[]).map(String)
    : [];
  const hasCrash = b(report, 'looks_like_crash') || findings.length > 0;
  const noCrashFile =
    q.error != null &&
    (q.error.includes('没找到') || q.error.includes('crash-reports'));

  return (
    <div>
      <PageHeader
        title="崩溃分析"
        desc="最近一次游戏崩溃的原因与处理建议（本地分析，不上传日志）。"
        actions={
          <button className="btn" onClick={q.reload}>
            <RefreshCw size={14} /> 重新检查
          </button>
        }
      />
      {q.loading && !q.data ? (
        <SkeletonRows rows={4} />
      ) : noCrashFile ? (
        <EmptyState
          title="暂无崩溃报告"
          desc="游戏最近没有崩溃。如果刚崩过，稍等几秒再点重新检查。"
        />
      ) : q.error && !q.data ? (
        <ErrorState message={q.error} onRetry={q.reload} />
      ) : !hasCrash ? (
        <EmptyState
          title="未发现崩溃迹象"
          desc={
            s(report, 'path')
              ? `已检查 ${s(report, 'path')}，未识别出崩溃原因。`
              : '游戏最近没有崩溃。'
          }
        />
      ) : (
        <div className="flex flex-col gap-4">
          <Card>
            <div className="flex items-start gap-3">
              <div
                className="flex h-10 w-10 flex-none items-center justify-center rounded-2xl"
                style={{ background: 'var(--control)', color: 'var(--danger)' }}
              >
                <FileWarning size={19} />
              </div>
              <div className="min-w-0">
                <h2 className="text-[16px] font-semibold leading-snug">
                  {s(report, 'description') ||
                    s(report, 'exception') ||
                    '游戏异常退出'}
                </h2>
                <p className="mt-1 text-[12.5px]" style={{ color: 'var(--text-2)' }}>
                  {[
                    s(report, 'time_text'),
                    s(report, 'game_version')
                      ? `Minecraft ${s(report, 'game_version')}`
                      : '',
                    s(report, 'java_version')
                      ? `Java ${s(report, 'java_version')}`
                      : '',
                    s(report, 'path'),
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </p>
                {suspected.length > 0 && (
                  <p className="mt-2 text-[13px]">
                    疑似相关 Mod：{suspected.join('、')}
                  </p>
                )}
              </div>
            </div>
          </Card>

          {findings.map((finding, i) => {
            const suggestions = Array.isArray(finding.suggestions)
              ? (finding.suggestions as unknown[]).map(String)
              : [];
            return (
              <Card key={s(finding, 'code') || i}>
                <CardTitle
                  action={
                    s(finding, 'severity') ? (
                      <Badge
                        tone={
                          s(finding, 'severity') === '高'
                            ? 'danger'
                            : s(finding, 'severity') === '中'
                              ? 'warning'
                              : 'neutral'
                        }
                      >
                        严重程度 {s(finding, 'severity')}
                      </Badge>
                    ) : undefined
                  }
                >
                  {s(finding, 'title') || '发现的问题'}
                </CardTitle>
                {s(finding, 'explanation') && (
                  <p className="text-[13.5px] leading-relaxed">
                    {s(finding, 'explanation')}
                  </p>
                )}
                {suggestions.length > 0 && (
                  <ul className="mt-3 list-disc space-y-1.5 pl-5 text-[13.5px] leading-relaxed">
                    {suggestions.map((text, j) => (
                      <li key={j}>{text}</li>
                    ))}
                  </ul>
                )}
                {s(finding, 'evidence') && (
                  <pre
                    className="scroll-area mt-3 max-h-40 overflow-auto whitespace-pre-wrap break-all rounded-2xl px-3 py-2 font-mono text-[12px] leading-relaxed"
                    style={{ background: 'var(--control)', color: 'var(--text-2)' }}
                  >
                    {s(finding, 'evidence')}
                  </pre>
                )}
              </Card>
            );
          })}

          {s(report, 'summary') && (
            <Card>
              <CardTitle>分析摘要</CardTitle>
              <pre
                className="scroll-area max-h-[50vh] overflow-auto whitespace-pre-wrap break-all font-mono text-[12px] leading-relaxed"
                style={{ color: 'var(--text-2)' }}
              >
                {s(report, 'summary')}
              </pre>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}

// ————————————————— 检查更新 —————————————————
// GET /api/update/check -> {update:{current_version,latest_version,
//   update_available,source,error,release:{name,body,html_url,published_at}|null,
//   download_url,summary,note}}
// GET /api/java -> {found,java,configured,candidates,supported,downloaded}
// POST /api/java/download {major} -> 202 {task_id}

export function Update() {
  const toast = useToast();
  const q = useApi(() => api.get('/api/update/check'));
  const javaQ = useApi(() => api.get('/api/java').catch(() => ({})));
  const [downloadingJava, setDownloadingJava] = useState<number | null>(null);
  const update = asRow(asRow(q.data).update);
  const release = asRow(update.release);
  const current = s(update, 'current_version');
  const latest = s(update, 'latest_version');
  const hasUpdate = b(update, 'update_available');
  const downloadUrl = s(update, 'download_url');
  const notes = s(release, 'body');
  const checkFailed = s(update, 'source') === 'none';

  const javaRow = asRow(javaQ.data);
  const detectedJava = asRow(javaRow.java);
  const supported = Array.isArray(javaRow.supported)
    ? (javaRow.supported as unknown[]).map(Number).filter(Boolean)
    : [];
  const downloaded = asRow(javaRow.downloaded);

  async function downloadJava(major: number) {
    setDownloadingJava(major);
    try {
      await api.post('/api/java/download', { major });
      toast(`开始下载 Java ${major}，进度见下方`, 'success');
    } catch (e) {
      toast(errMsg(e), 'error');
    } finally {
      setDownloadingJava(null);
    }
  }

  return (
    <div>
      <PageHeader
        title="检查更新"
        desc="启动器版本与本机 Java 运行时状态。"
        actions={
          <button className="btn" onClick={q.reload}>
            <RefreshCw size={14} /> 重新检查
          </button>
        }
      />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardTitle>Aetheris 启动器</CardTitle>
          {q.loading && !q.data ? (
            <SkeletonRows rows={2} />
          ) : q.error && !q.data ? (
            <ErrorState message={q.error} onRetry={q.reload} />
          ) : (
            <div className="flex flex-col gap-3">
              <div className="flex items-center gap-3">
                <span className="tnum text-[28px] font-bold leading-none">
                  {current ? `v${current.replace(/^v/, '')}` : '—'}
                </span>
                {hasUpdate ? (
                  <Badge tone="accent">
                    有新版本{latest ? ` v${latest.replace(/^v/, '')}` : ''}
                  </Badge>
                ) : checkFailed ? (
                  <Badge tone="warning">检查失败</Badge>
                ) : (
                  <Badge tone="success">已是最新</Badge>
                )}
              </div>
              {checkFailed && s(update, 'error') && (
                <p className="text-[13px]" style={{ color: 'var(--text-2)' }}>
                  {s(update, 'error')}
                </p>
              )}
              {hasUpdate && downloadUrl && (
                <a
                  className="btn btn-primary w-fit"
                  href={downloadUrl}
                  target="_blank"
                  rel="noreferrer"
                >
                  <ExternalLink size={15} /> 前往下载新版本
                </a>
              )}
              {notes && (
                <div>
                  <p className="mb-1.5 text-[13px] font-medium">
                    更新说明{s(release, 'published_at') ? `（${fmtTime(s(release, 'published_at'))}）` : ''}
                  </p>
                  <p
                    className="whitespace-pre-wrap text-[13px] leading-relaxed"
                    style={{ color: 'var(--text-2)' }}
                  >
                    {notes}
                  </p>
                </div>
              )}
              {!hasUpdate && !checkFailed && (
                <p className="text-[13px]" style={{ color: 'var(--text-2)' }}>
                  当前已是最新版本，无需更新。
                </p>
              )}
              {s(update, 'note') && (
                <p className="text-[12px]" style={{ color: 'var(--text-3)' }}>
                  {s(update, 'note')}
                </p>
              )}
            </div>
          )}
        </Card>

        <Card>
          <CardTitle>Java 运行时</CardTitle>
          {javaQ.loading && !javaQ.data ? (
            <SkeletonRows rows={2} />
          ) : (
            <div className="flex flex-col gap-3">
              {detectedJava.path ? (
                <RowItem
                  title={`Java ${s(detectedJava, 'version')}`}
                  sub={s(detectedJava, 'path')}
                  right={<Badge tone="accent">使用中</Badge>}
                />
              ) : (
                <EmptyState
                  title="未检测到 Java"
                  desc="启动游戏需要 Java 运行时，可在下方自动下载合适的版本。"
                />
              )}
              {supported.length > 0 && (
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
                      下载 Java {major}
                      {downloaded[String(major)] ? '（已下载）' : ''}
                    </button>
                  ))}
                </div>
              )}
              <TaskList />
              <p className="text-[12px]" style={{ color: 'var(--text-2)' }}>
                Java 路径可在「启动设置」中修改。
              </p>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
