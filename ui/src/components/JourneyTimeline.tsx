import { formatDay } from '../lib/labels';

export interface JourneyModule {
  id: string;
  title: string;
  hours: number;
  hoursEstimated: boolean;
  must: boolean;
  status: string;
  skills: string[];
  url?: string;
  host?: string;
  passed?: boolean;
  examPrep?: boolean;
  error?: string;
  unreadable?: boolean;
}

export interface JourneyWeek {
  index: number;
  start: string;
  end: string;
  isCurrent: boolean;
  isPast: boolean;
  blocksDone: number;
  blocksTotal: number;
  modules: JourneyModule[];
}

export interface JourneyTimelineProps {
  weeks: JourneyWeek[];
  onTestOut?: (moduleId: string) => void;
  onAddResource?: (moduleId: string) => void;
}

function friendlyStatus(status: string): string {
  switch (status.toLowerCase()) {
    case 'outline':
      return 'Scheduled';
    case 'generating':
      return 'Preparing';
    case 'ready':
      return 'Ready';
    case 'error':
      return 'Needs a resource';
    default:
      if (!status) return '';
      return status.charAt(0).toUpperCase() + status.slice(1);
  }
}

function ModuleRow({
  module,
  onTestOut,
  onAddResource,
}: {
  module: JourneyModule;
  onTestOut?: (moduleId: string) => void;
  onAddResource?: (moduleId: string) => void;
}) {
  const skillsList = module.skills || [];
  const displaySkills = skillsList.slice(0, 3);
  const remainingCount = skillsList.length - 3;
  const skillsText =
    remainingCount > 0
      ? `${displaySkills.join(', ')} +${remainingCount}`
      : displaySkills.join(', ');

  return (
    <div className="flex flex-col gap-1 py-3 border-b border-line/60 last:border-b-0">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 min-w-0">
          {module.must && (
            <span
              className="w-1.5 h-1.5 bg-accent shrink-0 rounded-[1px]"
              aria-hidden="true"
            />
          )}
          <span
            className={`text-[14px] break-words ${
              module.must ? 'text-ink font-medium' : 'text-ink-secondary font-normal'
            }`}
          >
            {module.title}
          </span>
        </div>
        <div className="flex items-center gap-3 shrink-0">
          {onTestOut && !module.passed && (
            <button
              type="button"
              onClick={() => onTestOut(module.id)}
              className="text-[13px] text-ink-muted hover:text-ink transition-colors"
            >
              Test out
            </button>
          )}
          <span className="text-[13px] text-ink-muted tabular">
            {module.hoursEstimated ? '~' : ''}
            {module.hours}h
          </span>
        </div>
      </div>
      <div className="text-[12px] text-ink-muted flex flex-wrap items-center gap-x-2">
        <span className={module.passed ? 'text-success font-medium' : ''}>
          {module.passed ? 'Passed' : friendlyStatus(module.status)}
        </span>
        {skillsText && (
          <>
            <span>·</span>
            <span>{skillsText}</span>
          </>
        )}
        {module.url && (
          <>
            <span>·</span>
            <a
              href={module.url}
              target="_blank"
              rel="noopener noreferrer"
              className="text-ink-muted hover:text-ink hover:underline"
            >
              Open {module.host || 'resource'} ↗
            </a>
          </>
        )}
        {module.unreadable && (
          <>
            <span>·</span>
            <span>Self-check (source not readable)</span>
          </>
        )}
        {module.examPrep && (
          <>
            <span>·</span>
            <span>Exam prep: external sit</span>
          </>
        )}
      </div>
      {module.error && (
        <div className="mt-1 rounded-[8px] border-l-2 border-warn bg-warn-soft p-3 text-[13px] text-warn">
          <span>No good free resource found.</span>
          {onAddResource && (
            <button
              type="button"
              onClick={() => onAddResource(module.id)}
              className="ml-2 font-medium underline underline-offset-2"
            >
              Add your own
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export function JourneyTimeline({ weeks, onTestOut, onAddResource }: JourneyTimelineProps) {
  return (
    <div className="flex flex-col gap-4">
      {weeks.map((week) => {
        const totalHours = Math.round(week.modules.reduce((sum, m) => sum + m.hours, 0) * 10) / 10;

        if (week.isCurrent) {
          return (
            <div
              key={week.index}
              className="bg-surface border border-line rounded-[12px] p-5 rule-active flex flex-col gap-4"
            >
              <div className="flex flex-col sm:flex-row sm:items-baseline justify-between gap-1 border-b border-line pb-3">
                <div className="flex items-baseline gap-3">
                  <h3 className="font-serif text-[20px] leading-tight text-ink font-normal">
                    Week {week.index}
                  </h3>
                  <span className="text-[13px] text-ink-muted">
                    {formatDay(week.start)} – {formatDay(week.end)}
                  </span>
                </div>
                <div className="text-[13px] text-ink-muted tabular">
                  {week.blocksDone} of {week.blocksTotal} blocks done
                </div>
              </div>
              <div className="flex flex-col">
                {week.modules.map((m) => (
                  <ModuleRow key={m.id} module={m} onTestOut={onTestOut} onAddResource={onAddResource} />
                ))}
              </div>
            </div>
          );
        }

        return (
          <details
            key={week.index}
            className="group py-2 border-b border-line last:border-b-0"
          >
            <summary className="cursor-pointer list-none flex items-center justify-between gap-4 py-1 text-[14px]">
              <div className="flex items-center gap-3 min-w-0">
                <span className={week.isPast ? 'text-ink-muted' : 'text-ink-secondary'}>
                  Week {week.index}
                </span>
                <span className="text-[13px] text-ink-muted truncate">
                  {formatDay(week.start)} – {formatDay(week.end)}
                </span>
              </div>
              <div className="flex items-center gap-3 shrink-0 text-[13px] text-ink-muted tabular">
                <span>
                  {week.modules.length} modules · {totalHours}h
                </span>
                {week.isPast && (
                  <span className="text-success font-medium">
                    {week.blocksDone}/{week.blocksTotal} done
                  </span>
                )}
              </div>
            </summary>
            <div className="pt-2 pl-3 flex flex-col">
              {week.modules.map((m) => (
                <ModuleRow key={m.id} module={m} onTestOut={onTestOut} onAddResource={onAddResource} />
              ))}
            </div>
          </details>
        );
      })}
    </div>
  );
}
