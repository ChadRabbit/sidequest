import { useEffect, useState, type FormEvent, type KeyboardEvent } from 'react';
import {
  formatQuestionType,
  type ConceptSpec,
  type Question,
  type Turn,
} from '../../api/skillTest';
import { loadDraft, saveDraft } from '../../lib/router';
import { safeExternalUrl } from '../../utils/url';
import { Banner } from '../Banner';
import { JobProgress } from '../JobProgress';
import { Tag } from '../Tag';
import type { Job } from '../../api/types';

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
      className="rise rounded-[12px] border border-line bg-surface p-5 space-y-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Tag tone="stone">{formatQuestionType(question.q_type)}</Tag>
          {concept?.title && (
            <span className="text-[13px] text-ink-muted">{concept.title}</span>
          )}
        </div>

        <div className="flex items-center gap-2">
          <span className="tabular rounded-[4px] bg-raised px-2 py-0.5 text-[12px] font-medium text-ink-muted">
            L{question.difficulty}
          </span>
          {safeAnchor && (
            <a
              href={safeAnchor}
              target="_blank"
              rel="noopener noreferrer"
              className="text-[12px] font-medium text-accent hover:underline underline-offset-2"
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
          className="rounded-[8px] border-l-2 border-danger bg-danger-soft p-3.5 space-y-2"
        >
          <div className="flex items-center gap-2">
            <Tag tone="rose">Checking reasoning</Tag>
          </div>
          {priorFeedback && (
            <p className="text-[13px] leading-relaxed text-ink">{priorFeedback}</p>
          )}
          {priorAnswer && (
            <blockquote className="border-l-2 border-line-strong pl-3 text-[13px] leading-relaxed text-ink-secondary">
              {priorAnswer}
            </blockquote>
          )}
          {!priorFeedback && !priorAnswer && (
            <p className="text-[13px] leading-relaxed text-ink-secondary">
              This follow-up checks the reasoning behind your previous response.
            </p>
          )}
        </div>
      )}

      {isCorrective && (
        <div
          role="note"
          aria-label="Apply the fix"
          className="rounded-[8px] border-l-2 border-accent bg-accent-soft p-3.5 space-y-2"
        >
          <div className="flex items-center gap-2">
            <Tag tone="sky">Apply the fix</Tag>
          </div>
          {priorFeedback && (
            <p className="text-[13px] leading-relaxed text-ink">{priorFeedback}</p>
          )}
          {priorMisconception && priorMisconception !== priorFeedback && (
            <p className="text-[12px] leading-relaxed text-ink-secondary">
              Focus area: {priorMisconception}
            </p>
          )}
          {!priorFeedback && !priorMisconception && (
            <p className="text-[13px] leading-relaxed text-ink-secondary">
              Use the correction from the previous question in this new scenario.
            </p>
          )}
        </div>
      )}

      <div className="space-y-2">
        <p className="text-[15px] leading-[1.6] text-ink whitespace-pre-wrap">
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
                className="rounded-[8px] border border-danger bg-surface px-3 py-1 text-[12px] font-medium text-danger hover:bg-danger-soft"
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

      <form onSubmit={handleFormSubmit} className="space-y-3">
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
            className="w-full rounded-[8px] border border-line bg-surface px-3 py-2 text-[14px] leading-relaxed text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none disabled:opacity-60"
          />
          <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[12px]">
            <span className="text-ink-muted">
              Press Ctrl+Enter or Cmd+Enter to submit.
            </span>
            <span
              className={`tabular ${
                isOverLimit ? 'font-medium text-danger' : 'text-ink-muted'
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
              className="h-9 rounded-[8px] bg-accent px-4 text-[14px] font-medium text-on-accent transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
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
