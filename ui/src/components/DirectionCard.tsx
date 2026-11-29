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
    <article className="flex flex-col gap-4 rounded-[12px] border border-line bg-surface p-5">
      <div className="space-y-1.5">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="font-serif text-[20px] font-medium text-ink">{direction.role}</h3>
          <Tag tone="stone">{SENIORITY_LABEL[direction.seniority]}</Tag>
        </div>
        <p className="text-[14px] leading-relaxed text-ink-secondary">
          <span className="font-medium text-ink">Why it fits you: </span>
          {direction.why_it_fits}
        </p>
      </div>

      <div className="space-y-1.5 rounded-[8px] bg-raised p-3.5">
        <h4 className="text-[12px] font-medium text-ink-muted">Day to day</h4>
        <p className="text-[13px] leading-relaxed text-ink">{direction.day_to_day}</p>
      </div>

      {direction.typical_skills.length > 0 && (
        <div className="space-y-1.5">
          <h4 className="text-[12px] font-medium text-ink-muted">
            Typical skills
          </h4>
          <ul className="flex flex-wrap gap-1.5" aria-label={`Typical skills for ${direction.role}`}>
            {direction.typical_skills.map((skill) => (
              <li key={skill}>
                <Tag tone="stone">{skill}</Tag>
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
          className="rounded-[8px] bg-accent px-4 py-2 text-[14px] font-medium text-on-accent hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40 transition-opacity"
        >
          Choose this direction
        </button>
      </div>
    </article>
  );
}
