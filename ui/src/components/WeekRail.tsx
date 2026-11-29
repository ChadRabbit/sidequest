import type { BlockStatus, HomeSummary } from '../api/types';
import { formatDay } from '../lib/labels';
import { WaypointSeal } from './brand/WaypointSeal';

export interface WeekRailNode {
  id: string;
  title: string;
  status: BlockStatus;
  minutes?: number;
}

export interface WeekRailProps {
  home: HomeSummary;
  nodes?: WeekRailNode[];
  activeBlockId?: string | null;
  justPassedId?: string | null;
  onSelectUpNext?: (blockId: string) => void;
}

export function WeekRail({
  home,
  nodes,
  activeBlockId,
  justPassedId,
  onSelectUpNext,
}: WeekRailProps) {
  const { week } = home;

  // Build ordered trail nodes from explicit sprint blocks, or synthesize from HomeSummary
  const resolvedNodes: WeekRailNode[] = (() => {
    if (nodes && nodes.length > 0) return nodes;
    if (!week) return [];
    const list: WeekRailNode[] = [];
    for (let i = 0; i < week.blocks_done; i += 1) {
      list.push({
        id: `done-${i}`,
        title: `Completed block ${i + 1}`,
        status: 'passed',
      });
    }
    for (const item of home.up_next ?? []) {
      if (list.length >= Math.max(week.blocks_total, list.length + 1)) break;
      list.push({
        id: item.block_id,
        title: item.title,
        status: 'todo',
        minutes: item.minutes,
      });
    }
    while (list.length < week.blocks_total) {
      const idx = list.length + 1;
      list.push({
        id: `upcoming-${idx}`,
        title: `Block ${idx}`,
        status: 'todo',
      });
    }
    return list;
  })();

  if (!week && resolvedNodes.length === 0) {
    return null;
  }

  return (
    <div className="space-y-4 border-t border-field-ochre-line/60 pt-5">
      {resolvedNodes.length > 0 && (
        <div
          aria-label="Weekly lesson trail"
          className="flex flex-col gap-2.5 min-[480px]:flex-row min-[480px]:items-start min-[480px]:gap-0 min-[480px]:overflow-x-auto min-[480px]:pb-1 min-[480px]:snap-x"
        >
          {resolvedNodes.map((node, idx) => {
            const isDone = node.status === 'passed';
            const isCurrent =
              !isDone &&
              (activeBlockId ? node.id === activeBlockId : idx === resolvedNodes.findIndex((n) => n.status !== 'passed'));
            const sealState: 'done' | 'active' | 'upcoming' = isDone
              ? 'done'
              : isCurrent
                ? 'active'
                : 'upcoming';
            const canSelect =
              Boolean(onSelectUpNext) &&
              !node.id.startsWith('done-') &&
              !node.id.startsWith('upcoming-');
            const isLast = idx === resolvedNodes.length - 1;

            return (
              <div
                key={node.id}
                className="flex items-start min-[480px]:flex-1 min-[480px]:min-w-[140px]"
              >
                <button
                  type="button"
                  disabled={!canSelect}
                  onClick={() => canSelect && onSelectUpNext?.(node.id)}
                  className={`group flex w-full min-[480px]:w-auto min-[480px]:max-w-[168px] snap-start items-start gap-2.5 rounded-[var(--radius-md)] px-2 py-1.5 text-left transition-colors ${
                    canSelect
                      ? 'cursor-pointer hover:bg-[#161A18]/10'
                      : 'cursor-default'
                  } ${isCurrent ? 'bg-[#161A18]/10' : ''}`}
                >
                  <WaypointSeal
                    state={sealState}
                    index={sealState === 'upcoming' ? idx + 1 : undefined}
                    size={28}
                    pulse={isDone && justPassedId === node.id}
                    className="mt-0.5"
                  />
                  <span className="min-w-0 flex-1">
                    <span
                      className={`block text-[13px] leading-snug text-on-ochre ${
                        isCurrent ? 'font-semibold' : 'font-medium'
                      }`}
                    >
                      {node.title}
                    </span>
                    {node.minutes !== undefined && (
                      <span className="num-ui mt-0.5 block text-[11px] text-on-ochre-muted">
                        ~{Math.max(1, Math.round(node.minutes))} min
                      </span>
                    )}
                  </span>
                </button>

                {!isLast && (
                  <svg
                    className="mx-1 mt-3 hidden h-6 min-w-[16px] flex-1 min-[480px]:block"
                    aria-hidden="true"
                  >
                    <line
                      x1="0"
                      y1="12"
                      x2="100%"
                      y2="12"
                      stroke="#161A18"
                      strokeWidth="2"
                      strokeLinecap="round"
                      vectorEffect="non-scaling-stroke"
                      strokeDasharray={isDone ? undefined : '4 4'}
                    />
                  </svg>
                )}
              </div>
            );
          })}
        </div>
      )}

      {week && (
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-1.5 text-[13px] text-on-ochre-muted">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <span className="font-medium text-on-ochre">
              Week {week.sprint_index} of {week.sprint_count} · {formatDay(week.start)} –{' '}
              {formatDay(week.end)}
            </span>
            <span className="num-ui">
              {Math.round(week.minutes_done)} / {Math.round(week.minutes_planned)} min logged
            </span>
            {home.streak_days > 0 && (
              <span className="num-ui font-semibold text-on-ochre">
                {home.streak_days}-day streak
              </span>
            )}
          </div>

          {week.next_boundary && (
            <span>
              Plan locked this week · Updates start {formatDay(week.next_boundary)}
            </span>
          )}
        </div>
      )}
    </div>
  );
}
