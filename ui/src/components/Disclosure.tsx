import type React from 'react';

export interface DisclosureProps {
  label: string;
  count?: number;
  defaultOpen?: boolean;
  children: React.ReactNode;
  className?: string;
}

export function Disclosure({
  label,
  count,
  defaultOpen = false,
  children,
  className = '',
}: DisclosureProps) {
  return (
    <details open={defaultOpen} className={`group border-t border-border py-3 ${className}`}>
      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 select-none [&::-webkit-details-marker]:hidden">
        <span className="flex items-center gap-2 min-w-0">
          <svg
            aria-hidden="true"
            width="14"
            height="14"
            viewBox="0 0 16 16"
            fill="none"
            className="h-3.5 w-3.5 shrink-0 text-ink-muted transition-transform duration-[180ms] ease-[cubic-bezier(0.22,1,0.36,1)] group-open:rotate-90"
          >
            <path
              d="M6 3.5L10.5 8L6 12.5"
              stroke="currentColor"
              strokeWidth="1.75"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
          <span className="text-[14px] font-medium leading-5 text-ink">{label}</span>
        </span>
        {count !== undefined && (
          <span className="num-ui shrink-0 rounded-[var(--radius-sm)] bg-surface-muted px-2 py-0.5 text-[12px] leading-5 text-ink-muted">
            {count}
          </span>
        )}
      </summary>
      <div className="pt-3">{children}</div>
    </details>
  );
}
