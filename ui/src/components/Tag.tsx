import type { ReactNode } from 'react';
import type { TagTone } from './tagTones';

const TONE_CLASSES: Record<TagTone, string> = {
  stone: 'bg-raised text-ink-secondary',
  sage: 'bg-success-soft text-success',
  amber: 'bg-warn-soft text-warn',
  rose: 'bg-danger-soft text-danger',
  sky: 'bg-accent-soft text-accent',
};

interface TagProps {
  tone?: TagTone;
  children: ReactNode;
  className?: string;
}

export function Tag({ tone = 'stone', children, className = '' }: TagProps) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-medium leading-tight ${TONE_CLASSES[tone]} ${className}`}
    >
      {children}
    </span>
  );
}
