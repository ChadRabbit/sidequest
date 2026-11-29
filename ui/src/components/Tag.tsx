import type { ReactNode } from 'react';
import type { ProofStatus } from '../api/types';
import { type TagTone, proofTierClasses } from './tagTones';

const TONE_CLASSES: Record<TagTone, string> = {
  stone: 'bg-raised text-ink-secondary',
  sage: 'bg-success-soft text-success',
  amber: 'bg-warn-soft text-warn',
  rose: 'bg-danger-soft text-danger',
  sky: 'bg-accent-soft text-accent',
};

interface TagProps {
  tone?: TagTone;
  proofStatus?: ProofStatus;
  children: ReactNode;
  className?: string;
}

export function Tag({ tone = 'stone', proofStatus, children, className = '' }: TagProps) {
  if (proofStatus) {
    return (
      <span
        className={`inline-flex items-center gap-1 px-2 py-0.5 text-[12px] font-medium leading-tight proof-stamp ${proofTierClasses(proofStatus)} ${className}`}
      >
        {children}
      </span>
    );
  }

  return (
    <span
      className={`inline-flex items-center gap-1 rounded-[4px] px-2 py-0.5 text-[12px] font-medium leading-tight ${TONE_CLASSES[tone]} ${className}`}
    >
      {children}
    </span>
  );
}

export function ProofStamp({
  status,
  label,
  className = '',
}: {
  status: ProofStatus;
  label?: ReactNode;
  className?: string;
}) {
  const defaultLabels: Record<ProofStatus, string> = {
    self_assessed: 'Self-assessed',
    self_check: 'Self-check',
    defended: 'Defended',
    artifact_backed: 'Artifact-backed',
  };

  return (
    <span
      className={`inline-flex items-center gap-1 px-2 py-0.5 text-[12px] font-medium leading-tight proof-stamp ${proofTierClasses(status)} ${className}`}
    >
      {label ?? defaultLabels[status]}
    </span>
  );
}
