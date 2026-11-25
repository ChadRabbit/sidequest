import { useCallback, useEffect, useState } from 'react';
import {
  deferBlock,
  extractAttemptFromJob,
  getBlockHelp,
  getErrorMessage,
  getPlan,
  getProof,
  getRetrievalCard,
  getToday,
  startBlock,
  submitBlockAnswer,
} from '../api/client';
import {
  PROOF_STATUS_LABELS,
  type Attempt,
  type BlockHelpResponse,
  type Job,
  type PlanResponse,
  type RetrievalCard,
  type TodayCard,
  type TodayMinutes,
} from '../api/types';
import { JobProgress } from '../components/JobProgress';
import { navigate } from '../lib/router';
import { Tag } from '../components/Tag';
import { blockStatusTone, proofStatusTone } from '../components/tagTones';
import { formatMinutes, formatShortDate, safeExternalUrl } from '../utils/url';

interface TodayViewProps {
  activeJob?: Job | null;
  planVersion?: number | null;
  onOpenUpdates?: () => void;
  onSwitchProvider: () => void;
}

const MINUTE_OPTIONS: TodayMinutes[] = [20, 45, 90];

interface TodayBlockCardProps {
  card: TodayCard;
  onRefresh: () => Promise<void>;
  onSwitchProvider: () => void;
}

