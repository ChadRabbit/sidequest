import { formatDay } from '../lib/labels';
import { ProofStamp as BrandProofStamp, type ProofTier } from './brand/ProofStamp';
import { WaypointSeal } from './brand/WaypointSeal';
import { Disclosure } from './Disclosure';
import { Tag } from './Tag';

export interface JourneyModule {
  id: string;
  title: string;
  hours: number;
  hoursEstimated: boolean;
  must: boolean;
  status: string;
  skills: string[];
  proofTier?: ProofTier;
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
  onOpenProofCard?: (module: JourneyModule) => void;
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
  onOpenProofCard,
}: {
  module: JourneyModule;
  onTestOut?: (moduleId: string) => void;
  onAddResource?: (moduleId: string) => void;
  onOpenProofCard?: (module: JourneyModule) => void;
}) {
  const skillsList = module.skills || [];
  const displaySkills = skillsList.slice(0, 3);
  const remainingCount = skillsList.length - 3;
  const skillsText =
    remainingCount > 0
      ? `${displaySkills.join(', ')} +${remainingCount}`
      : displaySkills.join(', ');

  const canShareProof =
    Boolean(onOpenProofCard) &&
    Boolean(module.passed) &&
    (module.proofTier === 'defended' ||
      module.proofTier === 'artifact-backed' ||
      !module.unreadable);

  return (
    <div className="flex flex-col gap-1.5 border-b border-border py-3.5 last:border-b-0">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-1 items-start gap-2.5">
          {module.must && (
            <span
              className="mt-2 h-2 w-2 shrink-0 rotate-45 bg-accent"
              aria-hidden="true"
              title="Must-have skill"
            />
          )}
          <span
            className={`break-words text-[15px] leading-snug ${
              module.must ? 'font-semibold text-ink' : 'font-normal text-ink'
            }`}
          >
            {module.title}
          </span>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {canShareProof && onOpenProofCard && (
            <button
              type="button"
              onClick={() => onOpenProofCard(module)}
              className="btn-secondary min-h-[30px] px-2.5 text-[12px]"
            >
              Proof card
            </button>
          )}
          {onTestOut && !module.passed && (
            <button
              type="button"
              onClick={() => onTestOut(module.id)}
              className="cursor-pointer rounded-[var(--radius-sm)] border border-border bg-surface px-2.5 py-1 text-[12px] font-medium text-ink transition-colors hover:bg-surface-muted"
            >
              Test out
            </button>
          )}
          <span className="num-ui rounded-[var(--radius-sm)] bg-surface-muted px-2 py-0.5 text-[12px] text-ink-muted">
            {module.hoursEstimated ? '~' : ''}
            {module.hours}h
          </span>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[13px] text-ink-muted">
        <span className={module.passed ? 'font-semibold text-success' : ''}>
          {module.passed ? 'Passed' : friendlyStatus(module.status)}
        </span>
        {module.proofTier && (
          <BrandProofStamp tier={module.proofTier} size="sm" />
        )}
        {skillsText && (
          <>
            <span aria-hidden="true">·</span>
            <span>{skillsText}</span>
          </>
        )}
        {module.url && (
          <>
            <span aria-hidden="true">·</span>
            <a
              href={module.url}
              target="_blank"
              rel="noopener noreferrer"
              className="font-medium text-ink underline decoration-border-strong underline-offset-2 hover:text-accent"
            >
              Open {module.host || 'resource'} ↗
            </a>
          </>
        )}
        {module.unreadable && (
          <>
            <span aria-hidden="true">·</span>
            <span>Self-check (source not readable)</span>
          </>
        )}
        {module.examPrep && (
          <>
            <span aria-hidden="true">·</span>
            <span>Exam prep: external sit</span>
          </>
        )}
      </div>

      {module.error && (
        <div className="mt-1.5 rounded-[var(--radius-sm)] border-l-4 border-warning bg-warning-bg p-3 text-[13px] text-warning-ink">
          <span>No good free resource found.</span>
          {onAddResource && (
            <button
              type="button"
              onClick={() => onAddResource(module.id)}
              className="ml-2 cursor-pointer font-semibold underline underline-offset-2"
            >
              Add your own
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export function JourneyTimeline({
  weeks,
  onTestOut,
  onAddResource,
  onOpenProofCard,
}: JourneyTimelineProps) {
  return (
    <div className="flex flex-col">
      {weeks.map((week, idx) => {
        const totalHours =
          Math.round(week.modules.reduce((sum, m) => sum + m.hours, 0) * 10) / 10;
        const isLast = idx === weeks.length - 1;
        const weekDone =
          week.blocksTotal > 0 ? week.blocksDone >= week.blocksTotal : week.isPast;
        const sealState: 'done' | 'active' | 'upcoming' = weekDone
          ? 'done'
          : week.isCurrent
            ? 'active'
            : 'upcoming';

        const weekSkillTags = Array.from(
          new Set(week.modules.flatMap((m) => m.skills)),
        ).slice(0, 4);

        return (
          <div key={week.index} className="flex gap-3 sm:gap-5">
            {/* Vertical Spine + WaypointSeal */}
            <div className="flex w-8 shrink-0 flex-col items-center sm:w-10">
              <div className="pt-4">
                <WaypointSeal
                  state={sealState}
                  index={sealState === 'upcoming' ? week.index : undefined}
                  size={30}
                />
              </div>
              {!isLast && (
                <div
                  aria-hidden="true"
                  className={`my-1 w-0 min-h-[24px] flex-1 border-l-2 ${
                    weekDone || week.isPast
                      ? 'border-solid border-stamp-artifact-border'
                      : 'border-dashed border-border-strong'
                  }`}
                />
              )}
            </div>

            {/* Week Card */}
            <div className={`min-w-0 flex-1 ${isLast ? '' : 'pb-5'}`}>
              <div
                className={`card-paper p-5 ${
                  week.isCurrent ? 'border-2 border-border-strong' : ''
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2.5">
                      <h3 className="type-h3 text-ink">Week {week.index}</h3>
                      {week.isCurrent && (
                        <span className="rounded-[var(--radius-sm)] bg-field-ochre px-2 py-0.5 text-[12px] font-semibold text-on-ochre">
                          Current week
                        </span>
                      )}
                      {weekDone && !week.isCurrent && (
                        <Tag tone="sage">Complete</Tag>
                      )}
                    </div>
                    <p className="text-[13px] text-ink-muted">
                      {formatDay(week.start)} – {formatDay(week.end)}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 text-[13px]">
                    <span className="num-ui rounded-[var(--radius-sm)] bg-surface-muted px-2.5 py-1 text-ink">
                      {week.blocksDone} / {week.blocksTotal} blocks
                    </span>
                    <span className="num-ui text-ink-muted">{totalHours}h</span>
                  </div>
                </div>

                {!week.isCurrent && weekSkillTags.length > 0 && (
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {weekSkillTags.map((sk) => (
                      <Tag key={sk} tone="stone">
                        {sk}
                      </Tag>
                    ))}
                  </div>
                )}

                {week.isCurrent ? (
                  <div className="mt-4 flex flex-col border-t border-border pt-1">
                    {week.modules.map((m) => (
                      <ModuleRow
                        key={m.id}
                        module={m}
                        onTestOut={onTestOut}
                        onAddResource={onAddResource}
                        onOpenProofCard={onOpenProofCard}
                      />
                    ))}
                  </div>
                ) : (
                  <div className="mt-3">
                    <Disclosure
                      label={`Inspect ${week.modules.length} ${
                        week.modules.length === 1 ? 'module' : 'modules'
                      }`}
                      count={week.modules.length}
                    >
                      <div className="flex flex-col">
                        {week.modules.map((m) => (
                          <ModuleRow
                            key={m.id}
                            module={m}
                            onTestOut={onTestOut}
                            onAddResource={onAddResource}
                            onOpenProofCard={onOpenProofCard}
                          />
                        ))}
                      </div>
                    </Disclosure>
                  </div>
                )}
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
