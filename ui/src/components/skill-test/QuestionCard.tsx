import { useEffect, useState, type FormEvent, type KeyboardEvent } from 'react';
import {
  formatQuestionType,
  type ConceptSpec,
  type Question,
  type Turn,
} from '../../api/skillTest';
import type { Job } from '../../api/types';
import { loadDraft, saveDraft } from '../../lib/router';
import { safeExternalUrl } from '../../utils/url';
import { Banner } from '../Banner';
import { JobProgress } from '../JobProgress';
import { Tag } from '../Tag';

const MAX_ANSWER_CHARS = 2500;

export interface QuestionCardProps {
  testId: string;
  question: Question;
  questionNumber: number;
  totalQuestions: number;
  concept?: ConceptSpec | null;
  previousTurn?: Turn | null;
  submitting: boolean;
  activeJobId: string | null;
  submitError: string | null;
  onSubmit: (answer: string) => Promise<void> | void;
  onJobDone: (job: Job) => void;
  onJobRetried: (newJob: Job) => void;
  onSwitchProvider: () => void;
}

export function QuestionCard({
  testId,
  question,
  questionNumber,
  totalQuestions,
  concept,
  previousTurn,
  submitting,
  activeJobId,
  submitError,
  onSubmit,
  onJobDone,
  onJobRetried,
  onSwitchProvider,
}: QuestionCardProps) {
  const draftKey = `skill-test:${testId}:turn:${question.index}`;
  const [answer, setAnswer] = useState<string>(() => loadDraft<string>(draftKey, ''));
  const [validationError, setValidationError] = useState<string | null>(null);

  useEffect(() => {
    setAnswer(loadDraft<string>(draftKey, ''));
    setValidationError(null);
  }, [draftKey]);

  const handleChange = (nextValue: string) => {
    setAnswer(nextValue);
    saveDraft(draftKey, nextValue);
    if (validationError) {
      setValidationError(null);
    }
  };

  const trimmedLength = answer.trim().length;
  const charCount = answer.length;
  const isOverLimit = trimmedLength > MAX_ANSWER_CHARS || charCount > MAX_ANSWER_CHARS;
  const isBusy = submitting || Boolean(activeJobId);

  const attemptSubmit = () => {
    const trimmed = answer.trim();
    if (!trimmed) {
      setValidationError('Write an answer before submitting.');
      return;
    }
    if (trimmed.length > MAX_ANSWER_CHARS) {
      setValidationError(`Keep your answer within ${MAX_ANSWER_CHARS} characters.`);
      return;
    }
    setValidationError(null);
    void onSubmit(trimmed);
  };

  const handleFormSubmit = (e: FormEvent) => {
    e.preventDefault();
    attemptSubmit();
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && !isBusy) {
      e.preventDefault();
      attemptSubmit();
    }
  };

  const safeAnchor = safeExternalUrl(question.anchor_url || concept?.anchor_url);
  const isProbe = question.turn_kind === 'probe';
  const isCorrective = question.turn_kind === 'corrective';
  const isLastTurn = questionNumber >= totalQuestions;

  const priorFeedback = previousTurn?.verdict?.feedback?.trim() || '';
  const priorAnswer = previousTurn?.answer?.trim() || '';
  const priorMisconception = previousTurn?.verdict?.misconception?.trim() || '';

  return (
    <section
      aria-label={`Question ${questionNumber} of ${totalQuestions}`}
      className="card-paper space-y-5 p-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3.5">
        <div className="flex flex-wrap items-center gap-2">
          <Tag tone="stone">{formatQuestionType(question.q_type)}</Tag>
          {concept?.title && (
            <span className="text-[14px] font-medium text-ink-muted">{concept.title}</span>
          )}
        </div>

        <div className="flex items-center gap-2.5">
          <span className="num-ui rounded-[var(--radius-sm)] bg-surface-muted px-2.5 py-0.5 text-[12px] text-ink-muted">
            L{question.difficulty}
          </span>
          {safeAnchor && (
            <a
              href={safeAnchor}
              target="_blank"
              rel="noopener noreferrer"
              className="text-[13px] font-medium text-accent underline-offset-2 hover:underline"
            >
              {concept?.section_title ? `Source: ${concept.section_title}` : 'Open source'}
            </a>
          )}
        </div>
      </div>

      {isProbe && (
        <div
          role="note"
          aria-label="Checking reasoning"
          className="space-y-2 rounded-[var(--radius-md)] border border-danger/25 border-l-4 border-l-danger bg-danger-bg p-4"
        >
          <div className="flex items-center gap-2">
            <Tag tone="rose">Checking reasoning</Tag>
          </div>
          {priorFeedback && (
            <p className="text-[14px] leading-relaxed text-ink">{priorFeedback}</p>
          )}
          {priorAnswer && (
            <blockquote className="border-l-2 border-border-strong pl-3 text-[13px] leading-relaxed text-ink-muted">
              {priorAnswer}
            </blockquote>
          )}
          {!priorFeedback && !priorAnswer && (
            <p className="text-[14px] leading-relaxed text-ink-muted">
              This follow-up checks the reasoning behind your previous response.
            </p>
          )}
        </div>
      )}

      {isCorrective && (
        <div
          role="note"
          aria-label="Apply the fix"
          className="space-y-2 rounded-[var(--radius-md)] border border-border border-l-4 border-l-accent bg-surface-muted p-4"
        >
          <div className="flex items-center gap-2">
            <Tag tone="sky">Apply the fix</Tag>
          </div>
          {priorFeedback && (
            <p className="text-[14px] leading-relaxed text-ink">{priorFeedback}</p>
          )}
          {priorMisconception && priorMisconception !== priorFeedback && (
            <p className="text-[13px] leading-relaxed text-ink-muted">
              Focus area: {priorMisconception}
            </p>
          )}
          {!priorFeedback && !priorMisconception && (
            <p className="text-[14px] leading-relaxed text-ink-muted">
              Use the correction from the previous question in this new scenario.
            </p>
          )}
        </div>
      )}

      <div className="space-y-2">
        <p className="whitespace-pre-wrap text-[16px] leading-[1.6] text-ink">
          {question.prompt}
        </p>
      </div>

      {submitError && (
        <Banner
          tone="error"
          action={
            !isBusy && trimmedLength > 0 && !isOverLimit ? (
              <button
                type="button"
                onClick={attemptSubmit}
                className="btn-secondary min-h-[34px] border-danger px-3 text-[12px] text-danger"
              >
                Retry
              </button>
            ) : undefined
          }
        >
          {submitError}
        </Banner>
      )}
      {validationError && <Banner tone="warning">{validationError}</Banner>}

      <form onSubmit={handleFormSubmit} className="space-y-3.5">
        <div>
          <label htmlFor={`skill-test-answer-${question.id}`} className="sr-only">
            Your answer for question {questionNumber}
          </label>
          <textarea
            id={`skill-test-answer-${question.id}`}
            rows={6}
            value={answer}
            onChange={(e) => handleChange(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={isBusy}
            placeholder="Explain your answer clearly in your own words."
            className="min-h-[160px] w-full rounded-[var(--radius-md)] border border-border-strong bg-surface px-3.5 py-3 text-[15px] leading-relaxed text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none disabled:opacity-60"
          />
          <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[12px]">
            <span className="text-ink-muted">
              Press Ctrl+Enter or Cmd+Enter to submit.
            </span>
            <span
              className={`num-ui ${
                isOverLimit ? 'font-semibold text-danger' : 'text-ink-muted'
              }`}
            >
              {charCount}/{MAX_ANSWER_CHARS}
            </span>
          </div>
        </div>

        {activeJobId ? (
          <JobProgress
            jobId={activeJobId}
            title={
              isLastTurn
                ? 'Grading final answer and preparing report'
                : 'Grading answer and preparing next question'
            }
            onDone={onJobDone}
            onRetried={onJobRetried}
            onSwitchProvider={onSwitchProvider}
            compact
          />
        ) : (
          <div className="flex items-center justify-end">
            <button
              type="submit"
              disabled={isBusy || trimmedLength === 0 || isOverLimit}
              className="btn-primary"
            >
              {submitting
                ? 'Submitting...'
                : isLastTurn
                  ? 'Submit final answer'
                  : 'Submit answer'}
            </button>
          </div>
        )}
      </form>
    </section>
  );
}
