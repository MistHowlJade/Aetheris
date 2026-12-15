import type { ReactNode } from 'react';
import { motion } from 'framer-motion';
import { AlertCircle, Inbox, Loader2, RefreshCw, X } from 'lucide-react';
import { useTasks } from '../hooks';

export const spring = { type: 'spring', stiffness: 380, damping: 32 } as const;

export function PageHeader({
  title,
  desc,
  actions,
}: {
  title: string;
  desc?: string;
  actions?: ReactNode;
}) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-[26px] font-bold leading-tight tracking-tight">
          {title}
        </h1>
        {desc && (
          <p className="mt-1 text-[13.5px]" style={{ color: 'var(--text-2)' }}>
            {desc}
          </p>
        )}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Card({
  children,
  className = '',
  strong = false,
}: {
  children: ReactNode;
  className?: string;
  strong?: boolean;
}) {
  return (
    <section
      className={`${strong ? 'glass-strong' : 'glass'} rounded-3xl p-5 ${className}`}
    >
      {children}
    </section>
  );
}

export function CardTitle({
  children,
  action,
}: {
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="mb-3 flex items-center justify-between gap-2">
      <h2 className="text-[15px] font-semibold">{children}</h2>
      {action}
    </div>
  );
}

export function SkeletonRows({ rows = 4 }: { rows?: number }) {
  return (
    <div className="flex flex-col gap-2" aria-label="加载中">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="glass-soft flex items-center gap-3 rounded-2xl p-3">
          <div className="skeleton h-9 w-9 flex-none rounded-xl" />
          <div className="flex-1">
            <div className="skeleton h-3.5 w-2/5" />
            <div className="skeleton mt-2 h-3 w-3/5" />
          </div>
          <div className="skeleton h-7 w-16 rounded-lg" />
        </div>
      ))}
    </div>
  );
}

export function ErrorState({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div className="glass-soft flex flex-col items-center gap-2 rounded-3xl px-6 py-10 text-center">
      <AlertCircle size={26} style={{ color: 'var(--danger)' }} />
      <p className="max-w-md text-[14px] font-medium">{message}</p>
      <p className="text-[12.5px]" style={{ color: 'var(--text-2)' }}>
        后台服务未响应或该功能尚未就绪，其他页面不受影响。
      </p>
      {onRetry && (
        <button className="btn mt-2" onClick={onRetry}>
          <RefreshCw size={14} /> 重试
        </button>
      )}
    </div>
  );
}

