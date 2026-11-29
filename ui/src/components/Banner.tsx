import type { ReactNode } from 'react';

export type BannerTone = 'info' | 'success' | 'warning' | 'error';

const TONES: Record<BannerTone, string> = {
  info: 'border-border border-l-4 border-l-field-cobalt bg-surface-muted text-ink',
  success: 'border-success/25 border-l-4 border-l-success bg-success-bg text-success-ink',
  warning: 'border-warning/25 border-l-4 border-l-warning bg-warning-bg text-warning-ink',
  error: 'border-danger/25 border-l-4 border-l-danger bg-danger-bg text-danger-ink',
};

function BannerIcon({ tone }: { tone: BannerTone }) {
  if (tone === 'success') {
    return (
      <svg className="mt-0.5 h-4 w-4 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
        <circle cx="8" cy="8" r="6.5" stroke="currentColor" strokeWidth="1.5" />
        <path
          d="M5.2 8.2L7.1 10.1L10.8 6.2"
          stroke="currentColor"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    );
  }
  if (tone === 'warning') {
    return (
      <svg className="mt-0.5 h-4 w-4 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
        <path
          d="M8 2.2L14 13H2L8 2.2Z"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinejoin="round"
        />
        <line x1="8" y1="6.3" x2="8" y2="9.3" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
        <circle cx="8" cy="11.2" r="0.8" fill="currentColor" />
      </svg>
    );
  }
  if (tone === 'error') {
    return (
      <svg className="mt-0.5 h-4 w-4 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
        <path d="M8 1.8L14.2 8L8 14.2L1.8 8L8 1.8Z" stroke="currentColor" strokeWidth="1.5" />
        <line x1="8" y1="5" x2="8" y2="8.7" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
        <circle cx="8" cy="10.9" r="0.8" fill="currentColor" />
      </svg>
    );
  }
  return (
    <svg className="mt-0.5 h-4 w-4 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <circle cx="8" cy="8" r="6.5" stroke="currentColor" strokeWidth="1.5" />
      <line x1="8" y1="7" x2="8" y2="11" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
      <circle cx="8" cy="4.8" r="0.85" fill="currentColor" />
    </svg>
  );
}

/** Flat Field Passport status banner. */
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
      className={`flex items-start justify-between gap-3 rounded-[var(--radius-md)] border p-3.5 text-[14px] ${TONES[tone]}`}
    >
      <div className="flex min-w-0 flex-1 items-start gap-2.5">
        <BannerIcon tone={tone} />
        <div className="min-w-0 flex-1">{children}</div>
      </div>
      {action ? <div className="shrink-0">{action}</div> : null}
    </div>
  );
}
