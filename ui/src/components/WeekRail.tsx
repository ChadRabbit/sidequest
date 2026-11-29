import type { HomeSummary } from '../api/types';
import { formatDay } from '../lib/labels';

export interface WeekRailProps {
  home: HomeSummary;
  onSelectUpNext?: (blockId: string) => void;
}

export function WeekRail({ home, onSelectUpNext }: WeekRailProps) {
  const { week, must_proven, must_total } = home;
  const mustRatio = must_total > 0 ? Math.min(1, Math.max(0, must_proven / must_total)) : 0;

  if (!week) {
    return (
      <div className="bg-raised rounded-[12px] p-5 flex flex-col gap-5">
        <div className="flex flex-col gap-1.5">
          <div className="font-serif text-[32px] leading-tight tabular text-ink">
            {must_proven}/{must_total}
          </div>
          <div className="text-[13px] text-ink-muted">must-haves proven</div>
          <div className="w-full h-1 bg-line rounded-[4px] overflow-hidden mt-1">
            <div
              className={`h-full fill-bar rounded-[4px] ${mustRatio >= 1 ? 'bg-success' : 'bg-accent'}`}
              style={{ width: `${Math.round(mustRatio * 100)}%` }}
            />
          </div>
        </div>
      </div>
    );
  }

  const minutesRatio =
    week.minutes_planned > 0
      ? Math.min(1, Math.max(0, week.minutes_done / week.minutes_planned))
      : 0;

  return (
    <div className="bg-raised rounded-[12px] p-5 flex flex-col gap-5">
      <div className="flex flex-col gap-1">
        <div className="text-[14px] font-medium text-ink-secondary">
          Week {week.sprint_index} of {week.sprint_count}
        </div>
        <div className="text-[13px] text-ink-muted">
          {formatDay(week.start)} – {formatDay(week.end)}
        </div>
      </div>

      <div className="flex flex-col gap-1.5">
        <div className="text-[16px] font-semibold tabular text-ink">
          {must_proven}/{must_total}
        </div>
        <div className="text-[13px] text-ink-muted">must-haves proven</div>
        <div className="w-full h-1 bg-line rounded-[4px] overflow-hidden mt-1">
          <div
            className={`h-full fill-bar rounded-[4px] ${mustRatio >= 1 ? 'bg-success' : 'bg-accent'}`}
            style={{ width: `${Math.round(mustRatio * 100)}%` }}
          />
        </div>
      </div>

      <div className="flex flex-col gap-1.5">
        <div className="font-serif text-[32px] leading-tight tabular text-ink">
          {week.minutes_done}
        </div>
        <div className="text-[13px] text-ink-muted">
          of {week.minutes_planned} min this week
        </div>
        <div className="w-full h-1 bg-line rounded-[4px] overflow-hidden mt-1">
          <div
            className={`h-full fill-bar rounded-[4px] ${minutesRatio >= 1 ? 'bg-success' : 'bg-accent'}`}
            style={{ width: `${Math.round(minutesRatio * 100)}%` }}
          />
        </div>
      </div>

      <div className="text-[13px] text-ink-muted tabular">
        {week.blocks_done} of {week.blocks_total} blocks done
        {home.streak_days > 0 && ` · ${home.streak_days}-day streak`}
      </div>

      {home.preparing > 0 && (
        <div className="text-[13px] text-ink-muted tabular">
          Preparing {home.preparing} more blocks
        </div>
      )}

      {home.up_next && home.up_next.length > 0 && (
        <div className="flex flex-col gap-2">
          <div className="text-[13px] font-medium text-ink-secondary">Up next</div>
          <div className="flex flex-col gap-1">
            {home.up_next.map((item) => (
              <button
                key={item.block_id}
                type="button"
                onClick={() => onSelectUpNext?.(item.block_id)}
                className="w-full text-left p-2 rounded-[8px] hover:bg-surface/80 transition-colors flex items-center justify-between gap-3"
              >
                <div className="flex flex-col min-w-0">
                  <span className="text-[14px] text-ink truncate">{item.title}</span>
                  <span className="text-[12px] text-ink-muted truncate">
                    {item.module_title}
                  </span>
                </div>
                <span className="text-[12px] text-ink-muted tabular shrink-0">
                  {item.minutes} min
                </span>
              </button>
            ))}
          </div>
        </div>
      )}

      {week.next_boundary && (
        <div className="text-[12px] text-ink-muted">
          This week's plan is fixed. Updates you accept start {formatDay(week.next_boundary)}.
        </div>
      )}
    </div>
  );
}
