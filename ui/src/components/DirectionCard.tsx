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
    <article className="card-paper p-6 flex flex-col justify-between space-y-4 hover:border-border-strong transition-colors">
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="type-h3 text-ink">{direction.role}</h3>
          <Tag tone="stone">{SENIORITY_LABEL[direction.seniority]}</Tag>
        </div>

        <p className="text-[14px] leading-relaxed text-ink">
          <span className="font-semibold text-ink-muted">Why it fits: </span>
          {direction.why_it_fits}
        </p>

        <div className="space-y-1 rounded-[var(--radius-md)] bg-surface-muted p-3.5 border border-border">
          <h4 className="text-xs font-semibold text-ink-muted">Day to day</h4>
          <p className="text-[13px] leading-relaxed text-ink">{direction.day_to_day}</p>
        </div>

        {direction.typical_skills.length > 0 && (
          <div className="space-y-1.5">
            <h4 className="text-xs font-semibold text-ink-muted">Typical skills</h4>
            <ul className="flex flex-wrap gap-1.5" aria-label={`Typical skills for ${direction.role}`}>
              {direction.typical_skills.map((skill) => (
                <li key={skill}>
                  <span className="inline-block bg-surface-muted text-ink border border-border rounded-[var(--radius-sm)] px-2.5 py-1 text-xs">
                    {skill}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>

      <div className="flex justify-end pt-2 border-t border-border">
        <button
          type="button"
          disabled={disabled}
          onClick={() => onChoose(direction)}
          className="btn-primary w-full sm:w-auto"
        >
          Choose this direction
        </button>
      </div>
    </article>
  );
}
