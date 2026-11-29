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
  const isFull = rounded >= 100;

  const displaySkills = missingSkills.slice(0, 3);
  const remainingCount = missingSkills.length - 3;
  const missingText =
    remainingCount > 0
      ? `${displaySkills.join(', ')} +${remainingCount} more`
      : displaySkills.join(', ');

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-baseline gap-2">
        <span className="font-serif text-[32px] leading-tight tabular text-ink">
          {rounded}%
        </span>
        <span className="text-[13px] text-ink-muted">of must-haves proven</span>
      </div>

      <div className="w-full h-1 bg-raised rounded-[4px] overflow-hidden">
        <div
          className={`h-full fill-bar rounded-[4px] ${isFull ? 'bg-success' : 'bg-accent'}`}
          style={{ width: `${Math.round(ratio * 100)}%` }}
        />
      </div>

      <div className="text-[13px] text-ink-muted tabular">
        {provenCount} of {totalMust} must-haves proven
      </div>

      {missingSkills.length > 0 && (
        <div className="text-[13px] text-ink-secondary">
          Still to prove: {missingText}
        </div>
      )}
    </div>
  );
}
