import { formatVerdictLabel, type Turn } from '../../api/skillTest';

export interface VerdictBarProps {
  turns: Turn[];
  total?: number;
  currentIndex?: number;
}

export function VerdictBar({
  turns,
  total = 20,
  currentIndex,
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

  return (
    <div
      role="img"
      aria-label={summaryLabel}
      className="flex w-full items-center gap-[3px] sm:gap-1"
    >
      {Array.from({ length: slotCount }, (_, idx) => {
        const position = idx + 1;
        const turn = turns[idx];
        const status = turn?.verdict?.status ?? null;
        const isCurrent = status === null && currentIndex === position;

        const fillClass =
          status === 'correct'
            ? 'bg-success scale-x-100'
            : status === 'partial'
              ? 'bg-warn scale-x-100'
              : status === 'wrong'
                ? 'bg-danger scale-x-100'
                : 'bg-transparent scale-x-0';

        const trackClass = isCurrent
          ? 'bg-accent-soft ring-1 ring-accent'
          : 'bg-raised';

        const titleText = status
          ? `Question ${position}: ${formatVerdictLabel(status)}`
          : isCurrent
            ? `Question ${position}: Current`
            : `Question ${position}: Upcoming`;

        return (
          <div
            key={position}
            title={titleText}
            className={`relative h-2 flex-1 overflow-hidden rounded-[4px] ${trackClass}`}
          >
            <div
              className={`h-full w-full origin-left rounded-[4px] transition-transform duration-[140ms] ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none ${fillClass}`}
            />
          </div>
        );
      })}
    </div>
  );
}