function TodayBlockCard({ card, onRefresh, onSwitchProvider }: TodayBlockCardProps) {
  const { block } = card;
  const [answer, setAnswer] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [deferring, setDeferring] = useState(false);
  const [gradeJobId, setGradeJobId] = useState<string | null>(null);
  const [latestAttempt, setLatestAttempt] = useState<Attempt | null>(null);
  const [cardError, setCardError] = useState<string | null>(null);

  const [helpData, setHelpData] = useState<BlockHelpResponse | null>(null);
  const [loadingHelp, setLoadingHelp] = useState(false);
  const [showDrill, setShowDrill] = useState(false);

  const safeUrl = safeExternalUrl(block.url);
  const showHelpTrigger = block.attempts >= 2 || block.escape_stage >= 1;

  const handleOpenResource = () => {
    if (block.status === 'todo') {
      void startBlock(block.id).then(() => onRefresh()).catch(() => {});
    }
  };

  const handleSubmitAnswer = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = answer.trim();
    if (!trimmed) {
      setCardError('Write your answer before submitting.');
      return;
    }
    setCardError(null);
    setSubmitting(true);
    try {
      const job = await submitBlockAnswer(block.id, trimmed);
      setGradeJobId(job.id);
    } catch (err) {
      setCardError(getErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleGradeDone = useCallback(
    async (job: Job) => {
      setGradeJobId(null);
      let attempt = extractAttemptFromJob(job);
      if (!attempt) {
        try {
          const proof = await getProof();
          const matching = proof.attempts
            .filter((a) => a.block_id === block.id)
            .sort((a, b) => b.created_at.localeCompare(a.created_at));
          attempt = matching[0] ?? null;
        } catch {
          // Non-fatal; still refresh Today state.
        }
      }
      if (attempt) {
        setLatestAttempt(attempt);
      }
      await onRefresh();
    },
    [block.id, onRefresh],
  );

  const handleDefer = async () => {
    setCardError(null);
    setDeferring(true);
    try {
      await deferBlock(block.id);
      await onRefresh();
    } catch (err) {
      setCardError(getErrorMessage(err));
    } finally {
      setDeferring(false);
    }
  };

  const handleLoadHelp = async () => {
    setCardError(null);
    setLoadingHelp(true);
    try {
      const data = await getBlockHelp(block.id);
      setHelpData({
        worked_example: data.worked_example || block.worked_example || undefined,
        drill_prompt: data.drill_prompt || block.drill_prompt || undefined,
      });
    } catch (err) {
      setCardError(getErrorMessage(err));
    } finally {
      setLoadingHelp(false);
    }
  };

  const criterionLookup = new Map(block.rubric.criteria.map((c) => [c.id, c]));

  return (
    <article className="space-y-4 rounded-lg border border-line bg-surface p-5">
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <Tag tone={proofStatusTone(card.proof_label)}>
            {PROOF_STATUS_LABELS[card.proof_label]}
          </Tag>
          <Tag tone="stone">{formatMinutes(block.minutes, block.minutes_measured)}</Tag>
          {block.status !== 'todo' && (
            <Tag tone={blockStatusTone(block.status)}>{block.status.replace('_', ' ')}</Tag>
          )}
          {block.attempts > 0 && (
            <span className="text-xs text-ink-faint">
              {block.attempts} {block.attempts === 1 ? 'attempt' : 'attempts'}
            </span>
          )}
        </div>

        <h2 className="text-xl font-medium leading-snug text-ink">{block.title}</h2>

        <p className="text-xs text-ink-muted">
          <span className="font-medium text-ink">{card.module_title}</span>
          {card.resource_title ? ` · ${card.resource_title}` : ''}
        </p>

        {card.why && <p className="text-sm leading-relaxed text-ink-muted">{card.why}</p>}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-line bg-canvas p-3">
        <div className="min-w-0 flex-1 space-y-0.5">
          <p className="text-xs font-medium uppercase tracking-wide text-ink-faint">Done when</p>
          <p className="text-sm text-ink">{card.done_when}</p>
        </div>

        {safeUrl ? (
          <a
            href={safeUrl}
            target="_blank"
            rel="noopener noreferrer"
            onClick={handleOpenResource}
            className="inline-flex shrink-0 items-center gap-1 rounded-md border border-ink bg-ink px-3.5 py-1.5 text-xs font-medium text-canvas hover:opacity-90"
          >
            Open
            <span aria-hidden="true">↗</span>
          </a>
        ) : (
          <span className="text-xs text-ink-faint">No external link</span>
        )}
      </div>

      {block.concepts.length > 0 && (
        <div className="flex flex-wrap gap-1.5" aria-label="Key concepts">
          {block.concepts.map((concept) => (
            <Tag key={concept} tone="stone">
              {concept}
            </Tag>
          ))}
        </div>
      )}

      <div className="space-y-3 border-t border-line pt-4">
        <div className="space-y-1">
          <p className="text-xs font-medium uppercase tracking-wide text-ink-faint">
            Applied check
          </p>
          <p className="text-sm leading-relaxed text-ink">{block.prompt}</p>
        </div>

        {block.rubric.criteria.length > 0 && (
          <details className="rounded-md border border-line bg-canvas/70 px-3 py-2 text-xs text-ink-muted">
            <summary className="cursor-pointer font-medium text-ink">
              Rubric ({block.rubric.criteria.length} criteria)
            </summary>
            <ul className="mt-2 list-disc space-y-1 pl-4">
              {block.rubric.criteria.map((c) => (
                <li key={c.id}>
                  {c.text}
                  {c.must ? '' : ' (optional)'}
                </li>
              ))}
            </ul>
          </details>
        )}

        {showHelpTrigger && !helpData && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[#f2dca8] bg-[#fdf3df] p-3 text-xs text-[#854d0e]">
            <span>Stuck after {block.attempts} tries? Walk through an example first.</span>
            <button
              type="button"
              onClick={() => void handleLoadHelp()}
              disabled={loadingHelp}
              className="rounded-md border border-[#854d0e] bg-surface px-3 py-1 font-medium text-[#854d0e] hover:bg-[#fdf3df] disabled:opacity-50"
            >
              {loadingHelp ? 'Loading...' : 'See a worked example'}
            </button>
          </div>
        )}

        {helpData && (
          <div className="space-y-3 rounded-md border border-line-strong bg-subtle/70 p-3.5 text-sm">
            {helpData.worked_example && (
              <div className="space-y-1">
                <p className="text-xs font-medium uppercase tracking-wide text-ink-faint">
                  Worked example
                </p>
                <p className="whitespace-pre-wrap leading-relaxed text-ink">
                  {helpData.worked_example}
                </p>
              </div>
            )}

            {helpData.drill_prompt && (
              <div className="border-t border-line pt-2.5">
                {!showDrill ? (
                  <button
                    type="button"
                    onClick={() => setShowDrill(true)}
                    className="rounded-md border border-line-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-canvas"
                  >
                    Show smaller drill prompt
                  </button>
                ) : (
                  <div className="space-y-1">
                    <p className="text-xs font-medium uppercase tracking-wide text-ink-faint">
                      Smaller drill
                    </p>
                    <p className="whitespace-pre-wrap leading-relaxed text-ink">
                      {helpData.drill_prompt}
                    </p>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        <form onSubmit={(e) => void handleSubmitAnswer(e)} className="space-y-3">
          <div>
            <label htmlFor={`answer-${block.id}`} className="sr-only">
              Your answer for {block.title}
            </label>
            <textarea
              id={`answer-${block.id}`}
              rows={5}
              value={answer}
              onChange={(e) => setAnswer(e.target.value)}
              disabled={Boolean(gradeJobId)}
              placeholder="Write your answer in your own words. Focus on concrete trade-offs and decisions."
              className="w-full rounded-md border border-line-strong bg-canvas px-3 py-2 text-sm leading-relaxed text-ink placeholder:text-ink-faint disabled:opacity-60"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <button
              type="button"
              onClick={() => void handleDefer()}
              disabled={deferring || Boolean(gradeJobId)}
              className="rounded-md border border-line-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink-muted hover:bg-subtle hover:text-ink disabled:opacity-45"
            >
              {deferring ? 'Deferring...' : 'Defer'}
            </button>

            <button
              type="submit"
              disabled={submitting || Boolean(gradeJobId)}
              className="rounded-md border border-ink bg-ink px-4 py-1.5 text-sm font-medium text-canvas hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
            >
              {submitting ? 'Submitting...' : 'Submit'}
            </button>
          </div>
        </form>

        {gradeJobId && (
          <JobProgress
            jobId={gradeJobId}
            title="Grading against the rubric"
            onDone={(job) => void handleGradeDone(job)}
            onSwitchProvider={onSwitchProvider}
          />
        )}

        {cardError && (
          <p role="alert" className="text-sm text-[#991b1b]">
            {cardError}
          </p>
        )}

        {latestAttempt && (
          <div
            aria-live="polite"
            className="space-y-3 rounded-md border border-line bg-canvas p-3.5"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <Tag tone={latestAttempt.passed ? 'sage' : 'rose'}>
                {latestAttempt.passed ? 'Passed' : 'Not met yet'}
              </Tag>
              {latestAttempt.model && (
                <span className="text-xs text-ink-faint">{latestAttempt.model}</span>
              )}
            </div>

            <p className="text-sm leading-relaxed text-ink">{latestAttempt.feedback}</p>

            {latestAttempt.results.length > 0 && (
              <ul className="space-y-2 border-t border-line pt-2.5">
                {latestAttempt.results.map((r) => {
                  const criterion = criterionLookup.get(r.criterion_id);
                  return (
                    <li key={r.criterion_id} className="space-y-0.5 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <Tag tone={r.met ? 'sage' : 'rose'}>
                          {r.met ? 'Met' : 'Not met'}
                        </Tag>
                        <span className="font-medium text-ink">
                          {criterion ? criterion.text : r.criterion_id}
                        </span>
                      </div>
                      {r.note && <p className="pl-1 text-ink-muted">{r.note}</p>}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}
      </div>
    </article>
  );
}

export function TodayView({
  planVersion,
  onSwitchProvider,
}: TodayViewProps) {
  const hasPlan = planVersion != null;
  const onStartOnboarding = () => navigate('start');
  const onGoToPlan = () => navigate('plan');
  const [minutes, setMinutes] = useState<TodayMinutes>(45);
  const [lowEnergy, setLowEnergy] = useState(false);
  const [cards, setCards] = useState<TodayCard[]>([]);
  const [planMeta, setPlanMeta] = useState<PlanResponse | null>(null);
  const [retrieval, setRetrieval] = useState<RetrievalCard | null>(null);
  const [retrievalDismissed, setRetrievalDismissed] = useState(false);
  const [retrievalDraft, setRetrievalDraft] = useState('');
  const [loading, setLoading] = useState(hasPlan);
  const [error, setError] = useState<string | null>(null);

  const loadToday = useCallback(async () => {
    if (!hasPlan) return;
    setLoading(true);
    setError(null);
    try {
      const [todayCards, planRes] = await Promise.all([
        getToday(minutes, lowEnergy),
        getPlan().catch(() => null),
      ]);
      setCards(todayCards);
      if (planRes) setPlanMeta(planRes);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [hasPlan, minutes, lowEnergy]);

  useEffect(() => {
    if (hasPlan) {
      void loadToday();
    }
  }, [hasPlan, loadToday]);

  // Fetch optional retrieval card once when Today mounts with a plan
  useEffect(() => {
    if (!hasPlan) return;
    let active = true;
    void getRetrievalCard()
      .then((card) => {
        if (active) setRetrieval(card);
      })
      .catch(() => {
        // Optional drill; ignore errors quietly
      });
    return () => {
      active = false;
    };
  }, [hasPlan]);

  if (!hasPlan) {
    return (
      <section aria-labelledby="today-empty-heading" className="rounded-lg border border-line bg-surface p-6">
        <h1 id="today-empty-heading" className="text-2xl font-medium text-ink">
          No plan yet
        </h1>
        <div className="mt-3 space-y-2 text-sm leading-relaxed text-ink-muted">
          <p>
            Give Sidequest your background, the role you want, and 1 to 5 real job postings.
          </p>
          <p>
            It builds a weekly plan that fits your hours and serves one focused block at a time
            with an exact source link.
          </p>
          <p>
            Nothing counts as done until you answer a scenario check against a clear rubric.
          </p>
        </div>
        <div className="mt-5">
          <button
            type="button"
            onClick={onStartOnboarding}
            className="rounded-md border border-ink bg-ink px-4 py-2 text-sm font-medium text-canvas hover:opacity-90"
          >
            Build your plan
          </button>
        </div>
      </section>
    );
  }

  const totalMinutesShown = Math.round(cards.reduce((sum, c) => sum + c.block.minutes, 0));
  const currentSprint = planMeta?.plan?.sprints.find((s) => s.locked) ?? planMeta?.plan?.sprints[0];
  const hoursThisWeek = planMeta?.profile?.hours_per_week;
  const retrievalSafeUrl = safeExternalUrl(retrieval?.url);

  return (
    <section aria-labelledby="today-heading" className="space-y-5">
      <header className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <h1 id="today-heading" className="text-2xl font-medium text-ink">
              Today
            </h1>
            <p className="mt-0.5 text-sm text-ink-muted">
              {planMeta?.profile?.role
                ? `Goal: ${planMeta.profile.role}`
                : currentSprint
                  ? `Sprint ${currentSprint.index} · ${currentSprint.start} to ${currentSprint.end}`
                  : 'One focused block at a time'}
            </p>
          </div>
          <div className="text-xs text-ink-faint">
            {hoursThisWeek
              ? `${hoursThisWeek} h/week pace`
              : totalMinutesShown > 0
                ? `${totalMinutesShown} min queued`
                : null}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-surface p-3">
          <div className="flex items-center gap-1.5" role="group" aria-label="Time available">
            <span className="mr-1 text-xs text-ink-faint">Time</span>
            {MINUTE_OPTIONS.map((opt) => (
              <button
                key={opt}
                type="button"
                aria-pressed={minutes === opt}
                onClick={() => setMinutes(opt)}
                className={`rounded-md border px-2.5 py-1 text-xs font-medium transition-colors ${
                  minutes === opt
                    ? 'border-ink bg-ink text-canvas'
                    : 'border-line bg-canvas text-ink hover:bg-subtle'
                }`}
              >
                {opt}m
              </button>
            ))}
          </div>

          <button
            type="button"
            aria-pressed={lowEnergy}
            onClick={() => setLowEnergy((v) => !v)}
            className={`rounded-md border px-3 py-1 text-xs font-medium transition-colors ${
              lowEnergy
                ? 'border-[#f2dca8] bg-[#fdf3df] text-[#854d0e]'
                : 'border-line bg-canvas text-ink-muted hover:bg-subtle hover:text-ink'
            }`}
          >
            {lowEnergy ? 'Low energy: On' : 'Low energy'}
          </button>
        </div>
      </header>

      {/* Small optional retrieval card above the block */}
      {retrieval && !retrievalDismissed && (
        <aside
          aria-label="Quick retrieval drill"
          className="space-y-2.5 rounded-lg border border-line bg-subtle/60 p-4"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <Tag tone={retrieval.source === 'weakness' ? 'amber' : 'sky'}>
                {retrieval.source === 'weakness' ? 'Weakness drill' : 'Spaced review'}
              </Tag>
              <span className="text-xs text-ink-muted">
                {retrieval.module_title ? `${retrieval.module_title} · ` : ''}
                {retrieval.title}
              </span>
              {retrieval.passed_on && (
                <span className="text-[11px] text-ink-faint">
                  Passed {formatShortDate(retrieval.passed_on)}
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={() => setRetrievalDismissed(true)}
              className="text-xs text-ink-faint underline hover:text-ink"
            >
              Dismiss
            </button>
          </div>

          {retrieval.weakness_text && (
            <p className="text-xs text-ink-muted">
              Missed earlier: {retrieval.weakness_text}
            </p>
          )}

          <p className="text-sm leading-relaxed text-ink">
            {retrieval.drill_prompt || retrieval.prompt}
          </p>

          <details className="text-xs text-ink-muted">
            <summary className="cursor-pointer font-medium text-ink hover:underline">
              Quick scratchpad (optional)
            </summary>
            <textarea
              rows={2}
              value={retrievalDraft}
              onChange={(e) => setRetrievalDraft(e.target.value)}
              placeholder="Recall from memory before opening your notes..."
              className="mt-2 w-full rounded-md border border-line-strong bg-surface px-2.5 py-1.5 text-sm text-ink placeholder:text-ink-faint"
            />
          </details>

          <div className="flex flex-wrap items-center justify-between gap-2">
            {retrievalSafeUrl ? (
              <a
                href={retrievalSafeUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="text-xs text-ink-muted underline decoration-line-strong underline-offset-2 hover:text-ink"
              >
                Review source ↗
              </a>
            ) : (
              <span />
            )}
            <button
              type="button"
              onClick={() => setRetrievalDismissed(true)}
              className="rounded-md border border-line-strong bg-surface px-2.5 py-1 text-xs font-medium text-ink hover:bg-canvas"
            >
              Done with recall
            </button>
          </div>
        </aside>
      )}

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-[#f2ccc9] bg-[#fbeae9] p-3.5 text-sm text-[#991b1b]"
        >
          {error}
        </div>
      )}

      {loading ? (
        <div className="rounded-lg border border-line bg-surface p-6 text-sm text-ink-muted">
          Loading today&apos;s blocks...
        </div>
      ) : cards.length === 0 ? (
        <div className="rounded-lg border border-line bg-surface p-6 text-sm text-ink-muted">
          <p className="font-medium text-ink">Nothing left in this sitting.</p>
          <p className="mt-1">
            Check your full plan to rebalance upcoming sprints or inspect modules still generating.
          </p>
          <button
            type="button"
            onClick={onGoToPlan}
            className="mt-4 rounded-md border border-line-strong bg-canvas px-3.5 py-1.5 text-xs font-medium text-ink hover:bg-subtle"
          >
            View plan
          </button>
        </div>
      ) : (
        <div className="space-y-4">
          {cards.map((card) => (
            <TodayBlockCard
              key={card.block.id}
              card={card}
              onRefresh={loadToday}
              onSwitchProvider={onSwitchProvider}
            />
          ))}
        </div>
      )}
    </section>
  );
}
