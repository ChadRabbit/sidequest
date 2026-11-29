import { useCallback, useEffect, useState } from 'react';
import {
  extractAttemptFromJob,
  getErrorMessage,
  getProof,
  startModuleTestout,
  submitModuleTestoutAnswer,
} from '../api/client';
import type { Attempt, Block, Job } from '../api/types';
import { Banner } from './Banner';
import { JobProgress } from './JobProgress';
import { Tag } from './Tag';

export interface TestoutPanelProps {
  moduleId: string;
  moduleTitle?: string;
  headerLabel?: string;
  onClose?: () => void;
  onCompleted?: (result: { passed: boolean; attempt: Attempt | null }) => void;
  onSwitchProvider?: () => void;
  nextLabel?: string;
  onNext?: () => void;
}

export function TestoutPanel({
  moduleId,
  moduleTitle,
  headerLabel = 'Test out',
  onClose,
  onCompleted,
  onSwitchProvider,
  nextLabel,
  onNext,
}: TestoutPanelProps) {
  const [block, setBlock] = useState<Block | null>(null);
  const [genJobId, setGenJobId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [answer, setAnswer] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [gradeJobId, setGradeJobId] = useState<string | null>(null);
  const [attempt, setAttempt] = useState<Attempt | null>(null);

  const loadTestout = useCallback(async () => {
    setLoading(true);
    setError(null);
    setBlock(null);
    setGenJobId(null);
    setGradeJobId(null);
    setAttempt(null);
    setAnswer('');

    try {
      const res = await startModuleTestout(moduleId);
      if (res.block) {
        setBlock(res.block);
      } else if (res.job) {
        setGenJobId(res.job.id);
      } else {
        setError('No test-out scenario is available for this module yet.');
      }
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [moduleId]);

  useEffect(() => {
    void loadTestout();
  }, [loadTestout]);

  const handleGenerateDone = useCallback(() => {
    setGenJobId(null);
    void loadTestout();
  }, [loadTestout]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = answer.trim();
    if (!trimmed) {
      setError('Write your answer before submitting.');
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      const job = await submitModuleTestoutAnswer(moduleId, trimmed);
      setGradeJobId(job.id);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleGradeDone = useCallback(
    async (job: Job) => {
      setGradeJobId(null);
      let resolved = extractAttemptFromJob(job);
      if (!resolved && block) {
        try {
          const proof = await getProof();
          const matching = proof.attempts
            .filter((a) => a.block_id === block.id)
            .sort((a, b) => b.created_at.localeCompare(a.created_at));
          resolved = matching[0] ?? null;
        } catch {
          // Non-fatal fallback
        }
      }
      setAttempt(resolved);
      const passed = resolved ? resolved.passed : Boolean(job.result?.passed);
      onCompleted?.({ passed, attempt: resolved });
    },
    [block, onCompleted],
  );

  const criterionLookup = new Map((block?.rubric.criteria ?? []).map((c) => [c.id, c]));

  return (
    <div className="space-y-4 text-ink">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
        <div className="flex flex-wrap items-center gap-2">
          <Tag tone="sky">{headerLabel}</Tag>
          {block && (
            <Tag tone={block.grounded ? 'sage' : 'amber'}>
              {block.grounded ? 'Passing = Defended' : 'Passing = Self-check'}
            </Tag>
          )}
        </div>
        {moduleTitle && (
          <span className="text-[12px] font-medium text-ink-muted">{moduleTitle}</span>
        )}
      </div>

      {loading && (
        <p className="text-[14px] text-ink-muted">Loading test-out scenario...</p>
      )}

      {genJobId && (
        <JobProgress
          jobId={genJobId}
          title="Preparing scenario before test-out"
          onDone={handleGenerateDone}
          onSwitchProvider={onSwitchProvider}
        />
      )}

      {error && <Banner tone="error">{error}</Banner>}

      {block && (
        <div className="space-y-4">
          <div className="space-y-1.5">
            <p className="text-[12px] font-medium text-ink-muted">
              {block.title || 'Applied Scenario'}
            </p>
            <p className="text-[14px] leading-relaxed text-ink">{block.prompt}</p>
          </div>

          {block.rubric.criteria.length > 0 && (
            <details className="rounded-[8px] border border-line bg-raised px-3.5 py-2.5 text-[13px] text-ink-muted">
              <summary className="cursor-pointer font-medium text-ink">
                What a good answer covers ({block.rubric.criteria.length} criteria)
              </summary>
              <ul className="mt-2 list-disc space-y-1 pl-4 text-ink-secondary">
                {block.rubric.criteria.map((c, idx) => (
                  <li key={idx}>
                    {c.text}
                    {c.must ? '' : ' (optional)'}
                  </li>
                ))}
              </ul>
            </details>
          )}

          {!attempt && (
            <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
              <div>
                <label htmlFor="testout-answer" className="sr-only">
                  Your answer
                </label>
                <textarea
                  id="testout-answer"
                  rows={5}
                  value={answer}
                  onChange={(e) => setAnswer(e.target.value)}
                  disabled={Boolean(gradeJobId) || submitting}
                  placeholder="Answer directly in your own words. Passing skips this module and updates your skill proof."
                  className="w-full rounded-[8px] border border-line bg-surface px-3 py-2 text-[14px] leading-relaxed text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none disabled:opacity-60"
                />
              </div>

              <div className="flex flex-wrap items-center justify-end gap-2">
                {onNext && nextLabel && (
                  <button
                    type="button"
                    onClick={onNext}
                    disabled={Boolean(gradeJobId)}
                    className="rounded-[8px] border border-line bg-surface px-3.5 py-2 text-[13px] font-medium text-ink hover:bg-raised disabled:opacity-40 transition-colors"
                  >
                    Skip module
                  </button>
                )}
                <button
                  type="submit"
                  disabled={submitting || Boolean(gradeJobId)}
                  className="rounded-[8px] bg-accent px-4 py-2 text-[14px] font-medium text-on-accent hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40 transition-opacity"
                >
                  {submitting ? 'Submitting...' : 'Submit test-out'}
                </button>
              </div>
            </form>
          )}

          {gradeJobId && (
            <JobProgress
              jobId={gradeJobId}
              title="Grading your test-out answer"
              onDone={(job) => void handleGradeDone(job)}
              onSwitchProvider={onSwitchProvider}
            />
          )}

          {attempt && (
            <div
              aria-live="polite"
              className="space-y-3 rounded-[8px] border border-line bg-raised p-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Tag tone={attempt.passed ? 'sage' : 'rose'}>
                  {attempt.passed
                    ? 'Passed — module completed'
                    : 'Not met yet — keep module in plan'}
                </Tag>
              </div>

              <p className="text-[14px] leading-relaxed text-ink">{attempt.feedback}</p>

              {attempt.results.length > 0 && (
                <ul className="space-y-2 border-t border-line pt-2.5">
                  {attempt.results.map((r, idx) => {
                    const criterion = criterionLookup.get(r.criterion_id);
                    const criterionText = r.text || criterion?.text || 'Criterion';
                    return (
                      <li key={idx} className="space-y-0.5 text-[12px]">
                        <div className="flex flex-wrap items-center gap-2">
                          <Tag tone={r.met ? 'sage' : 'rose'}>
                            {r.met ? 'Met' : 'Not met'}
                          </Tag>
                          <span className="font-medium text-ink">{criterionText}</span>
                        </div>
                        {r.note && <p className="pl-1 text-ink-muted">{r.note}</p>}
                      </li>
                    );
                  })}
                </ul>
              )}

              <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
                {!attempt.passed && (
                  <button
                    type="button"
                    onClick={() => setAttempt(null)}
                    className="rounded-[8px] border border-line bg-surface px-3.5 py-1.5 text-[13px] font-medium text-ink hover:bg-raised transition-colors"
                  >
                    Try again
                  </button>
                )}
                {onNext && nextLabel ? (
                  <button
                    type="button"
                    onClick={onNext}
                    className="rounded-[8px] bg-accent px-4 py-1.5 text-[13px] font-medium text-on-accent hover:opacity-90 transition-opacity"
                  >
                    {nextLabel}
                  </button>
                ) : (
                  onClose && (
                    <button
                      type="button"
                      onClick={onClose}
                      className="rounded-[8px] border border-line bg-surface px-3.5 py-1.5 text-[13px] font-medium text-ink hover:bg-raised transition-colors"
                    >
                      Done
                    </button>
                  )
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
