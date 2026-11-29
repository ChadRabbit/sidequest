import React from 'react';

export type ProofTier =
  | 'self-assessed'
  | 'self-check'
  | 'defended'
  | 'artifact-backed';

export interface ProofStampProps {
  tier: ProofTier;
  size?: 'sm' | 'md' | 'lg'; // default: "md"
  animated?: boolean; // true on newly earned stamp thump-in
  className?: string;
}

const TIER_DATA: Record<
  ProofTier,
  {
    label: string;
    style: {
      backgroundColor: string;
      borderColor: string;
      color: string;
    };
  }
> = {
  'self-assessed': {
    label: 'Self-assessed',
    style: {
      backgroundColor: 'var(--color-stamp-self-bg)',
      borderColor: 'var(--color-stamp-self-border)',
      color: 'var(--color-stamp-self-ink)',
    },
  },
  'self-check': {
    label: 'Self-check',
    style: {
      backgroundColor: 'var(--color-stamp-check-bg)',
      borderColor: 'var(--color-stamp-check-border)',
      color: 'var(--color-stamp-check-ink)',
    },
  },
  defended: {
    label: 'Defended',
    style: {
      backgroundColor: 'var(--color-stamp-defended-bg)',
      borderColor: 'var(--color-stamp-defended-border)',
      color: 'var(--color-stamp-defended-ink)',
    },
  },
  'artifact-backed': {
    label: 'Artifact-backed',
    style: {
      backgroundColor: 'var(--color-stamp-artifact-bg)',
      borderColor: 'var(--color-stamp-artifact-border)',
      color: 'var(--color-stamp-artifact-ink)',
    },
  },
};

export const ProofStamp: React.FC<ProofStampProps> = ({
  tier,
  size = 'md',
  animated = false,
  className = '',
}) => {
  const config = TIER_DATA[tier];

  const sizeClasses = {
    sm: 'text-[11px] px-2 py-0.5 gap-1.5 rounded-[var(--radius-sm)] border',
    md: 'text-[13px] px-2.5 py-1 gap-2 rounded-[var(--radius-sm)] border font-medium',
    lg: 'text-[16px] px-4 py-2 gap-2.5 rounded-[var(--radius-md)] border-2 font-semibold',
  }[size];

  const iconSizes = {
    sm: 10,
    md: 12,
    lg: 16,
  }[size];

  return (
    <span
      className={`inline-flex items-center select-none font-sans whitespace-nowrap ${sizeClasses} ${
        animated ? 'anim-stamp-thump' : ''
      } ${className}`}
      style={config.style}
    >
      {/* Stamp Icon Pip */}
      <svg
        width={iconSizes}
        height={iconSizes}
        viewBox="0 0 16 16"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className="shrink-0"
        aria-hidden="true"
      >
        {tier === 'self-assessed' && (
          <circle
            cx="8"
            cy="8"
            r="6"
            stroke="currentColor"
            strokeWidth="1.75"
            strokeDasharray="2.5 2"
          />
        )}
        {tier === 'self-check' && (
          <path
            d="M 3.5 8.5 L 6.5 11.5 L 12.5 4.5"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        )}
        {tier === 'defended' && (
          <>
            <path
              d="M 8 2 L 13.5 4.5 V 9.5 C 13.5 12 11 13.8 8 14.5 C 5 13.8 2.5 12 2.5 9.5 V 4.5 L 8 2 Z"
              stroke="currentColor"
              strokeWidth="1.5"
              fill="none"
            />
            <path
              d="M 5.5 8.2 L 7.2 9.8 L 10.5 6.5"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </>
        )}
        {tier === 'artifact-backed' && (
          <path
            d="M 8 1.5 L 14.5 8 L 8 14.5 L 1.5 8 Z"
            fill="#FF7A45"
          />
        )}
      </svg>

      <span>{config.label}</span>
    </span>
  );
};

export default ProofStamp;
