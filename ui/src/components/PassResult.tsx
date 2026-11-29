import type { ProofStatus } from '../api/types';
import { PROOF_LABEL, PROOF_MEANING } from '../lib/labels';

export interface PassResultProps {
  passed: boolean;
  proofLabel: ProofStatus;
  skillName: string;
  note: string;
  criteria: { text: string; met: boolean; note: string }[];
  attempts: number;
  onContinue?: () => void;
  onRetry?: () => void;
}

export function PassResult({
  passed,
  proofLabel,
  skillName,
  note,
  criteria,
  onContinue,
  onRetry,
}: PassResultProps) {
  const ruleClass = passed
    ? proofLabel === 'self_check'
      ? 'rule-warn'
      : 'rule-success'
    : 'rule-danger';

  return (
    <div
      className={`bg-surface border border-line rounded-[12px] p-6 rise flex flex-col gap-5 ${ruleClass}`}
    >
      <div className="flex flex-col gap-2">
        <h2 className="font-serif text-[24px] leading-tight text-ink font-normal">
          {passed ? `${skillName} is now ${PROOF_LABEL[proofLabel]}` : 'Not met yet'}
        </h2>
        {passed && (
          <p className="text-[14px] text-ink-secondary">
            {PROOF_MEANING[proofLabel]}
          </p>
        )}
        {note && <p className="text-[14px] text-ink">{note}</p>}
      </div>

      <div className="flex flex-col gap-2.5">
        {criteria.map((criterion, idx) => (
          <div key={idx} className="flex items-start gap-2">
            <div className="w-[20px] shrink-0 pt-0.5 flex items-center justify-center">
              {criterion.met ? (
                <svg
                  className="w-4 h-4 text-success"
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <polyline points="3.5 8.5 6.5 11.5 12.5 4.5" />
                </svg>
              ) : (
                <svg
                  className="w-4 h-4 text-danger"
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <line x1="4" y1="4" x2="12" y2="12" />
                  <line x1="12" y1="4" x2="4" y2="12" />
                </svg>
              )}
            </div>
            <div className="flex flex-col min-w-0">
              <div className="text-[14px] text-ink">{criterion.text}</div>
              {criterion.note && (
                <div className="text-[12px] text-ink-muted mt-0.5">
                  {criterion.note}
                </div>
              )}
            </div>
          </div>
        ))}
      </div>

      {(passed ? onContinue : onRetry) && (
        <div className="pt-2 flex items-center">
          {passed && onContinue && (
            <button
              type="button"
              onClick={onContinue}
              className="bg-accent text-on-accent rounded-[8px] h-9 px-4 text-[14px] font-medium hover:opacity-90 transition-opacity"
            >
              Next block
            </button>
          )}
          {!passed && onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="bg-accent text-on-accent rounded-[8px] h-9 px-4 text-[14px] font-medium hover:opacity-90 transition-opacity"
            >
              Try again
            </button>
          )}
        </div>
      )}
    </div>
  );
}
