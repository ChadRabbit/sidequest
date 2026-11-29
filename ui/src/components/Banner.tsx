import type { ReactNode } from 'react';

export type BannerTone = 'info' | 'success' | 'warning' | 'error';

const TONES: Record<BannerTone, string> = {
  info: 'border-l-2 border-accent bg-accent-soft text-ink',
  success: 'border-l-2 border-success bg-success-soft text-ink',
  warning: 'border-l-2 border-warn bg-warn-soft text-ink',
  error: 'border-l-2 border-danger bg-danger-soft text-ink',
};

/** The only status banner. Use instead of hand-written colored divs. */
export function Banner({
  tone = 'info',
  children,
  action,
}: {
  tone?: BannerTone;
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      className={`flex items-start justify-between gap-3 rounded-[8px] p-3 text-[14px] ${TONES[tone]}`}
    >
      <div className="min-w-0 flex-1">{children}</div>
      {action ? <div className="shrink-0">{action}</div> : null}
    </div>
  );
}
