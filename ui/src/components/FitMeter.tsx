export interface FitMeterProps {
  fitPercent: number;
  provenCount: number;
  totalMust: number;
  missingSkills: string[];
}

export function FitMeter({
  fitPercent,
  provenCount,
  totalMust,
  missingSkills,
}: FitMeterProps) {
  const rounded = Math.round(fitPercent);
  const ratio = Math.min(1, Math.max(0, fitPercent / 100));

  const tier =
    rounded >= 75
      ? {
          bandClass: 'bg-field-pine text-on-pine',
          label: 'Strong fit',
          trackClass: 'bg-[#1E5446]',
          barClass: 'bg-[#F2C14E]',
          mutedClass: 'text-on-pine-muted',
        }
      : rounded >= 45
        ? {
            bandClass: 'bg-field-ochre text-on-ochre',
            label: 'Building fit',
            trackClass: 'bg-[#D4A12D]',
            barClass: 'bg-[#123A30]',
            mutedClass: 'text-on-ochre-muted',
          }
        : {
            bandClass: 'bg-accent text-on-accent',
            label: 'Early gap',
            trackClass: 'bg-black/25',
            barClass: 'bg-on-accent',
            mutedClass: 'text-on-accent',
          };

  const displaySkills = missingSkills.slice(0, 3);
  const remainingCount = missingSkills.length - 3;
  const missingText =
    remainingCount > 0
      ? `${displaySkills.join(', ')} +${remainingCount} more`
      : displaySkills.join(', ');

  return (
    <div className="flex flex-col">
      {/* Bold full-width flat colour field band */}
      <div
        className={`flex min-h-[44px] flex-wrap items-center justify-between gap-3 px-5 py-2.5 ${tier.bandClass}`}
      >
        <div className="flex items-center gap-2.5">
          <span className="text-[14px] font-semibold">{tier.label}</span>
          <span className={`num-ui text-[13px] ${tier.mutedClass}`}>
            {provenCount}/{totalMust} must-haves proven
          </span>
        </div>

        <div className="flex items-center gap-3">
          <div
            aria-hidden="true"
            className={`h-2 w-24 overflow-hidden rounded-[var(--radius-pill)] sm:w-28 ${tier.trackClass}`}
          >
            <div
              className={`fill-bar h-full rounded-[var(--radius-pill)] ${tier.barClass}`}
              style={{ width: `${Math.round(ratio * 100)}%` }}
            />
          </div>
          <span className="num-ui text-[18px] leading-none">{rounded}%</span>
        </div>
      </div>

      {missingSkills.length > 0 && (
        <div className="border-b border-border bg-surface-muted px-5 py-2 text-[13px] text-ink-muted">
          Still to prove: <span className="font-medium text-ink">{missingText}</span>
        </div>
      )}
    </div>
  );
}
