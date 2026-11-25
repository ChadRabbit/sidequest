import { useEffect, useRef } from 'react';
import { useJob } from '../api/client';
import type { Job } from '../api/types';
import { Tag } from './Tag';

interface JobProgressProps {
  jobId: string | null;
  title?: string;
  onDone?: (job: Job) => void;
  onFailed?: (job: Job) => void;
  onSwitchProvider?: () => void;
}

const KIND_LABELS: Record<Job['kind'], string> = {
  add_posting: 'Reading the new posting',
  onboard: 'Analyzing your background and postings',
  plan: 'Building your plan',
  generate_module: 'Preparing module blocks',
  grade: 'Grading your answer',
  hint: 'Preparing guidance',
  testout: 'Grading your test-out answer',
  watch: 'Checking field watch sources',
  positioning: 'Drafting your positioning kit',
};

export function JobProgress({
  jobId,
  title,
  onDone,
  onFailed,
  onSwitchProvider,
}: JobProgressProps) {
  const { job, error, resume } = useJob(jobId);
  const notifiedRef = useRef<string | null>(null);

  useEffect(() => {
    notifiedRef.current = null;
  }, [jobId]);

  useEffect(() => {
    if (!job) return;
    if (job.status === 'done' && notifiedRef.current !== `${job.id}:done`) {
      notifiedRef.current = `${job.id}:done`;
      onDone?.(job);
    } else if (job.status === 'failed' && notifiedRef.current !== `${job.id}:failed`) {
      notifiedRef.current = `${job.id}:failed`;
      onFailed?.(job);
    }
  }, [job, onDone, onFailed]);

  if (!jobId) return null;

  const pct = job ? Math.max(0, Math.min(100, Math.round(job.progress * 100))) : 0;
  const heading = title ?? (job ? KIND_LABELS[job.kind] : 'Working...');
  const status = job?.status ?? 'queued';

  return (
    <section
      aria-live="polite"
      aria-label={heading}
      className="rounded-lg border border-line bg-surface p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="text-sm font-medium text-ink">{heading}</span>
          {status === 'paused' && <Tag tone="amber">Paused</Tag>}
          {status === 'failed' && <Tag tone="rose">Failed</Tag>}
          {status === 'done' && <Tag tone="sage">Done</Tag>}
          {(status === 'queued' || status === 'running') && <Tag tone="sky">Working</Tag>}
        </div>
        <span className="text-xs tabular-nums text-ink-muted">{pct}%</span>
      </div>

      <div
        className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-subtle"
        role="progressbar"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={heading}
      >
        <div
          className={`h-full transition-all duration-300 ${
            status === 'failed'
              ? 'bg-[#991b1b]'
              : status === 'paused'
                ? 'bg-[#b45309]'
                : 'bg-ink'
          }`}
          style={{ width: `${Math.max(pct, status === 'running' ? 6 : 0)}%` }}
        />
      </div>

      {job?.step && (
        <p className="mt-2 text-sm text-ink-muted">{job.step}</p>
      )}

      {status === 'paused' && (
        <div className="mt-3 rounded-md border border-[#f2dca8] bg-[#fdf3df] p-3 text-sm text-[#854d0e]">
          <p>
            {job?.error ||
              'This job paused because your provider hit a rate or quota limit. You can resume it or switch providers.'}
          </p>
          <div className="mt-2.5 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => void resume()}
              className="rounded-md border border-ink bg-ink px-3 py-1.5 text-xs font-medium text-canvas hover:opacity-90"
            >
              Resume job
            </button>
            {onSwitchProvider && (
              <button
                type="button"
                onClick={onSwitchProvider}
                className="rounded-md border border-line-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-subtle"
              >
                Switch provider
              </button>
            )}
          </div>
        </div>
      )}

      {(status === 'failed' || error) && (
        <p role="alert" className="mt-2.5 text-sm text-[#991b1b]">
          {job?.error || error}
        </p>
      )}
    </section>
  );
}
