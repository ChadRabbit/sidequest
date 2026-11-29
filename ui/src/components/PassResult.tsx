import { useState } from 'react';
import type { ProofStatus } from '../api/types';
import { PROOF_LABEL, PROOF_MEANING } from '../lib/labels';
import { ProofCard } from './brand/ProofCard';
import { ProofStamp } from './Tag';

export interface PassResultProps {
  passed: boolean;
  proofLabel: ProofStatus;
  skillName: string;
  note: string;
  criteria: { text: string; met: boolean; note: string }[];
  attempts: number;
  targetRole?: string;
  blocksPassed?: number;
  blocksTotal?: number;
  onContinue?: () => void;
  onRetry?: () => void;
}

export function PassResult({
  passed,
  proofLabel,
  skillName,
  note,
  criteria,
  targetRole,
  blocksPassed,
  blocksTotal,
  onContinue,
  onRetry,
}: PassResultProps) {
  const [proofCardOpen, setProofCardOpen] = useState(false);

  const canShareProof =
    passed && (proofLabel === 'defended' || proofLabel === 'artifact_backed');
  const cardTier = proofLabel === 'artifact_backed' ? 'artifact-backed' : 'defended';
  const dateLabel = new Date().toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });

  const borderClass = passed
    ? proofLabel === 'self_check'
      ? 'border-l-4 border-l-warning'
      : 'border-l-4 border-l-success'
    : 'border-l-4 border-l-danger';

  return (
    <div
      className={`card-paper anim-poster-enter flex flex-col gap-5 p-6 ${borderClass}`}
    >
      <div className="flex flex-col gap-3">
        {passed && (
          <div className="flex flex-wrap items-center gap-2.5">
            <ProofStamp status={proofLabel} size="lg" animated />
          </div>
        )}

        <h2 className="type-h2 text-ink">
          {passed ? `${skillName} is now ${PROOF_LABEL[proofLabel]}` : 'Not met yet'}
        </h2>

        {passed && (
          <p className="text-[14px] text-ink-muted">{PROOF_MEANING[proofLabel]}</p>
        )}

        {note && <p className="text-[15px] leading-relaxed text-ink">{note}</p>}
      </div>

      <div className="flex flex-col gap-2.5 border-t border-border pt-4">
        {criteria.map((criterion, idx) => (
          <div key={idx} className="flex items-start gap-2.5">
            <div className="flex w-[20px] shrink-0 items-center justify-center pt-0.5">
              {criterion.met ? (
                <svg
                  className="h-4 w-4 text-success"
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
                  className="h-4 w-4 text-danger"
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
            <div className="flex min-w-0 flex-col">
              <div className="text-[14px] font-medium text-ink">{criterion.text}</div>
              {criterion.note && (
                <div className="mt-0.5 text-[13px] text-ink-muted">{criterion.note}</div>
              )}
            </div>
          </div>
        ))}
      </div>

      {(passed ? onContinue || canShareProof : onRetry) && (
        <div className="flex flex-wrap items-center gap-3 pt-1">
          {passed && onContinue && (
            <button type="button" onClick={onContinue} className="btn-primary">
              Next block
            </button>
          )}
          {canShareProof && (
            <button
              type="button"
              onClick={() => setProofCardOpen(true)}
              className="btn-secondary"
            >
              Share proof card
            </button>
          )}
          {!passed && onRetry && (
            <button type="button" onClick={onRetry} className="btn-primary">
              Try again
            </button>
          )}
        </div>
      )}

      {canShareProof && (
        <ProofCard
          open={proofCardOpen}
          onClose={() => setProofCardOpen(false)}
          mode="proof"
          skillName={skillName}
          tier={cardTier}
          targetRole={targetRole}
          dateLabel={dateLabel}
          blocksPassed={blocksPassed}
          blocksTotal={blocksTotal}
        />
      )}
    </div>
  );
}
