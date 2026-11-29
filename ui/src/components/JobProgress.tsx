import { useCallback, useEffect, useRef, useState } from 'react';
import { cancelJob, getErrorMessage, retryJob, useJob } from '../api/client';
import type { Job } from '../api/types';
import { navigate } from '../lib/router';
import { Banner } from './Banner';
import { TrailPattern, WaypointSeal } from './brand';
import { Tag } from './Tag';

export interface JobProgressProps {
  jobId: string | null;
  title?: string;
  steps?: readonly string[];
  resolveStage?: (job: Job | null) => number;
  onDone?: (job: Job) => void;
  onFailed?: (job: Job) => void;
  onSwitchProvider?: () => void;
  onRetried?: (newJob: Job) => void;
  onBack?: () => void;
  backLabel?: string;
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

const KIND_STAGES: Record<Job['kind'], string[]> = {
  add_posting: ['Fetching posting details', 'Extracting requirements', 'Indexing skills'],
  onboard: ['Reading your background', 'Reading target postings', 'Matching skills'],
  explore: ['Reading background & interests', 'Identifying matching paths', 'Drafting day-to-day specs'],
  plan: ['Finding free resources', 'Ordering modules', "Writing this week's blocks"],
  plan_rest: ['Structuring remaining modules', 'Balancing weekly workload', 'Finalizing learning trail'],
  generate_module: ['Selecting core concepts', 'Finding high-yield readings', 'Writing applied questions'],
  grade: ['Analyzing your response', 'Checking against rubric', 'Issuing proof verdict'],
  hint: ['Reviewing question context', 'Identifying sticking points', 'Formulating hints'],
  testout: ['Evaluating defense answers', 'Verifying skill mastery', 'Updating proof stamp'],
  watch: ['Checking field watch sources', 'Detecting market shifts', 'Summarizing changes'],
  positioning: ['Analyzing defended skills', 'Structuring resume bullets', 'Drafting interview kit'],
};

const LONG_ERROR_THRESHOLD = 120;

function formatElapsed(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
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
  steps: customSteps,
  resolveStage: customResolveStage,
  onDone,
  onFailed,
  onSwitchProvider,
  onRetried,
  onBack,
  backLabel = 'Back',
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
  const heading = title ?? (job ? KIND_LABELS[job.kind] : 'Scouting the trail.');

  const errorInfo =
    status === 'failed' || error
      ? summarizeError(job?.error || error || '')
      : null;

  const pauseInfo =
    status === 'paused' && job?.error
      ? summarizeError(job.error)
      : null;

  // Compact Mode (for banners, drawers, and tight cards)
  if (compact) {
    return (
      <section
        aria-live="polite"
        aria-label={heading}
        className={borderless ? 'w-full' : 'card-paper p-3.5'}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <span className="text-[13px] font-semibold text-ink truncate">
              {heading}
            </span>
            {status === 'paused' && <Tag tone="amber">Paused</Tag>}
            {status === 'failed' && <Tag tone="rose">Failed</Tag>}
            {status === 'cancelled' && <Tag tone="stone">Cancelled</Tag>}
            {status === 'done' && <Tag tone="sage">Done</Tag>}
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <span className="num-ui text-[12px] text-ink-muted">{elapsedText}</span>
            {isActive && (
              <button
                type="button"
                onClick={() => void handleCancel()}
                disabled={actionBusy !== null}
                className="btn-secondary !min-h-[28px] !text-[11px] !py-0 !px-2"
              >
                {actionBusy === 'cancel' ? 'Cancelling...' : 'Cancel'}
              </button>
            )}
          </div>
        </div>

        {/* Progress bar */}
        <div
          className="mt-2 h-1.5 w-full overflow-hidden rounded-[2px] bg-surface-muted"
          role="progressbar"
          aria-valuenow={pct}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label={heading}
        >
          <div
            className={`h-full w-full origin-left transition-transform duration-[280ms] ease-[cubic-bezier(0.22,1,0.36,1)] rounded-[2px] ${
              status === 'failed'
                ? 'bg-danger'
                : status === 'paused'
                  ? 'bg-warning'
                  : status === 'cancelled'
                    ? 'bg-border-strong'
                    : 'bg-accent'
            }`}
            style={{ transform: `scaleX(${Math.max(pct, isActive ? 8 : 0) / 100})` }}
          />
        </div>

        {job?.step && (
          <p className="mt-1.5 text-[12px] text-ink-muted truncate">
            {job.step}
          </p>
        )}

        {status === 'paused' && (
          <div className="mt-2.5">
            <Banner
              tone="warning"
              action={
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => void resume()}
                    className="btn-primary !min-h-[28px] !text-xs !py-0 !px-2"
                  >
                    Resume
                  </button>
                  <button
                    type="button"
                    onClick={handleSwitchProvider}
                    className="btn-secondary !min-h-[28px] !text-xs !py-0 !px-2"
                  >
                    Switch provider
                  </button>
                </div>
              }
            >
              <p className="text-[12px] font-medium text-ink">
                {pauseInfo?.summary || 'Paused because your AI provider reached a limit.'}
              </p>
            </Banner>
          </div>
        )}

        {(status === 'failed' || status === 'cancelled' || error) && (
          <div className="mt-2.5">
            <Banner
              tone={status === 'cancelled' && !error ? 'warning' : 'error'}
              action={
                (status === 'failed' || status === 'cancelled') && (
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => void handleRetry()}
                      disabled={actionBusy !== null}
                      className="btn-primary !min-h-[28px] !text-xs !py-0 !px-2"
                    >
                      {actionBusy === 'retry' ? 'Retrying...' : 'Retry'}
                    </button>
                    <button
                      type="button"
                      onClick={handleSwitchProvider}
                      className="btn-secondary !min-h-[28px] !text-xs !py-0 !px-2"
                    >
                      Switch provider
                    </button>
                  </div>
                )
              }
            >
              <p className="text-[12px] font-medium text-danger">{errorInfo?.summary || 'Cancelled.'}</p>
            </Banner>
          </div>
        )}

        {actionError && (
          <div className="mt-2">
            <Banner tone="error">{actionError}</Banner>
          </div>
        )}
      </section>
    );
  }

  // Full Waiting Screen Mode (matches contract Section 5(c))
  const stages = customSteps ?? (job ? (KIND_STAGES[job.kind] ?? ['Starting task', 'Processing trail', 'Completing work']) : ['Starting task', 'Processing trail', 'Completing work']);
  const stageIdx = customResolveStage
    ? customResolveStage(job)
    : status === 'done' || pct >= 100
      ? stages.length
      : pct >= 65
        ? 2
        : pct >= 25
          ? 1
          : 0;
  const isFailed = status === 'failed' || Boolean(error);
  const isPaused = status === 'paused';
  const isCancelled = status === 'cancelled';

  return (
    <div className="w-full anim-poster-enter">
      {/* Top full-bleed Atlas Cobalt status band */}
      <div className="bg-field-cobalt text-on-cobalt relative overflow-hidden px-5 lg:px-8 py-8">
        <div className="absolute right-0 bottom-0 pointer-events-none select-none opacity-40 hidden sm:block">
          <TrailPattern variant="contours" tone="cobalt" className="w-[320px] h-[220px]" />
        </div>
        <div className="max-w-[680px] mx-auto flex items-end justify-between gap-4 relative z-10">
          <div>
            <span className="text-[13px] text-on-cobalt-muted font-medium block mb-1">Waiting checkpoint</span>
            <h1 className="type-h1 text-on-cobalt">{heading}</h1>
          </div>
          <div className="bg-[#102F42] text-[#F6F2E9] num-ui text-lg px-3.5 py-1.5 rounded-[var(--radius-sm)] border border-[#286285]/50 shrink-0">
            {elapsedText}
          </div>
        </div>
      </div>

      {/* Checkpoint Card */}
      <div className="max-w-[680px] mx-auto px-5 lg:px-8 -mt-4 pb-10 relative z-20">
        <div className="card-paper p-6 space-y-6">
          {job?.step && (
            <p className="text-[14px] text-ink-muted">
              Current activity: <span className="text-ink font-medium">{job.step}</span>
            </p>
          )}

          {/* Connected vertical checkpoint list */}
          <div className="relative pl-2">
            <div className="space-y-6">
              {stages.map((label, idx) => {
                const isPassed = idx < stageIdx;
                const isCurrent = idx === stageIdx && !isFailed && !isPaused && !isCancelled;
                const state = isPassed ? 'done' : isCurrent ? 'active' : 'upcoming';
                const isLast = idx === stages.length - 1;

                return (
                  <div key={label} className="relative flex items-start gap-4">
                    {!isLast && (
                      <div
                        className={`absolute left-[11px] top-[22px] w-[2px] h-[calc(100%+8px)] ${
                          isPassed ? 'bg-field-pine' : 'bg-border'
                        }`}
                        aria-hidden="true"
                      />
                    )}

                    <WaypointSeal
                      state={state}
                      index={idx + 1}
                      size={24}
                      pulse={isPassed}
                      className="relative z-10"
                    />

                    <div className="pt-0.5">
                      <p
                        className={`text-[15px] ${
                          isPassed
                            ? 'text-ink-muted line-through decoration-border'
                            : isCurrent
                              ? 'font-semibold text-ink'
                              : 'text-ink-muted'
                        }`}
                      >
                        {label}
                      </p>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Progress fill bar */}
          <div
            className="h-1.5 w-full overflow-hidden rounded-[2px] bg-surface-muted"
            role="progressbar"
            aria-valuenow={pct}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label={heading}
          >
            <div
              className={`h-full w-full origin-left transition-transform duration-[280ms] ease-[cubic-bezier(0.22,1,0.36,1)] rounded-[2px] ${
                status === 'failed'
                  ? 'bg-danger'
                  : status === 'paused'
                    ? 'bg-warning'
                    : status === 'cancelled'
                      ? 'bg-border-strong'
                      : 'bg-accent'
              }`}
              style={{ transform: `scaleX(${Math.max(pct, isActive ? 8 : 0) / 100})` }}
            />
          </div>

          {/* Paused panel */}
          {isPaused && (
            <div className="bg-warning-bg text-warning-ink border-l-4 border-warning p-4 rounded-[var(--radius-sm)] space-y-3">
              <p className="font-semibold text-sm">Provider limit reached</p>
              <p className="text-xs break-words">
                {pauseInfo?.summary || 'Paused because your AI provider reached a rate or token limit.'}
              </p>
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => void resume()}
                  className="btn-primary !min-h-[36px] !text-xs !px-3"
                >
                  Resume
                </button>
                <button
                  type="button"
                  onClick={handleSwitchProvider}
                  className="btn-secondary !min-h-[36px] !text-xs !px-3"
                >
                  Switch AI provider
                </button>
              </div>
            </div>
          )}

          {/* Cancelled panel */}
          {isCancelled && (
            <div className="bg-surface-muted text-ink border-l-4 border-border-strong p-4 rounded-[var(--radius-sm)] space-y-3">
              <p className="font-semibold text-sm">Task cancelled</p>
              <p className="text-xs break-words">
                {errorInfo?.summary || 'This task was cancelled before completion.'}
              </p>
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => void handleRetry()}
                  disabled={actionBusy !== null}
                  className="btn-primary !min-h-[36px] !text-xs !px-3"
                >
                  {actionBusy === 'retry' ? 'Retrying...' : 'Retry'}
                </button>
                <button
                  type="button"
                  onClick={handleSwitchProvider}
                  className="btn-secondary !min-h-[36px] !text-xs !px-3"
                >
                  Switch AI provider
                </button>
              </div>
            </div>
          )}

          {/* Inline error panel (when failed) */}
          {isFailed && (
            <div className="bg-danger-bg text-danger-ink border-l-4 border-danger p-4 rounded-[var(--radius-sm)] space-y-3">
              <p className="font-semibold text-sm">Task halted</p>
              <p className="text-xs break-words">
                {errorInfo?.summary || job?.error || error || 'The task stopped unexpectedly.'}
              </p>
              {errorInfo?.details && errorInfo.details !== errorInfo.summary && (
                <details className="text-xs text-danger-ink/80 pt-1">
                  <summary className="cursor-pointer font-medium hover:underline">
                    Technical details
                  </summary>
                  <pre className="mt-1.5 p-2 bg-surface/50 rounded font-mono text-[11px] overflow-x-auto whitespace-pre-wrap break-all">
                    {errorInfo.details}
                  </pre>
                </details>
              )}
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => void handleRetry()}
                  disabled={actionBusy !== null}
                  className="btn-primary !min-h-[36px] !text-xs !px-3"
                >
                  {actionBusy === 'retry' ? 'Retrying...' : 'Try again'}
                </button>
                <button
                  type="button"
                  onClick={handleSwitchProvider}
                  className="btn-secondary !min-h-[36px] !text-xs !px-3"
                >
                  Switch AI provider
                </button>
              </div>
            </div>
          )}

          {/* Action error banner */}
          {actionError && (
            <div className="pt-2">
              <Banner tone="error">{actionError}</Banner>
            </div>
          )}

          {/* Footer row with Cancel, Back, & info */}
          <div className="pt-2 border-t border-border flex items-center justify-between">
            <div className="flex items-center gap-2">
              {onBack && (
                <button
                  type="button"
                  onClick={onBack}
                  className="btn-secondary !min-h-[38px] !text-sm"
                >
                  {backLabel}
                </button>
              )}
              {isActive && (
                <button
                  type="button"
                  onClick={() => void handleCancel()}
                  disabled={actionBusy !== null}
                  className="btn-secondary !min-h-[38px] !text-sm"
                >
                  {actionBusy === 'cancel' ? 'Cancelling...' : 'Cancel'}
                </button>
              )}
            </div>
            <div className="flex items-center gap-2 ml-auto">
              <p className="text-[12px] text-ink-muted">Runs 100% locally on your machine</p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
