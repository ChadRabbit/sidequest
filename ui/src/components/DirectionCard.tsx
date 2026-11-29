import type { Direction } from '../api/types';
import { SENIORITY_LABEL } from '../lib/labels';
import { Tag } from './Tag';

interface DirectionCardProps {
  direction: Direction;
  disabled: boolean;
  onChoose: (direction: Direction) => void;
}

export function DirectionCard({ direction, disabled, onChoose }: DirectionCardProps) {
  return (
    <article className="flex flex-col gap-4 rounded-lg border border-line bg-surface p-5">
      <div className="space-y-1.5">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-base font-medium text-ink">{direction.role}</h3>
          <Tag tone="stone">{SENIORITY_LABEL[direction.seniority]}</Tag>
        </div>
        <p className="text-sm leading-relaxed text-ink-muted">
          <span className="font-medium text-ink">Why it fits you: </span>
          {direction.why_it_fits}
        </p>
      </div>

      <div className="space-y-1.5">
        <h4 className="text-xs font-medium uppercase tracking-wide text-ink-faint">Day to day</h4>
        <p className="text-sm leading-relaxed text-ink">{direction.day_to_day}</p>
      </div>

      {direction.typical_skills.length > 0 && (
        <div className="space-y-1.5">
          <h4 className="text-xs font-medium uppercase tracking-wide text-ink-faint">
            Typical skills
          </h4>
          <ul className="flex flex-wrap gap-1.5" aria-label={`Typical skills for ${direction.role}`}>
            {direction.typical_skills.map((skill) => (
              <li key={skill}>
                <Tag tone="sky">{skill}</Tag>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="flex justify-end pt-1">
        <button
          type="button"
          disabled={disabled}
          onClick={() => onChoose(direction)}
          className="rounded-md border border-accent bg-accent px-4 py-2 text-sm font-medium text-white hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
        >
          Choose this direction
        </button>
      </div>
    </article>
  );
}
