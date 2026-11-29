import { useCallback, useEffect, useMemo, useState } from 'react';
import { getErrorMessage } from '../../api/client';
import {
  abandonSkillTest,
  formatVerdictLabel,
  getSkillTest,
  getSkillTestQuestionNumber,
  getSkillTestTotal,
  isConflictError,
  submitSkillTestAnswer,
  type SkillTest,
} from '../../api/skillTest';
import type { Job } from '../../api/types';
import { Banner } from '../../components/Banner';
import { Modal } from '../../components/Modal';
import { Tag } from '../../components/Tag';
import { QuestionCard } from '../../components/skill-test/QuestionCard';
import { VerdictBar } from '../../components/skill-test/VerdictBar';
import { saveDraft } from '../../lib/router';

export interface RunnerProps {
  initialTest: SkillTest;
  onSaveAndExit: () => void;
  onAbandoned: () => void;
  onCompleted: (completedTest: SkillTest) => void;
  onSwitchProvider: () => void;
}

export function Runner({
  initialTest,
  onSaveAndExit,
  onAbandoned,
  onCompleted,
  onSwitchProvider,
}: RunnerProps) {
  const [test, setTest] = useState<SkillTest>(initialTest);
  const [refreshing, setRefreshing] = useState(false);
  const [fetchError, setFetchError] = useState<string | null>(null);
  const [staleNotice, setStaleNotice] = useState<string | null>(null);

  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [answerJobId, setAnswerJobId] = useState<string | null>(null);
  const [pendingTurnIndex, setPendingTurnIndex] = useState<number | null>(null);

  const [confirmAbandonOpen, setConfirmAbandonOpen] = useState(false);
  const [abandoning, setAbandoning] = useState(false);
  const [abandonError, setAbandonError] = useState<string | null>(null);

  useEffect(() => {
    setTest(initialTest);
    setFetchError(null);
    setSubmitError(null);
    setStaleNotice(null);
    setAnswerJobId(null);
    setPendingTurnIndex(null);
  }, [initialTest]);

  const refreshTest = useCallback(
    async (testId: string): Promise<SkillTest | null> => {
      setRefreshing(true);
      setFetchError(null);
      try {
        const updated = await getSkillTest(testId);
        setTest(updated);
        if (updated.status === 'completed' || (updated.report && !updated.current_question)) {
          onCompleted(updated);
        }
        return updated;
      } catch (err) {
        setFetchError(getErrorMessage(err));
        return null;
      } finally {
        setRefreshing(false);
      }
    },
    [onCompleted],
  );

  // Sync with server on mount in case initialTest came from a lightweight summary or stale state
  useEffect(() => {
    if (!initialTest.current_question && initialTest.status === 'active') {
      void refreshTest(initialTest.id);
    }
  }, [initialTest.id, initialTest.current_question, initialTest.status, refreshTest]);

  const activeQuestion = useMemo(() => {
    if (test.current_question) return test.current_question;
    const nextUnanswered = test.turns.find((t) => t.answer === null || t.verdict === null);
    return nextUnanswered?.question ?? null;
  }, [test]);

  const totalQuestions = getSkillTestTotal(test);
  const questionNumber = getSkillTestQuestionNumber(test);

  const conceptLookup = useMemo(() => {
    const map = new Map(test.concepts.map((c) => [c.id, c]));
    return map;
  }, [test.concepts]);

  const lastAnsweredTurn = useMemo(() => {
    const answered = test.turns.filter((t) => t.verdict !== null);
    return answered.length > 0 ? answered[answered.length - 1] : null;
  }, [test.turns]);

  const handleAnswerSubmit = async (trimmedAnswer: string) => {
    if (!activeQuestion) return;
    const turnIndex = activeQuestion.index;
    setSubmitError(null);
    setStaleNotice(null);
    setSubmitting(true);
    try {
      const job = await submitSkillTestAnswer(test.id, turnIndex, trimmedAnswer);
      setPendingTurnIndex(turnIndex);
      setAnswerJobId(job.id);
    } catch (err) {
      if (isConflictError(err)) {
        setStaleNotice('This question was already submitted. Loaded the latest question.');
        await refreshTest(test.id);
      } else {
        setSubmitError(getErrorMessage(err));
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleJobDone = useCallback(async () => {
    if (pendingTurnIndex !== null) {
      saveDraft(`skill-test:${test.id}:turn:${pendingTurnIndex}`, null);
    }
    setAnswerJobId(null);
    setPendingTurnIndex(null);
    setSubmitError(null);
    await refreshTest(test.id);
  }, [pendingTurnIndex, refreshTest, test.id]);

  const handleJobRetried = useCallback((newJob: Job) => {
    setAnswerJobId(newJob.id);
  }, []);

  const handleConfirmAbandon = async () => {
    setAbandonError(null);
    setAbandoning(true);
    try {
      await abandonSkillTest(test.id);
      setConfirmAbandonOpen(false);
      onAbandoned();
    } catch (err) {
      setAbandonError(getErrorMessage(err));
    } finally {
      setAbandoning(false);
    }
  };

  const activeConcept = activeQuestion
    ? conceptLookup.get(activeQuestion.concept_id) ?? null
    : null;

  return (
    <div className="mx-auto max-w-[1040px] space-y-6">
      {/* Sticky runner header */}
      <div className="sticky top-14 z-20 -mx-6 border-b border-line bg-ground px-6 py-3 lg:top-0 lg:-mx-8 lg:px-8">
        <div className="mx-auto max-w-[680px] space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <span className="truncate text-[14px] font-medium text-ink">
                {test.skill_name}
              </span>
              <span className="tabular rounded-[4px] bg-raised px-2 py-0.5 text-[12px] font-medium text-ink-muted">
                Q{questionNumber}/{totalQuestions}
              </span>
              {activeQuestion && (
                <span className="tabular rounded-[4px] bg-raised px-2 py-0.5 text-[12px] font-medium text-ink-muted">
                  L{activeQuestion.difficulty}
                </span>
              )}
              {refreshing && (
                <span className="text-[12px] text-ink-muted">Updating...</span>
              )}
            </div>

            <div className="flex shrink-0 items-center gap-2">
              <button
                type="button"
                onClick={() => setConfirmAbandonOpen(true)}
                className="h-8 rounded-[8px] px-2.5 text-[13px] font-medium text-ink-muted transition-colors hover:bg-raised hover:text-ink"
              >
                End test
              </button>
              <button
                type="button"
                onClick={onSaveAndExit}
                className="h-8 rounded-[8px] border border-line bg-surface px-3 text-[13px] font-medium text-ink transition-colors hover:bg-raised"
              >
                Save and exit
              </button>
            </div>
          </div>

          <VerdictBar
            turns={test.turns}
            total={totalQuestions}
            currentIndex={questionNumber}
          />
        </div>
      </div>

      <div className="mx-auto max-w-[680px] space-y-4">
        {fetchError && (
          <Banner
            tone="error"
            action={
              <button
                type="button"
                onClick={() => void refreshTest(test.id)}
                className="rounded-[8px] border border-danger bg-surface px-3 py-1 text-[12px] font-medium text-danger hover:bg-danger-soft"
              >
                Retry
              </button>
            }
          >
            {fetchError}
          </Banner>
        )}

        {staleNotice && <Banner tone="info">{staleNotice}</Banner>}

        {/* Previous turn verdict strip for standard questions */}
        {activeQuestion &&
          activeQuestion.turn_kind === 'standard' &&
          lastAnsweredTurn?.verdict && (
            <div
              aria-live="polite"
              className="rounded-[8px] bg-raised px-3.5 py-2.5 text-[13px] text-ink-secondary space-y-1"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="tabular text-[12px] font-medium text-ink-muted">
                  Previous answer
                </span>
                <Tag
                  tone={
                    lastAnsweredTurn.verdict.status === 'correct'
                      ? 'sage'
                      : lastAnsweredTurn.verdict.status === 'partial'
                        ? 'amber'
                        : 'rose'
                  }
                >
                  {formatVerdictLabel(lastAnsweredTurn.verdict.status)}
                </Tag>
              </div>
              {lastAnsweredTurn.verdict.feedback && (
                <p className="leading-relaxed text-ink-secondary">
                  {lastAnsweredTurn.verdict.feedback}
                </p>
              )}
            </div>
          )}

        {activeQuestion ? (
          <QuestionCard
            testId={test.id}
            question={activeQuestion}
            questionNumber={questionNumber}
            totalQuestions={totalQuestions}
            concept={activeConcept}
            previousTurn={lastAnsweredTurn}
            submitting={submitting}
            activeJobId={answerJobId}
            submitError={submitError}
            onSubmit={handleAnswerSubmit}
            onJobDone={() => void handleJobDone()}
            onJobRetried={handleJobRetried}
            onSwitchProvider={onSwitchProvider}
          />
        ) : (
          <section className="rounded-[12px] border border-line bg-surface p-5 space-y-3">
            {test.status === 'completed' && test.report ? (
              <>
                <p className="text-[14px] text-ink">
                  All {totalQuestions} questions have been graded.
                </p>
                <button
                  type="button"
                  onClick={() => onCompleted(test)}
                  className="h-9 rounded-[8px] bg-accent px-4 text-[14px] font-medium text-on-accent hover:opacity-90"
                >
                  View report
                </button>
              </>
            ) : (
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="text-[14px] text-ink-muted">
                  {refreshing
                    ? 'Loading the next question...'
                    : 'No active question is loaded yet.'}
                </p>
                {!refreshing && (
                  <button
                    type="button"
                    onClick={() => void refreshTest(test.id)}
                    className="h-8 rounded-[8px] border border-line bg-surface px-3 text-[13px] font-medium text-ink hover:bg-raised"
                  >
                    Retry
                  </button>
                )}
              </div>
            )}
          </section>
        )}
      </div>

      <Modal
        open={confirmAbandonOpen}
        title="End this skill test"
        onClose={() => {
          if (!abandoning) setConfirmAbandonOpen(false);
        }}
      >
        <div className="space-y-4">
          <p className="text-[14px] leading-relaxed text-ink-secondary">
            Ending this test marks your current session as abandoned and discards unfinished progress. Use Save and exit if you want to resume later from question {questionNumber}.
          </p>
          {abandonError && (
            <Banner
              tone="error"
              action={
                <button
                  type="button"
                  disabled={abandoning}
                  onClick={() => void handleConfirmAbandon()}
                  className="rounded-[8px] border border-danger bg-surface px-3 py-1 text-[12px] font-medium text-danger hover:bg-danger-soft disabled:opacity-50"
                >
                  Retry
                </button>
              }
            >
              {abandonError}
            </Banner>
          )}
          <div className="flex flex-wrap items-center justify-end gap-2">
            <button
              type="button"
              disabled={abandoning}
              onClick={() => setConfirmAbandonOpen(false)}
              className="h-9 rounded-[8px] border border-line bg-surface px-4 text-[14px] font-medium text-ink hover:bg-raised disabled:opacity-50"
            >
              Keep going
            </button>
            <button
              type="button"
              disabled={abandoning}
              onClick={() => void handleConfirmAbandon()}
              className="h-9 rounded-[8px] bg-danger px-4 text-[14px] font-medium text-on-accent hover:opacity-90 disabled:opacity-50"
            >
              {abandoning ? 'Ending...' : 'End test'}
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
