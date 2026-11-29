import { useEffect, type ReactNode } from 'react';

/** Centered Field Passport dialog; Escape and backdrop click close it. */
export function Modal({
  open,
  title,
  onClose,
  children,
}: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-[#121614]/55 px-4 py-10"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="anim-modal-enter w-full max-w-2xl overflow-hidden rounded-[var(--radius-lg)] border-2 border-border-strong bg-surface"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-4 border-b border-border bg-surface-muted px-6 py-4">
          <h2 className="type-h3 text-ink">{title}</h2>
          <button
            type="button"
            onClick={onClose}
            className="min-h-[36px] cursor-pointer rounded-[var(--radius-sm)] border border-border-strong bg-surface px-3 text-[13px] font-medium text-ink transition-colors hover:bg-ground"
          >
            Close
          </button>
        </div>
        <div className="p-6">{children}</div>
      </div>
    </div>
  );
}
