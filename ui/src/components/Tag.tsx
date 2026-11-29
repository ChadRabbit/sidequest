import type { ReactNode } from 'react';
import type { ProofStatus } from '../api/types';
import { ProofStamp as BrandProofStamp, type ProofTier } from './brand/ProofStamp';
import { type TagTone, proofTierClasses } from './tagTones';

const TONE_CLASSES: Record<TagTone, string> = {
  stone: 'bg-surface-muted text-ink border border-border',
  sage: 'bg-success-bg text-success-ink border border-success/30',
  amber: 'bg-warning-bg text-warning-ink border border-warning/30',
  rose: 'bg-danger-bg text-danger-ink border border-danger/30',
  sky: 'bg-stamp-defended-bg text-stamp-defended-ink border border-stamp-defended-border/40',
};

function toProofTier(status: ProofStatus): ProofTier {
  switch (status) {
    case 'artifact_backed':
      return 'artifact-backed';
    case 'defended':
      return 'defended';
    case 'self_check':
      return 'self-check';
    case 'self_assessed':
    default:
      return 'self-assessed';
  }
}

interface TagProps {
  tone?: TagTone;
  proofStatus?: ProofStatus;
  children: ReactNode;
  className?: string;
}

export function Tag({ tone = 'stone', proofStatus, children, className = '' }: TagProps) {
  if (proofStatus) {
    const defaultLabel =
      proofStatus === 'artifact_backed'
        ? 'Artifact-backed'
        : proofStatus === 'defended'
          ? 'Defended'
          : proofStatus === 'self_check'
            ? 'Self-check'
            : 'Self-assessed';

    if (typeof children === 'string' && children.trim() === defaultLabel) {
      return <BrandProofStamp tier={toProofTier(proofStatus)} size="sm" className={className} />;
    }

    return (
      <span
        className={`inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border px-2 py-0.5 text-[12px] font-medium leading-tight ${proofTierClasses(proofStatus)} ${className}`}
      >
        {children}
      </span>
    );
  }

  return (
    <span
      className={`inline-flex items-center gap-1 rounded-[var(--radius-sm)] px-2.5 py-0.5 text-[12px] font-medium leading-tight ${TONE_CLASSES[tone]} ${className}`}
    >
      {children}
    </span>
  );
}

export function ProofStamp({
  status,
  label,
  animated = false,
  size = 'sm',
  className = '',
}: {
  status: ProofStatus;
  label?: ReactNode;
  animated?: boolean;
  size?: 'sm' | 'md' | 'lg';
  className?: string;
}) {
  if (label === undefined || typeof label === 'string') {
    return (
      <BrandProofStamp
        tier={toProofTier(status)}
        size={size}
        animated={animated}
        className={className}
      />
    );
  }

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] px-2.5 py-1 text-[13px] font-medium leading-tight ${
        animated ? 'anim-stamp-thump' : ''
      } ${proofTierClasses(status)} ${className}`}
    >
      {label}
    </span>
  );
}
