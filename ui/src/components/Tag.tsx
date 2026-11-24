import type { ReactNode } from 'react';
import type { TagTone } from './tagTones';

const TONE_CLASSES: Record<TagTone, string> = {
  stone: 'bg-[#efece6] text-[#44403c] border-[#dfd9cf]',
  sage: 'bg-[#e7f3ec] text-[#1f5e3b] border-[#cce4d6]',
  amber: 'bg-[#fdf3df] text-[#854d0e] border-[#f2dca8]',
  rose: 'bg-[#fbeae9] text-[#991b1b] border-[#f2ccc9]',
  sky: 'bg-[#ebf1f6] text-[#2b4c6f] border-[#d0dfec]',
};

interface TagProps {
  tone?: TagTone;
  children: ReactNode;
  className?: string;
}

export function Tag({ tone = 'stone', children, className = '' }: TagProps) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium leading-tight ${TONE_CLASSES[tone]} ${className}`}
    >
      {children}
    </span>
  );
}
