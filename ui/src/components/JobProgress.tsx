import { useCallback, useEffect, useRef, useState } from 'react';
import { cancelJob, getErrorMessage, retryJob, useJob } from '../api/client';
import type { Job } from '../api/types';
import { navigate } from '../lib/router';
import { Banner } from './Banner';
import { Tag } from './Tag';

export interface JobProgressProps {
  jobId: string | null;
  title?: string;
  onDone?: (job: Job) => void;
  onFailed?: (job: Job) => void;
  onSwitchProvider?: () => void;
  onRetried?: (newJob: Job) => void;
  compact?: boolean;
  borderless?: boolean;
}

const KIND_LABELS: Record<Job['kind'], string> = {
  add_posting: 'Reading target job',
  onboard: 'Reading your background and postings',
  explore: 'Finding directions that fit you',
  plan: 'Building your plan',
  plan_rest: 'Adding the rest of your plan',
  generate_module: 'Preparing module blocks',
  grade: 'Grading your answer',
  hint: 'Preparing guidance',
  testout: 'Grading your test-out answer',
  watch: 'Checking field watch sources',
  positioning: 'Drafting your resume and interview kit',
};

const LONG_ERROR_THRESHOLD = 120;

function formatElapsed(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${mins}:${String(secs).padStart(2, '0')}`;
}

function parseMs(iso: string | undefined): number | null {
  if (!iso) return null;
  const ms = Date.parse(iso);
  return Number.isNaN(ms) ? null : ms;
}

function summarizeError(raw: string): { summary: string; details: string | null } {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { summary: 'This task did not finish. You can try again or switch AI providers.', details: null };
  }
  const hasNewline = trimmed.includes('\n');
  if (!hasNewline && trimmed.length <= LONG_ERROR_THRESHOLD) {
    return { summary: trimmed, details: null };
  }
  const firstLine = trimmed.split('\n')[0].trim();
  const shortLine =
    firstLine.length > LONG_ERROR_THRESHOLD
      ? `${firstLine.slice(0, LONG_ERROR_THRESHOLD - 1).trimEnd()}…`
      : firstLine;
  return {
    summary: shortLine || 'This task stopped unexpectedly.',
    details: trimmed,
  };
}

export function JobProgress({
  jobId,
  title,
  onDone,
  onFailed,
  onSwitchProvider,
  onRetried,
  compact = false,
  borderless = false,
}: JobProgressProps) {
  const [internalJobId, setInternalJobId] = useState<string | null>(null);
  const [localOverride, setLocalOverride] = useState<Job | null>(null);
  const [actionBusy, setActionBusy] = useState<'cancel' | 'retry' | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const effectiveJobId = internalJobId ?? jobId;
  const { job: polledJob, error, resume } = useJob(effectiveJobId);

  const notifiedRef = useRef<string | null>(null);
  const mountMsRef = useRef<number>(Date.now());
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    setInternalJobId(null);
    setLocalOverride(null);
    setActionError(null);
    notifiedRef.current = null;
    mountMsRef.current = Date.now();
    setNowMs(Date.now());
  }, [jobId]);

  const job =
    localOverride && localOverride.id === effectiveJobId
      ? localOverride
      : polledJob;

  const status = job?.status ?? 'queued';
  const isActive = status === 'queued' || status === 'running';

  useEffect(() => {
    if (!effectiveJobId || !isActive) return;
    const id = window.setInterval(() => {
      setNowMs(Date.now());
    }, 1000);
    return () => window.clearInterval(id);
  }, [effectiveJobId, isActive]);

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

  const handleCancel = useCallback(async () => {
    if (!effectiveJobId) return;
    setActionError(null);
    setActionBusy('cancel');
    try {
      const updated = await cancelJob(effectiveJobId);
      setLocalOverride(updated);
    } catch (err) {
      setActionError(getErrorMessage(err));
    } finally {
      setActionBusy(null);
    }
  }, [effectiveJobId]);

  const handleRetry = useCallback(async () => {
    if (!effectiveJobId) return;
    setActionError(null);
    setActionBusy('retry');
    try {
      const nextJob = await retryJob(effectiveJobId);
      setLocalOverride(null);
      notifiedRef.current = null;
      mountMsRef.current = Date.now();
      setNowMs(Date.now());
      setInternalJobId(nextJob.id);
      onRetried?.(nextJob);
    } catch (err) {
      setActionError(getErrorMessage(err));
    } finally {
      setActionBusy(null);
    }
  }, [effectiveJobId, onRetried]);

  const handleSwitchProvider = useCallback(() => {
    if (onSwitchProvider) {
      onSwitchProvider();
    } else {
      navigate('settings', 'provider');
    }
  }, [onSwitchProvider]);

  if (!effectiveJobId) return null;

  const startMs = parseMs(job?.created_at) ?? mountMsRef.current;
  const endMs = isActive ? nowMs : (parseMs(job?.updated_at) ?? nowMs);
  const elapsedText = formatElapsed((endMs - startMs) / 1000);

  const pct = job ? Math.max(0, Math.min(100, Math.round(job.progress * 100))) : 0;
  const heading = title ?? (job ? KIND_LABELS[job.kind] : 'Working...');

  const errorInfo =
    status === 'failed' || error
      ? summarizeError(job?.error || error || '')
      : null;

  const pauseInfo =
    status === 'paused' && job?.error
      ? summarizeError(job.error)
      : null;

  return (
    <section
      aria-live="polite"
      aria-label={heading}
      className={borderless ? 'w-full' : `rounded-[12px] border border-line bg-surface ${compact ? 'p-3.5' : 'p-5'}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <span className={`${compact ? 'text-[13px]' : 'text-[14px]'} font-medium text-ink`}>
            {heading}
          </span>
          {status === 'paused' && <Tag tone="amber">Paused</Tag>}
          {status === 'failed' && <Tag tone="rose">Failed</Tag>}
          {status === 'cancelled' && <Tag tone="stone">Cancelled</Tag>}
          {status === 'done' && <Tag tone="sage">Done</Tag>}
        </div>

        <div className="flex shrink-0 items-center gap-2.5">
          <span className="text-[12px] tabular text-ink-muted">{elapsedText}</span>
          {isActive && (
            <button
              type="button"
              onClick={() => void handleCancel()}
              disabled={actionBusy !== null}
              className="rounded-[8px] border border-line bg-surface px-2.5 py-1 text-[12px] font-medium text-ink-secondary hover:bg-raised hover:text-ink disabled:opacity-40 transition-colors"
            >
              {actionBusy === 'cancel' ? 'Cancelling...' : 'Cancel'}
            </button>
          )}
        </div>
      </div>

      <div
        className={`${compact ? 'mt-2' : 'mt-3'} h-1 w-full overflow-hidden rounded-[4px] bg-raised`}
        role="progressbar"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={heading}
      >
        <div
          className={`h-full rounded-[4px] fill-bar ${
            status === 'failed'
              ? 'bg-danger'
              : status === 'paused'
                ? 'bg-warn'
                : status === 'cancelled'
                  ? 'bg-ink-faint'
                  : 'bg-accent'
          }`}
          style={{ width: `${Math.max(pct, isActive ? 6 : 0)}%` }}
        />
      </div>

      {job?.step && (
        <p className={`${compact ? 'mt-1.5 text-[12px]' : 'mt-2 text-[13px]'} text-ink-muted`}>
          {job.step}
        </p>
      )}

      {isActive && (
        <p className={`${compact ? 'mt-1' : 'mt-1.5'} text-[12px] text-ink-faint`}>
          Local models usually take 1–3 minutes. You can leave this tab; work continues on your machine.
        </p>
      )}

      {status === 'paused' && (
        <div className="mt-3">
          <Banner
            tone="warning"
            action={
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => void resume()}
                  className="rounded-[8px] bg-accent px-3 py-1.5 text-[12px] font-medium text-on-accent hover:opacity-90 transition-opacity"
                >
                  Resume
                </button>
                <button
                  type="button"
                  onClick={handleSwitchProvider}
                  className="rounded-[8px] border border-line bg-surface px-3 py-1.5 text-[12px] font-medium text-ink hover:bg-raised transition-colors"
                >
                  Switch provider
                </button>
              </div>
            }
          >
            <p className="text-[13px] font-medium text-ink">
              {pauseInfo
                ? pauseInfo.summary
                : 'Paused because your AI provider reached a usage or rate limit.'}
            </p>
            {pauseInfo?.details && (
              <details className="mt-2">
                <summary className="cursor-pointer text-[12px] font-medium underline underline-offset-2 text-ink-secondary">
                  Technical details
                </summary>
                <pre className="mt-1.5 overflow-x-auto whitespace-pre-wrap break-words rounded-[8px] border border-line bg-surface p-2 text-[11px] text-ink-muted">
                  {pauseInfo.details}
                </pre>
              </details>
            )}
          </Banner>
        </div>
      )}

      {(status === 'failed' || status === 'cancelled' || error) && (
        <div className="mt-3">
          <Banner
            tone={status === 'cancelled' && !error ? 'warning' : 'error'}
            action={
              (status === 'failed' || status === 'cancelled') && (
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => void handleRetry()}
                    disabled={actionBusy !== null}
                    className="rounded-[8px] bg-accent px-3 py-1.5 text-[12px] font-medium text-on-accent hover:opacity-90 disabled:opacity-40 transition-opacity"
                  >
                    {actionBusy === 'retry' ? 'Retrying...' : 'Retry'}
                  </button>
                  <button
                    type="button"
                    onClick={handleSwitchProvider}
                    className="rounded-[8px] border border-line bg-surface px-3 py-1.5 text-[12px] font-medium text-ink hover:bg-raised transition-colors"
                  >
                    Switch provider
                  </button>
                </div>
              )
            }
          >
            {status === 'cancelled' && !error ? (
              <p className="text-[13px]">Cancelled before finishing.</p>
            ) : (
              <>
                <p className="text-[13px] font-medium text-danger">{errorInfo?.summary}</p>
                {errorInfo?.details && (
                  <details className="mt-2">
                    <summary className="cursor-pointer text-[12px] font-medium underline underline-offset-2 text-ink-secondary">
                      Technical details
                    </summary>
                    <pre className="mt-1.5 overflow-x-auto whitespace-pre-wrap break-words rounded-[8px] border border-line bg-surface p-2 text-[11px] text-ink-muted">
                      {errorInfo.details}
                    </pre>
                  </details>
                )}
              </>
            )}
          </Banner>
        </div>
      )}

      {actionError && (
        <div className="mt-2.5">
          <Banner tone="error">{actionError}</Banner>
        </div>
      )}
    </section>
  );
}
