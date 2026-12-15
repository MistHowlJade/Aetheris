// Aetheris 本地服务 API 客户端（与 mc_launcher/api.py 真实路由对齐）。
// base 同源；token 从 URL ?token= 读取并存 sessionStorage，请求头 X-Aetheris-Token。
// 失败抛 ApiError（后端中文 message）由页面降级展示，不白屏。

export class ApiError extends Error {
  code: string;
  status: number;
  /** 后端错误响应里的附加字段（如外置登录多角色的 profiles） */
  data: Record<string, unknown>;
  constructor(
    message: string,
    code = 'error',
    status = 0,
    data: Record<string, unknown> = {},
  ) {
    super(message);
    this.code = code;
    this.status = status;
    this.data = data;
  }
}

const TOKEN_KEY = 'aetheris-token';

export function initToken(): string | null {
  try {
    const url = new URL(window.location.href);
    const fromUrl = url.searchParams.get('token');
    if (fromUrl) {
      sessionStorage.setItem(TOKEN_KEY, fromUrl);
      url.searchParams.delete('token');
      window.history.replaceState(null, '', url.toString());
      return fromUrl;
    }
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function getToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

type Json = Record<string, unknown>;

async function request<T = unknown>(
  path: string,
  init: { method?: string; body?: unknown } = {},
): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  const token = getToken();
  if (token) headers['X-Aetheris-Token'] = token;
  let body: string | undefined;
  if (init.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(init.body);
  }
  let res: Response;
  try {
    res = await fetch(path, { method: init.method ?? 'GET', headers, body });
  } catch {
    throw new ApiError('无法连接本地服务，请确认启动器后台正在运行。', 'network');
  }
  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      if (!res.ok) throw new ApiError(`请求失败（HTTP ${res.status}）`, 'http', res.status);
      return text as T;
    }
  }
  if (!res.ok) {
    const err = (data as Json | null)?.error as Json | undefined;
    const message =
      (typeof err?.message === 'string' && err.message) ||
      (typeof (data as Json | null)?.message === 'string' &&
        ((data as Json).message as string)) ||
      `请求失败（HTTP ${res.status}）`;
    const code = typeof err?.code === 'string' ? err.code : 'http';
    throw new ApiError(message, code, res.status, isRow(data) ? data : {});
  }
  return data as T;
}

export const api = {
  get: <T = unknown>(path: string) => request<T>(path),
  post: <T = unknown>(path: string, body?: unknown) =>
    request<T>(path, { method: 'POST', body: body ?? {} }),
  put: <T = unknown>(path: string, body: unknown) =>
    request<T>(path, { method: 'PUT', body }),
  delete: <T = unknown>(path: string) => request<T>(path, { method: 'DELETE' }),
};

/** <img>/<a> 直接导航无法带请求头：静态/截图文件允许 ?token=（后端仅放行这两类）。 */
export function withToken(path: string): string {
  const token = getToken();
  if (!token) return path;
  return `${path}${path.includes('?') ? '&' : '?'}token=${encodeURIComponent(token)}`;
}

// ——— 归一化工具（按 api.py 真实响应字段取数，缺字段时降级为空） ———

export type Row = Record<string, unknown>;

/** 把数组 / {items:[]} / {versions:[]} 等形态统一成 Row[] */
export function asList(data: unknown, ...keys: string[]): Row[] {
  if (Array.isArray(data)) return data.filter(isRow);
  if (isRow(data)) {
    for (const k of [...keys, 'items', 'data', 'results', 'list']) {
      const v = data[k];
      if (Array.isArray(v)) return v.filter(isRow);
    }
  }
  return [];
}

export function isRow(v: unknown): v is Row {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

export function asRow(data: unknown): Row {
  return isRow(data) ? data : {};
}

/** 按候选键取字符串 */
export function s(row: Row | undefined | null, ...keys: string[]): string {
  if (!row) return '';
  for (const k of keys) {
    const v = row[k];
    if (typeof v === 'string' && v) return v;
    if (typeof v === 'number') return String(v);
  }
  return '';
}

export function n(row: Row | undefined | null, ...keys: string[]): number | null {
  if (!row) return null;
  for (const k of keys) {
    const v = row[k];
    if (typeof v === 'number' && Number.isFinite(v)) return v;
    if (typeof v === 'string' && v.trim() !== '' && Number.isFinite(Number(v)))
      return Number(v);
  }
  return null;
}

export function b(row: Row | undefined | null, ...keys: string[]): boolean {
  if (!row) return false;
  for (const k of keys) {
    const v = row[k];
    if (typeof v === 'boolean') return v;
    if (v === 'true') return true;
    if (v === 'false') return false;
  }
  return false;
}

/** 字节数 → 可读大小 */
export function fmtBytes(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes)) return '—';
  if (bytes < 1024) return `${bytes} B`;
  const units = ['KB', 'MB', 'GB', 'TB'];
  let v = bytes / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v >= 100 ? v.toFixed(0) : v.toFixed(1)} ${units[i]}`;
}

/** 时间戳/ISO → 本地可读 */
export function fmtTime(v: unknown): string {
  if (v == null || v === '') return '—';
  const d =
    typeof v === 'number'
      ? new Date(v < 1e12 ? v * 1000 : v)
      : new Date(String(v));
  if (Number.isNaN(d.getTime())) return String(v);
  return d.toLocaleString('zh-CN', {
    year: 'numeric',
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function errMsg(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e instanceof Error) return e.message;
  return '操作失败，请重试。';
}
