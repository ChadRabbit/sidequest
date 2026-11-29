import { formatVerdictLabel, type Turn } from '../../api/skillTest';

export interface VerdictBarProps {
  turns: Turn[];
  total?: number;
  currentIndex?: number;
  onDark?: boolean;
  stagger?: boolean;
  className?: string;
}

export function VerdictBar({
  turns,
  total = 20,
  currentIndex,
  onDark = false,
  stagger = false,
  className = '',
}: VerdictBarProps) {
  const slotCount = Math.max(total, turns.length, 1);

  let correctCount = 0;
  let partialCount = 0;
  let wrongCount = 0;
  for (const turn of turns) {
    if (turn.verdict?.status === 'correct') correctCount += 1;
    else if (turn.verdict?.status === 'partial') partialCount += 1;
    else if (turn.verdict?.status === 'wrong') wrongCount += 1;
  }
  const answeredCount = correctCount + partialCount + wrongCount;

  const summaryLabel = `Test progress: ${answeredCount} of ${slotCount} answered (${correctCount} correct, ${partialCount} partial credit, ${wrongCount} needs work)`;

  const gridClass =
    slotCount === 20
      ? 'grid-cols-10 sm:grid-cols-[repeat(20,minmax(0,1fr))]'
      : 'grid-cols-10';

  return (
    <div
      role="img"
      aria-label={summaryLabel}
      className={`grid w-full gap-1 ${gridClass} ${className}`}
    >
      {Array.from({ length: slotCount }, (_, idx) => {
        const position = idx + 1;
        const turn = turns[idx];
        const status = turn?.verdict?.status ?? null;
        const isCurrent = status === null && currentIndex === position;

        let tileClass = '';
        if (onDark) {
          tileClass =
            status === 'correct'
              ? 'bg-[#4ADE80]'
              : status === 'partial'
                ? 'bg-[#F2C14E]'
                : status === 'wrong'
                  ? 'bg-[#FF7A45]'
                  : isCurrent
                    ? 'border-2 border-[#F6F2E9] bg-[#1E5446]'
                    : 'bg-[#1E5446]';
        } else {
          tileClass =
            status === 'correct'
              ? 'bg-success'
              : status === 'partial'
                ? 'bg-field-ochre'
                : status === 'wrong'
                  ? 'bg-accent'
                  : isCurrent
                    ? 'border-2 border-border-strong bg-surface'
                    : 'bg-surface-muted';
        }

        const titleText = status
          ? `Question ${position}: ${formatVerdictLabel(status)}`
          : isCurrent
            ? `Question ${position}: Current`
            : `Question ${position}: Upcoming`;

        return (
          <div
            key={position}
            title={titleText}
            className={`h-2.5 rounded-[3px] transition-opacity duration-[180ms] ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none ${tileClass} ${
              stagger ? 'anim-modal-enter' : ''
            }`}
            style={
              stagger
                ? { animationDelay: `${idx * 18}ms` }
                : undefined
            }
          />
        );
      })}
    </div>
  );
}
