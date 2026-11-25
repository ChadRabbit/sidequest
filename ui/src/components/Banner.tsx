import type { ReactNode } from 'react';

export type BannerTone = 'info' | 'success' | 'warning' | 'error';

const TONES: Record<BannerTone, string> = {
  info: 'border-[#cfe0ef] bg-[#eef5fb] text-[#1e4466]',
  success: 'border-[#cce4d6] bg-[#e7f3ec] text-[#1f5e3b]',
  warning: 'border-[#f0dfb8] bg-[#fbf3e1] text-[#7a5410]',
  error: 'border-[#f2ccc9] bg-[#fbeae9] text-[#991b1b]',
};

/** The only status banner. Use instead of hand-written colored divs. */
export function Banner({ tone = 'info', children, action }: { tone?: BannerTone; children: ReactNode; action?: ReactNode }) {
  return (
    <div role={tone === 'error' ? 'alert' : 'status'} className={`flex items-start justify-between gap-3 rounded-lg border px-4 py-3 text-sm ${TONES[tone]}`}>
      <div className="min-w-0 flex-1">{children}</div>
      {action ? <div className="shrink-0">{action}</div> : null}
    </div>
  );
}
