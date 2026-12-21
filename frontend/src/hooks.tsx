import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { api, errMsg, getToken, isRow, n, s, type Row } from './api';

// ——— useApi：加载 / 错误 / 重试，页面不白屏 ———

export interface ApiState<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
  reload: () => void;
  setData: (v: T | null) => void;
}

export function useApi<T>(
  loader: () => Promise<T>,
  deps: unknown[] = [],
): ApiState<T> {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;

  useEffect(() => {
    let alive = true;
    setLoading(true);
    loaderRef
      .current()
      .then((v) => {
        if (!alive) return;
        setData(v);
        setError(null);
      })
      .catch((e) => {
        if (!alive) return;
        setError(errMsg(e));
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tick, ...deps]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data, loading, error, reload, setData };
}

// ——— Toast ———

interface Toast {
  id: number;
  text: string;
  kind: 'info' | 'error' | 'success';
}

const ToastCtx = createContext<(text: string, kind?: Toast['kind']) => void>(
  () => {},
);
export const useToast = () => useContext(ToastCtx);

// ——— SSE 任务进度 ———

export interface TaskProgress {
  id: string;
  label: string;
  /** 0–100，未知为 null（不确定进度） */
  percent: number | null;
  detail: string;
  status: 'running' | 'done' | 'error' | 'cancelled';
  updatedAt: number;
}

interface TasksCtxValue {
  tasks: TaskProgress[];
  connected: boolean;
  dismiss: (id: string) => void;
  cancel: (id: string) => Promise<void>;
}

const TasksCtx = createContext<TasksCtxValue>({
  tasks: [],
  connected: false,
  dismiss: () => {},
  cancel: async () => {},
});
export const useTasks = () => useContext(TasksCtx);

function normalizeTask(raw: unknown): TaskProgress | null {
  // api.py 任务形：{task_id, kind, label, status: running|done|error|cancelled,
  // progress:{done,total,percent,message}, result, error:{code,message}|null}
  if (!isRow(raw)) return null;
  const id = s(raw, 'task_id', 'id');
  if (!id) return null;
  const progress = isRow(raw.progress) ? (raw.progress as Row) : {};
  const error = isRow(raw.error) ? (raw.error as Row) : null;
  const statusRaw = s(raw, 'status').toLowerCase();
  const status: TaskProgress['status'] =
    statusRaw === 'done'
      ? 'done'
      : statusRaw === 'error'
        ? 'error'
        : statusRaw === 'cancelled'
          ? 'cancelled'
          : 'running';
  let percent = n(progress, 'percent');
  if (percent == null) {
    const done = n(progress, 'done');
    const total = n(progress, 'total');
    if (done != null && total != null && total > 0)
      percent = (done / total) * 100;
  }
  return {
    id,
    label: s(raw, 'label', 'kind') || '任务',
    percent:
      status === 'done'
        ? 100
        : percent == null
          ? null
          : Math.min(100, Math.max(0, percent)),
    detail:
      status === 'error' && error
        ? s(error, 'message')
        : s(progress, 'message'),
    status,
    updatedAt: Date.now(),
  };
}

export function AppProviders({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [tasks, setTasks] = useState<TaskProgress[]>([]);
  const [connected, setConnected] = useState(false);

  const toast = useCallback((text: string, kind: Toast['kind'] = 'info') => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-3), { id, text, kind }]);
    window.setTimeout(
      () => setToasts((t) => t.filter((x) => x.id !== id)),
      4200,
    );
  }, []);

  useEffect(() => {
    const token = getToken();
    const url = token
      ? `/api/events?token=${encodeURIComponent(token)}`
      : '/api/events';
    let es: EventSource | null = null;
    let closed = false;
    try {
      es = new EventSource(url);
    } catch {
      return;
    }
    // closed 守卫：StrictMode 下第一条连接的 onerror 可能晚于
    // 第二条的 onopen 到达，不能把已连接状态覆盖回未连接。
    es.onopen = () => {
      if (!closed) setConnected(true);
    };
    es.onerror = () => {
      if (!closed) setConnected(false);
    };
    const onEvent = (ev: MessageEvent) => {
      if (closed) return;
      let parsed: unknown;
      try {
        parsed = JSON.parse(ev.data);
      } catch {
        return;
      }
      const task = normalizeTask(parsed);
      if (!task) return;
      setTasks((prev) => {
        const rest = prev.filter((t) => t.id !== task.id);
        return [...rest, task].slice(-6);
      });
      if (task.status === 'done') {
        window.setTimeout(
          () =>
            setTasks((prev) =>
              prev.filter((t) => t.id !== task.id || t.status === 'running'),
            ),
          6000,
        );
      }
    };
    es.onmessage = onEvent;
    // api.py SSE 事件名只有 progress / done / error
    for (const name of ['progress', 'done', 'error']) {
      es.addEventListener(name, onEvent as EventListener);
    }
    return () => {
      closed = true;
      es?.close();
    };
  }, []);

  const dismiss = useCallback((id: string) => {
    setTasks((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const cancel = useCallback(
    async (id: string) => {
      try {
        await api.post(`/api/tasks/${encodeURIComponent(id)}/cancel`);
        setTasks((prev) =>
          prev.map((t) =>
            t.id === id ? { ...t, status: 'cancelled' as const } : t,
          ),
        );
        toast('已取消任务');
      } catch (e) {
        toast(errMsg(e), 'error');
      }
    },
    [toast],
  );

  return (
    <ToastCtx.Provider value={toast}>
      <TasksCtx.Provider value={{ tasks, connected, dismiss, cancel }}>
        {children}
        <div
          className="pointer-events-none fixed bottom-5 left-1/2 z-50 flex -translate-x-1/2 flex-col items-center gap-2"
          aria-live="polite"
        >
          {toasts.map((t) => (
            <div
              key={t.id}
              className="panel px-3.5 py-2 text-[13px] font-medium"
              style={{
                boxShadow: 'var(--overlay-shadow)',
                color:
                  t.kind === 'error'
                    ? 'var(--danger)'
                    : t.kind === 'success'
                      ? 'var(--success)'
                      : 'var(--text)',
              }}
            >
              {t.text}
            </div>
          ))}
        </div>
      </TasksCtx.Provider>
    </ToastCtx.Provider>
  );
}
