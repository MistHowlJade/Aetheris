import type { ReactNode } from 'react';
import { motion } from 'framer-motion';
import { AlertCircle, Inbox, Loader2, RefreshCw, X } from 'lucide-react';
import { useTasks } from '../hooks';

/** v0.26 动效：≤180ms ease-out，无弹簧、无 stagger（DESIGN.md §14） */
export const ease = { duration: 0.16, ease: 'easeOut' } as const;
/** 旧名别名（页面逐步迁移中） */
export const spring = ease;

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
    <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-[20px] font-semibold leading-tight">{title}</h1>
        {desc && (
          <p className="mt-0.5 text-[12.5px]" style={{ color: 'var(--text-2)' }}>
            {desc}
          </p>
        )}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

/** 实色面板：边框分层，无阴影，圆角 8 */
export function Card({
  children,
  className = '',
  strong = false,
}: {
  children: ReactNode;
  className?: string;
  strong?: boolean;
}) {
  void strong;
  return <section className={`panel p-4 ${className}`}>{children}</section>;
}

export function CardTitle({
  children,
  action,
}: {
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="mb-2 flex items-center justify-between gap-2">
      <h2 className="text-[14px] font-semibold">{children}</h2>
      {action}
    </div>
  );
}

export function SkeletonRows({ rows = 4 }: { rows?: number }) {
  return (
    <div className="panel list-rows" aria-label="加载中">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="flex items-center gap-3 px-3.5 py-3">
          <div className="skeleton h-8 w-8 flex-none" />
          <div className="flex-1">
            <div className="skeleton h-3.5 w-2/5" />
            <div className="skeleton mt-2 h-3 w-3/5" />
          </div>
          <div className="skeleton h-6 w-14" />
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
    <div className="panel flex flex-col items-center gap-1.5 px-6 py-10 text-center">
      <AlertCircle size={22} style={{ color: 'var(--danger)' }} />
      <p className="max-w-md text-[13.5px] font-medium">{message}</p>
      <p className="text-[12px]" style={{ color: 'var(--text-2)' }}>
        这是后端返回的真实原因。处理后重试，或先去其他页面。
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
    <div className="panel flex flex-col items-center gap-1.5 px-6 py-8 text-center">
      <Inbox size={22} style={{ color: 'var(--text-3)' }} />
      <p className="text-[13.5px] font-medium">{title}</p>
      {desc && (
        <p className="max-w-md text-[12px]" style={{ color: 'var(--text-2)' }}>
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
        animate={{ x: on ? 16 : 0 }}
        transition={ease}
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
      ? 'var(--accent-text)'
      : tone === 'success'
        ? 'var(--success)'
        : tone === 'warning'
          ? 'var(--warning)'
          : tone === 'danger'
            ? 'var(--danger)'
            : 'var(--text-2)';
  return (
    <span
      className="inline-flex flex-none items-center gap-1 px-1.5 py-px text-[11px] font-medium"
      style={{
        color,
        background: tone === 'accent' ? 'var(--accent-soft)' : 'var(--surface-2)',
        border: '1px solid var(--border)',
        borderRadius: 4,
      }}
    >
      {children}
    </span>
  );
}

export function ProgressBar({ percent }: { percent: number | null }) {
  return (
    <div
      className="h-1 w-full overflow-hidden"
      style={{ background: 'var(--track)', borderRadius: 2 }}
      role="progressbar"
      aria-valuenow={percent == null ? undefined : Math.round(percent)}
    >
      {percent == null ? (
        <motion.div
          className="h-full w-1/3"
          style={{ background: 'var(--accent)', borderRadius: 2 }}
          animate={{ x: ['-100%', '320%'] }}
          transition={{ duration: 1.4, repeat: Infinity, ease: 'easeInOut' }}
        />
      ) : (
        <div
          className="h-full"
          style={{
            background: 'var(--accent)',
            borderRadius: 2,
            width: `${Math.min(100, Math.max(0, percent))}%`,
            transition: 'width 0.16s ease-out',
          }}
        />
      )}
    </div>
  );
}

/** SSE 任务进度列表（状态栏面板与页面共用） */
export function TaskList({ compact = false }: { compact?: boolean }) {
  const { tasks, cancel, dismiss } = useTasks();
  if (tasks.length === 0) return null;
  return (
    <div className="panel list-rows">
      {tasks.map((t) => (
        <div key={t.id} className="px-3.5 py-2.5">
          <div className="flex items-center gap-2">
            {t.status === 'running' && (
              <Loader2 size={14} className="spin flex-none" style={{ color: 'var(--accent-text)' }} />
            )}
            <span className="min-w-0 flex-1 truncate text-[13px] font-medium">
              {t.label}
            </span>
            <span
              className="tnum text-[12px]"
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
                className="btn btn-sm !px-1.5"
                aria-label="关闭"
                onClick={() => dismiss(t.id)}
              >
                <X size={13} />
              </button>
            )}
          </div>
          {!compact && t.detail && (
            <p className="mt-0.5 truncate text-[12px]" style={{ color: 'var(--text-2)' }}>
              {t.detail}
            </p>
          )}
          <div className="mt-1.5">
            <ProgressBar percent={t.status === 'running' ? t.percent : t.status === 'done' ? 100 : 0} />
          </div>
        </div>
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
    <label className="flex flex-col gap-1">
      <span className="text-[12.5px] font-medium">{label}</span>
      {children}
      {hint && (
        <span className="text-[11.5px]" style={{ color: 'var(--text-2)' }}>
          {hint}
        </span>
      )}
    </label>
  );
}

/** 列表行：一行一个对象，元信息在副标题，操作靠右 */
export function RowItem({
  icon,
  title,
  sub,
  right,
  onClick,
  selected,
}: {
  icon?: ReactNode;
  title: ReactNode;
  sub?: ReactNode;
  right?: ReactNode;
  onClick?: () => void;
  selected?: boolean;
}) {
  const Tag = onClick ? 'button' : 'div';
  return (
    <Tag
      {...(onClick ? { onClick, type: 'button' as const } : {})}
      className="flex w-full items-center gap-3 px-3.5 py-2.5 text-left"
      style={{
        background: selected ? 'var(--accent-soft)' : undefined,
        cursor: onClick ? 'pointer' : undefined,
      }}
      onMouseEnter={
        onClick
          ? (e) => {
              if (!selected) e.currentTarget.style.background = 'var(--hover)';
            }
          : undefined
      }
      onMouseLeave={
        onClick
          ? (e) => {
              e.currentTarget.style.background = selected
                ? 'var(--accent-soft)'
                : '';
            }
          : undefined
      }
    >
      {icon && (
        <div
          className="flex h-8 w-8 flex-none items-center justify-center"
          style={{
            background: 'var(--surface-2)',
            border: '1px solid var(--border)',
            borderRadius: 6,
            color: 'var(--text-2)',
          }}
        >
          {icon}
        </div>
      )}
      <div className="min-w-0 flex-1">
        <div className="truncate text-[13px] font-medium">{title}</div>
        {sub && (
          <div className="mt-px truncate text-[12px]" style={{ color: 'var(--text-2)' }}>
            {sub}
          </div>
        )}
      </div>
      {right && <div className="flex flex-none items-center gap-2">{right}</div>}
    </Tag>
  );
}