export function EmptyState({
  title,
  desc,
  action,
}: {
  title: string;
  desc?: string;
  action?: ReactNode;
}) {
  return (
    <div className="glass-soft flex flex-col items-center gap-2 rounded-3xl px-6 py-10 text-center">
      <Inbox size={26} style={{ color: 'var(--text-3)' }} />
      <p className="text-[14px] font-medium">{title}</p>
      {desc && (
        <p className="max-w-md text-[12.5px]" style={{ color: 'var(--text-2)' }}>
          {desc}
        </p>
      )}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function Switch({
  on,
  onChange,
  disabled,
  label,
}: {
  on: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
  label?: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      className="switch"
      data-on={on}
      disabled={disabled}
      onClick={() => onChange(!on)}
    >
      <motion.span
        className="switch-knob"
        animate={{ x: on ? 18 : 0 }}
        transition={spring}
      />
    </button>
  );
}

export function Badge({
  children,
  tone = 'neutral',
}: {
  children: ReactNode;
  tone?: 'neutral' | 'accent' | 'success' | 'warning' | 'danger';
}) {
  const color =
    tone === 'accent'
      ? 'var(--accent)'
      : tone === 'success'
        ? 'var(--success)'
        : tone === 'warning'
          ? 'var(--warning)'
          : tone === 'danger'
            ? 'var(--danger)'
            : 'var(--text-2)';
  return (
    <span
      className="inline-flex flex-none items-center gap-1 rounded-full px-2 py-0.5 text-[11.5px] font-medium"
      style={{
        color,
        background:
          tone === 'accent' ? 'var(--accent-soft)' : 'var(--control)',
        border: '1px solid var(--control-border)',
      }}
    >
      {children}
    </span>
  );
}

export function ProgressBar({ percent }: { percent: number | null }) {
  return (
    <div
      className="h-1.5 w-full overflow-hidden rounded-full"
      style={{ background: 'var(--track)' }}
      role="progressbar"
      aria-valuenow={percent == null ? undefined : Math.round(percent)}
    >
      {percent == null ? (
        <motion.div
          className="h-full w-1/3 rounded-full"
          style={{ background: 'var(--accent)' }}
          animate={{ x: ['-100%', '320%'] }}
          transition={{ duration: 1.4, repeat: Infinity, ease: 'easeInOut' }}
        />
      ) : (
        <motion.div
          className="h-full rounded-full"
          style={{ background: 'var(--accent)' }}
          animate={{ width: `${percent}%` }}
          transition={spring}
        />
      )}
    </div>
  );
}

/** SSE 任务进度列表（主页与下载页共用） */
export function TaskList({ compact = false }: { compact?: boolean }) {
  const { tasks, cancel, dismiss } = useTasks();
  if (tasks.length === 0) return null;
  return (
    <div className="flex flex-col gap-2">
      {tasks.map((t) => (
        <motion.div
          key={t.id}
          layout
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          transition={spring}
          className="glass-soft rounded-2xl px-4 py-3"
        >
          <div className="flex items-center gap-2">
            {t.status === 'running' && (
              <Loader2 size={14} className="spin flex-none" style={{ color: 'var(--accent)' }} />
            )}
            <span className="min-w-0 flex-1 truncate text-[13px] font-medium">
              {t.label}
            </span>
            <span
              className="tnum text-[12.5px]"
              style={{
                color:
                  t.status === 'error'
                    ? 'var(--danger)'
                    : t.status === 'done'
                      ? 'var(--success)'
                      : 'var(--text-2)',
              }}
            >
              {t.status === 'done'
                ? '完成'
                : t.status === 'error'
                  ? '失败'
                  : t.status === 'cancelled'
                    ? '已取消'
                    : t.percent != null
                      ? `${Math.round(t.percent)}%`
                      : '进行中'}
            </span>
            {t.status === 'running' ? (
              <button className="btn btn-sm" onClick={() => cancel(t.id)}>
                取消
              </button>
            ) : (
              <button
                className="btn btn-sm !px-2"
                aria-label="关闭"
                onClick={() => dismiss(t.id)}
              >
                <X size={13} />
              </button>
            )}
          </div>
          {!compact && t.detail && (
            <p
              className="mt-1 truncate text-[12px]"
              style={{ color: 'var(--text-2)' }}
            >
              {t.detail}
            </p>
          )}
          <div className="mt-2">
            <ProgressBar percent={t.status === 'running' ? t.percent : t.status === 'done' ? 100 : 0} />
          </div>
        </motion.div>
      ))}
    </div>
  );
}

export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-[13px] font-medium">{label}</span>
      {children}
      {hint && (
        <span className="text-[12px]" style={{ color: 'var(--text-2)' }}>
          {hint}
        </span>
      )}
    </label>
  );
}

export function RowItem({
  icon,
  title,
  sub,
  right,
}: {
  icon?: ReactNode;
  title: ReactNode;
  sub?: ReactNode;
  right?: ReactNode;
}) {
  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={spring}
      className="glass-soft flex items-center gap-3 rounded-2xl px-3.5 py-3"
    >
      {icon && (
        <div
          className="flex h-9 w-9 flex-none items-center justify-center rounded-xl"
          style={{ background: 'var(--control)', color: 'var(--text-2)' }}
        >
          {icon}
        </div>
      )}
      <div className="min-w-0 flex-1">
        <div className="truncate text-[13.5px] font-medium">{title}</div>
        {sub && (
          <div
            className="mt-0.5 truncate text-[12px]"
            style={{ color: 'var(--text-2)' }}
          >
            {sub}
          </div>
        )}
      </div>
      {right && <div className="flex flex-none items-center gap-2">{right}</div>}
    </motion.div>
  );
}
