import { useEffect, type ReactNode } from 'react';

/** Centered dialog; Escape and backdrop click close it. */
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
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-[rgb(0_0_0_/_0.35)] px-4 py-10"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="rise w-full max-w-2xl rounded-[12px] border border-line bg-surface p-6 shadow-float"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-4 flex items-center justify-between gap-4">
          <h2 className="font-serif text-[20px] font-medium text-ink">{title}</h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded-[8px] border border-line px-3 py-1.5 text-[13px] text-ink hover:bg-raised transition-colors"
          >
            Close
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
