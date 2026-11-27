import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  deferBlock,
  extractAttemptFromJob,
  getBlockHelp,
  getErrorMessage,
  getHome,
  getPlan,
  getProof,
  getRetrievalCard,
  getSkills,
  getToday,
  startBlock,
  submitBlockAnswer,
  useJob,
} from '../api/client';
import type {
  Attempt,
  Block,
  BlockHelpResponse,
  BlockStatus,
  HomeSummary,
  Job,
  PlanResponse,
  ProofStatus,
  RetrievalCard,
  SkillState,
  TodayCard,
  TodayMinutes,
  UpNext,
} from '../api/types';
import { Banner } from '../components/Banner';
import { JobProgress } from '../components/JobProgress';
import { Tag } from '../components/Tag';
import { blockStatusTone, proofStatusTone } from '../components/tagTones';
import { PROOF_LABEL, PROOF_MEANING, formatDay, hostOf } from '../lib/labels';
import { loadDraft, navigate, saveDraft } from '../lib/router';
import { formatMinutes, formatShortDate, safeExternalUrl } from '../utils/url';

interface TodayViewProps {
  activeJob?: Job | null;
  planVersion?: number | null;
  onOpenUpdates?: () => void;
  onSwitchProvider: () => void;
}

const MINUTE_OPTIONS: TodayMinutes[] = [20, 45, 90];

const BLOCK_STATUS_TEXT: Record<BlockStatus, string> = {
  todo: 'Not started',
  in_progress: 'In progress',
  passed: 'Passed',
  deferred: 'Deferred',
};

function currentIsoWeekKey(weekStart?: string | null): string {
  if (weekStart) return weekStart.slice(0, 10);
  const now = new Date();
  const day = now.getDay();
  const diffToMonday = day === 0 ? -6 : 1 - day;
  const monday = new Date(now.getFullYear(), now.getMonth(), now.getDate() + diffToMonday);
  return monday.toISOString().slice(0, 10);
}

function isRecallDismissedForWeek(weekKey: string): boolean {
  try {
    return window.localStorage.getItem(`sq:recall-dismissed:${weekKey}`) === '1';
  } catch {
    return false;
  }
}

function dismissRecallForWeek(weekKey: string): void {
  try {
    window.localStorage.setItem(`sq:recall-dismissed:${weekKey}`, '1');
  } catch {
    // localStorage unavailable: fall back to in-memory state only
  }
}

function extractBlockFromJob(job: Job): Block | null {
  const res = job.result;
  if (!res || typeof res !== 'object') return null;
  const candidate = res.block;
  if (
    candidate &&
    typeof candidate === 'object' &&
    typeof (candidate as Record<string, unknown>).id === 'string' &&
    typeof (candidate as Record<string, unknown>).attempts === 'number'
  ) {
    return candidate as Block;
  }
  return null;
}

function buildCardFromPlan(blockId: string, planMeta: PlanResponse | null): TodayCard | null {
  if (!planMeta?.blocks) return null;
  const block = planMeta.blocks.find((b) => b.id === blockId);
  if (!block) return null;
  const mod = planMeta.modules.find((m) => m.id === block.module_id);
  const res = mod ? planMeta.resources.find((r) => r.id === mod.resource_id) : undefined;
  const matchingGaps = (mod?.skills ?? [])
    .map((sid) => planMeta.gaps.find((g) => g.skill_id === sid))
    .filter((g): g is NonNullable<typeof g> => Boolean(g));
  const bestGap = matchingGaps.sort((a, b) => b.posting_count - a.posting_count)[0];
  const why =
    bestGap && bestGap.total_postings > 0
      ? `Asked by ${bestGap.posting_count} of your ${bestGap.total_postings} target jobs`
      : '';
  const mustCount =
    block.rubric.criteria.filter((c) => c.must).length || block.rubric.criteria.length;
  const proofLabel: ProofStatus = block.grounded ? 'defended' : 'self_check';
  return {
    block,
    module_title: mod?.title ?? '',
    resource_title: res?.title ?? '',
    why,
    done_when: `Answer one scenario question that meets ${mustCount} criteria`,
    proof_label: proofLabel,
  };
}

function sameName(a: string, b: string): boolean {
  const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  const x = norm(a);
  const y = norm(b);
  return x === y || x.includes(y) || y.includes(x);
}

function findNextWeekFirstBlock(planMeta: PlanResponse | null, currentSprintIndex: number | null): Block | null {
  if (!planMeta?.plan || !planMeta.blocks) return null;
  const sprints = planMeta.plan.sprints;
  if (sprints.length === 0) return null;
  const blockById = new Map(planMeta.blocks.map((b) => [b.id, b]));

  const currentIdx =
    currentSprintIndex != null
      ? sprints.findIndex((s) => s.index === currentSprintIndex)
      : sprints.findIndex((s) => s.locked);
  const startFrom = currentIdx >= 0 ? currentIdx + 1 : 1;

  for (let i = startFrom; i < sprints.length; i += 1) {
    const sprint = sprints[i];
    for (const bid of sprint.block_ids) {
      const blk = blockById.get(bid);
      if (blk && blk.status !== 'passed') return blk;
    }
    const modSet = new Set(sprint.module_ids);
    const modBlock = planMeta.blocks
      .filter((b) => modSet.has(b.module_id) && b.status !== 'passed')
      .sort((a, b) => a.seq - b.seq)[0];
    if (modBlock) return modBlock;
  }
  return null;
}

/** Quiet streak line for the week strip. Never negative or alarming: a gap just invites a restart. */
function streakLine(streakDays: number, hasPassed: boolean): string | null {
  if (streakDays >= 2) return `${streakDays}-day learning streak`;
  if (streakDays === 1) return '1 day in a row. Do one more tomorrow to build a streak.';
  if (hasPassed) return 'Pick it back up today: even one 20-minute block counts.';
  return null;
}

function formatOpenLabel(resourceTitle: string, url: string | null): string {
  const host = url ? hostOf(url) : '';
  const title = resourceTitle.trim() || 'resource';
  return host ? `Open ${title} (${host})` : `Open ${title}`;
}

function resolveSkillLabel(
  card: TodayCard,
  planMeta: PlanResponse | null,
  skillsById: Map<string, string>,
): string {
  const mod = planMeta?.modules.find((m) => m.id === card.block.module_id);
  if (mod && mod.skills.length > 0) {
    const names = mod.skills
      .map((sid) => {
        const fromSkills = skillsById.get(sid);
        if (fromSkills) return fromSkills;
        const fromGap = planMeta?.gaps.find((g) => g.skill_id === sid)?.name;
        return fromGap ?? null;
      })
      .filter((n): n is string => Boolean(n));
    if (names.length === 1) return names[0];
    if (names.length === 2) return `${names[0]} and ${names[1]}`;
    if (names.length > 2) return `${names[0]} and ${names.length - 1} related skills`;
  }
  return card.module_title || card.block.title;
}

function buildLocalHint(block: Block, latestAttempt: Attempt | null, resourceTitle: string): string[] {
  const hints: string[] = [];
  if (latestAttempt && !latestAttempt.passed) {
    const criterionMap = new Map(block.rubric.criteria.map((c) => [c.id, c.text]));
    const missed = latestAttempt.results
      .filter((r) => !r.met)
      .map((r) => r.text || criterionMap.get(r.criterion_id) || '')
      .filter(Boolean);
    if (missed.length > 0) {
      hints.push(`Focus your revision on: ${missed[0]}.`);
      if (missed.length > 1) {
        hints.push(`Also make sure you address: ${missed.slice(1).join('; ')}.`);
      }
    }
  } else {
    const firstMust =
      block.rubric.criteria.find((c) => c.must)?.text ?? block.rubric.criteria[0]?.text;
    if (firstMust) {
      hints.push(`Anchor your answer around this requirement: ${firstMust}.`);
    }
  }

  if (block.concepts.length > 0) {
    const sampleConcepts = block.concepts.slice(0, 3).join(', ');
    hints.push(
      `Use concrete reasoning tied to ${sampleConcepts}${resourceTitle ? ` from ${resourceTitle}` : ''} rather than general definitions.`,
    );
  }

  if (hints.length === 0) {
    hints.push('State a clear decision, explain why it fits this scenario, and note one trade-off.');
  }
  return hints;
}

interface FocusBlockCardProps {
  card: TodayCard;
  skillLabel: string;
  attachedGradeJob: Job | null;
  isCustomFocus: boolean;
  onClearCustomFocus: () => void;
  onPinCard: (card: TodayCard) => void;
  onNextBlock: () => Promise<void>;
  onDeferred: () => Promise<void>;
  onSwitchProvider: () => void;
}

function FocusBlockCard({
  card,
  skillLabel,
  attachedGradeJob,
  isCustomFocus,
  onClearCustomFocus,
  onPinCard,
  onNextBlock,
  onDeferred,
  onSwitchProvider,
}: FocusBlockCardProps) {
  const { block } = card;
  const draftKey = `answer:${block.id}`;
  const answerRef = useRef<HTMLTextAreaElement | null>(null);

  const [answer, setAnswer] = useState<string>(() => {
    const saved = loadDraft<string>(draftKey, '');
    if (saved) return saved;
    const jobAns = attachedGradeJob?.payload?.answer;
    return typeof jobAns === 'string' ? jobAns : '';
  });
  const [localStatus, setLocalStatus] = useState<BlockStatus>(block.status);
  const [localAttempts, setLocalAttempts] = useState<number>(block.attempts);
  const [localEscapeStage, setLocalEscapeStage] = useState<number>(block.escape_stage);
  const attemptsRef = useRef<number>(block.attempts);

  const [submitting, setSubmitting] = useState(false);
  const [deferring, setDeferring] = useState(false);
  const [gradeJobId, setGradeJobId] = useState<string | null>(attachedGradeJob?.id ?? null);
  const seenAttachedIdsRef = useRef<Set<string>>(
    new Set(attachedGradeJob ? [attachedGradeJob.id] : []),
  );
  const { job: gradeJobState } = useJob(gradeJobId);
  const gradeJobBusy =
    Boolean(gradeJobId) &&
    gradeJobState?.status !== 'failed' &&
    gradeJobState?.status !== 'cancelled' &&
    gradeJobState?.status !== 'done';
  const [latestAttempt, setLatestAttempt] = useState<Attempt | null>(null);

  // After a refresh, bring back the last graded attempt for this block so the feedback never vanishes.
  useEffect(() => {
    if (block.attempts < 1 || block.status === 'passed') return;
    let cancelled = false;
    void getProof()
      .then((proof) => {
        if (cancelled) return;
        const last = proof.attempts
          .filter((a) => a.block_id === block.id)
          .sort((x, y) => y.created_at.localeCompare(x.created_at))[0];
        if (last) setLatestAttempt((prev) => prev ?? last);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [block.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const [cardError, setCardError] = useState<string | null>(null);

  const [showHint, setShowHint] = useState(false);
  const [helpData, setHelpData] = useState<BlockHelpResponse | null>(null);
  const [loadingHelp, setLoadingHelp] = useState(false);
  const [showDrill, setShowDrill] = useState(false);
  const [advancing, setAdvancing] = useState(false);

  // Sync updated block metadata when background refreshes arrive for the same block
  useEffect(() => {
    setLocalStatus((prev) => (prev === 'passed' ? prev : block.status));
    setLocalAttempts((prev) => {
      const next = Math.max(prev, block.attempts);
      attemptsRef.current = next;
      return next;
    });
    setLocalEscapeStage((prev) => Math.max(prev, block.escape_stage));
  }, [block.status, block.attempts, block.escape_stage]);

  // Attach to a running/queued/paused grade job for this block after a page refresh
  useEffect(() => {
    if (
      attachedGradeJob &&
      !gradeJobId &&
      !latestAttempt &&
      !seenAttachedIdsRef.current.has(attachedGradeJob.id)
    ) {
      seenAttachedIdsRef.current.add(attachedGradeJob.id);
      setGradeJobId(attachedGradeJob.id);
      const jobAns = attachedGradeJob.payload?.answer;
      if (typeof jobAns === 'string' && jobAns.trim() && !answer.trim()) {
        setAnswer(jobAns);
        saveDraft(draftKey, jobAns);
      }
    }
  }, [attachedGradeJob, gradeJobId, latestAttempt, answer, draftKey]);

  const safeUrl = safeExternalUrl(block.url);
  const passedResult = latestAttempt?.passed ? latestAttempt : null;
  const failedResult = latestAttempt && !latestAttempt.passed ? latestAttempt : null;
  const showWorkedExampleOffer = localAttempts >= 2 || localEscapeStage >= 1;

  const criterionLookup = useMemo(
    () => new Map(block.rubric.criteria.map((c) => [c.id, c])),
    [block.rubric.criteria],
  );

  const hintLines = useMemo(
    () => buildLocalHint(block, latestAttempt, card.resource_title),
    [block, latestAttempt, card.resource_title],
  );

  const handleAnswerChange = (value: string) => {
    setAnswer(value);
    saveDraft(draftKey, value);
  };

  const handleOpenResource = () => {
    if (localStatus === 'todo' || localStatus === 'deferred') {
      setLocalStatus('in_progress');
      void startBlock(block.id).catch(() => {
        // Non-fatal: the resource still opens in a new tab.
      });
    }
  };

  const handleSubmitAnswer = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = answer.trim();
    if (!trimmed) {
      setCardError('Write your answer before submitting.');
      answerRef.current?.focus();
      return;
    }
    setCardError(null);
    setSubmitting(true);
    try {
      const job = await submitBlockAnswer(block.id, trimmed);
      onPinCard(card);
      seenAttachedIdsRef.current.add(job.id);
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
      onPinCard(card);
      const updatedBlock = extractBlockFromJob(job);
      if (updatedBlock) {
        setLocalStatus(updatedBlock.status);
        attemptsRef.current = updatedBlock.attempts;
        setLocalAttempts(updatedBlock.attempts);
        setLocalEscapeStage(updatedBlock.escape_stage);
        if (updatedBlock.drill_prompt) {
          setHelpData((prev) =>
            prev && !prev.drill_prompt
              ? { ...prev, drill_prompt: updatedBlock.drill_prompt }
              : prev,
          );
        }
      }

      let attempt = extractAttemptFromJob(job);
      if (!attempt) {
        try {
          const proof = await getProof();
          const matching = proof.attempts
            .filter((a) => a.block_id === block.id)
            .sort((a, b) => b.created_at.localeCompare(a.created_at));
          attempt = matching[0] ?? null;
        } catch {
          // Non-fatal; keep current card visible.
        }
      }

      if (attempt) {
        setLatestAttempt(attempt);
        if (attempt.passed) {
          setLocalStatus('passed');
          saveDraft(draftKey, null);
        } else if (!updatedBlock) {
          const nextAttempts = attemptsRef.current + 1;
          attemptsRef.current = nextAttempts;
          setLocalAttempts(nextAttempts);
          setLocalEscapeStage((stage) => {
            if (nextAttempts >= 3) return Math.max(stage, 2);
            if (nextAttempts >= 2) return Math.max(stage, 1);
            return stage;
          });
        }
      }
    },
    [block.id, card, draftKey, onPinCard],
  );

  const handleDefer = async () => {
    setCardError(null);
    setDeferring(true);
    try {
      await deferBlock(block.id);
      await onDeferred();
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
      const workedExample = data.worked_example || block.worked_example || undefined;
      const drillPrompt = data.drill_prompt || block.drill_prompt || undefined;
      setHelpData({
        worked_example: workedExample,
        drill_prompt: drillPrompt,
      });
      if (localEscapeStage >= 2 && drillPrompt) {
        setShowDrill(true);
      }
    } catch (err) {
      if (block.worked_example || block.drill_prompt) {
        setHelpData({
          worked_example: block.worked_example || undefined,
          drill_prompt: block.drill_prompt || undefined,
        });
      } else {
        setCardError(getErrorMessage(err));
      }
    } finally {
      setLoadingHelp(false);
    }
  };

  const handleTryAgain = () => {
    setCardError(null);
    answerRef.current?.focus();
    answerRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  };

  const handleNextBlockClick = async () => {
    setAdvancing(true);
    try {
      saveDraft(draftKey, null);
      await onNextBlock();
    } finally {
      setAdvancing(false);
    }
  };

  return (
    <article className="space-y-5 rounded-lg border border-line bg-surface p-4 sm:p-6">
      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <Tag
              tone={proofStatusTone(card.proof_label)}
              className="whitespace-normal"
            >
              <span title={PROOF_MEANING[card.proof_label]}>
                Pass to earn: {PROOF_LABEL[card.proof_label]}
                <span className="font-normal opacity-80"> ({PROOF_MEANING[card.proof_label]})</span>
              </span>
            </Tag>
            <Tag tone="stone">{formatMinutes(block.minutes, block.minutes_measured)}</Tag>
            {localStatus !== 'todo' && (
              <Tag tone={blockStatusTone(localStatus)}>{BLOCK_STATUS_TEXT[localStatus]}</Tag>
            )}
          </div>
          {isCustomFocus && (
            <button
              type="button"
              onClick={onClearCustomFocus}
              className="text-xs text-ink-muted underline hover:text-ink"
            >
              Back to recommended
            </button>
          )}
        </div>

        <h2 className="text-xl font-medium leading-snug text-ink">{block.title}</h2>

        {card.module_title && (
          <p className="text-xs text-ink-muted">
            <span className="font-medium text-ink">{card.module_title}</span>
            {card.resource_title && !sameName(card.module_title, card.resource_title)
              ? ` · ${card.resource_title}`
              : ''}
          </p>
        )}
      </div>

      {/* Step 1: Study */}
      <section aria-labelledby={`step-study-${block.id}`} className="space-y-3 rounded-md border border-line bg-canvas p-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 id={`step-study-${block.id}`} className="font-sans text-sm font-semibold text-ink">
            Step 1 · Study
          </h3>
          <span className="text-xs text-ink-faint">
            {formatMinutes(block.minutes, block.minutes_measured)}
          </span>
        </div>

        {safeUrl ? (
          <div>
            <a
              href={safeUrl}
              target="_blank"
              rel="noopener noreferrer"
              onClick={handleOpenResource}
              className="inline-flex max-w-full flex-wrap items-center gap-1.5 rounded-md border border-ink bg-ink px-4 py-2 text-left text-sm font-medium text-canvas break-words hover:opacity-90"
            >
              <span className="break-words">{formatOpenLabel(card.resource_title, safeUrl)}</span>
              <span aria-hidden="true">↗</span>
            </a>
          </div>
        ) : (
          <p className="text-sm text-ink-muted">
            Study from your own notes or resource for {card.resource_title || card.module_title}.
          </p>
        )}

        {card.why && <p className="text-sm leading-relaxed text-ink-muted">{card.why}</p>}

        {block.concepts.length > 0 && (
          <div className="flex flex-wrap gap-1.5 pt-0.5" aria-label="Key concepts">
            {block.concepts.map((concept) => (
              <Tag key={concept} tone="stone">
                {concept}
              </Tag>
            ))}
          </div>
        )}
      </section>

      {/* Step 2: Prove it */}
      <section aria-labelledby={`step-prove-${block.id}`} className="space-y-3.5 border-t border-line pt-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 id={`step-prove-${block.id}`} className="font-sans text-sm font-semibold text-ink">
            Step 2 · Prove it
          </h3>
          {localAttempts > 0 && (
            <span className="text-xs text-ink-faint">
              {localAttempts} {localAttempts === 1 ? 'attempt' : 'attempts'}
            </span>
          )}
        </div>

        <p className="text-sm leading-relaxed text-ink">{block.prompt}</p>

        {block.rubric.criteria.length > 0 && (
          <details className="rounded-md border border-line bg-canvas/70 px-3.5 py-2.5 text-xs text-ink-muted">
            <summary className="cursor-pointer font-medium text-ink">
              What a good answer covers ({block.rubric.criteria.length}{' '}
              {block.rubric.criteria.length === 1 ? 'criterion' : 'criteria'})
            </summary>
            <ul className="mt-2 list-disc space-y-1 pl-4">
              {block.rubric.criteria.map((c) => (
                <li key={c.id} className="leading-relaxed">
                  {c.text}
                  {c.must ? '' : ' (optional)'}
                </li>
              ))}
            </ul>
          </details>
        )}

        {showHint && (
          <div
            aria-live="polite"
            className="space-y-1.5 rounded-md border border-line-strong bg-subtle/70 p-3.5 text-sm text-ink"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-medium uppercase tracking-wide text-ink-faint">
                Hint
              </span>
              <button
                type="button"
                onClick={() => setShowHint(false)}
                className="text-xs text-ink-faint underline hover:text-ink"
              >
                Hide
              </button>
            </div>
            <ul className="list-disc space-y-1 pl-4 text-sm leading-relaxed text-ink-muted">
              {hintLines.map((line, idx) => (
                <li key={idx}>{line}</li>
              ))}
            </ul>
          </div>
        )}

        {showWorkedExampleOffer && !passedResult && !helpData && (
          <Banner
            tone="warning"
            action={
              <button
                type="button"
                onClick={() => void handleLoadHelp()}
                disabled={loadingHelp}
                className="rounded-md border border-[#7a5410] bg-surface px-3 py-1 text-xs font-medium text-[#7a5410] hover:bg-[#fbf3e1] disabled:opacity-50"
              >
                {loadingHelp ? 'Loading...' : 'See a worked example'}
              </button>
            }
          >
            Stuck after {localAttempts} {localAttempts === 1 ? 'try' : 'tries'}? Walk through a
            worked example first, then try a smaller drill.
          </Banner>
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
                    onClick={() => {
                      setShowDrill(true);
                      answerRef.current?.focus();
                    }}
                    className="rounded-md border border-line-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-canvas"
                  >
                    Try the smaller drill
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

        {!passedResult && (
          <form onSubmit={(e) => void handleSubmitAnswer(e)} className="space-y-3">
            <div>
              <label htmlFor={`answer-${block.id}`} className="sr-only">
                Your answer for {block.title}
              </label>
              <textarea
                ref={answerRef}
                id={`answer-${block.id}`}
                rows={5}
                value={answer}
                onChange={(e) => handleAnswerChange(e.target.value)}
                disabled={gradeJobBusy}
                placeholder="Write your answer in your own words. Focus on concrete trade-offs and decisions."
                className="w-full min-w-0 rounded-md border border-line-strong bg-canvas px-3 py-2 text-sm leading-relaxed text-ink placeholder:text-ink-faint disabled:opacity-60"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => void handleDefer()}
                  disabled={deferring || gradeJobBusy}
                  className="rounded-md border border-line-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink-muted hover:bg-subtle hover:text-ink disabled:opacity-45"
                >
                  {deferring ? 'Deferring...' : 'Not now'}
                </button>
                <button
                  type="button"
                  onClick={() => setShowHint((v) => !v)}
                  disabled={gradeJobBusy}
                  className="rounded-md border border-line bg-canvas px-3 py-1.5 text-xs font-medium text-ink-muted hover:bg-subtle hover:text-ink disabled:opacity-45"
                >
                  {showHint ? 'Hide hint' : 'Hint'}
                </button>
              </div>

              <button
                type="submit"
                disabled={submitting || gradeJobBusy}
                className="rounded-md border border-ink bg-ink px-4 py-1.5 text-sm font-medium text-canvas hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
              >
                {submitting ? 'Submitting...' : 'Submit'}
              </button>
            </div>
          </form>
        )}

        {gradeJobId && (
          <JobProgress
            jobId={gradeJobId}
            title="Checking your answer"
            onDone={(job) => void handleGradeDone(job)}
            onRetried={(newJob) => {
              seenAttachedIdsRef.current.add(newJob.id);
              setGradeJobId(newJob.id);
            }}
            onSwitchProvider={onSwitchProvider}
            compact
          />
        )}

        {cardError && <Banner tone="error">{cardError}</Banner>}

        {/* Passed Result — stays on screen until "Next block →" */}
        {passedResult && (
          <div
            aria-live="polite"
            className="space-y-4 rounded-md border border-[#cce4d6] bg-[#e7f3ec]/50 p-4"
          >
            <div className="space-y-1">
              <p className="text-base font-medium text-[#1f5e3b]">
                Passed. {skillLabel} is now {PROOF_LABEL[card.proof_label]}.
              </p>
              {passedResult.feedback && (
                <p className="text-sm leading-relaxed text-ink">{passedResult.feedback}</p>
              )}
            </div>

            {passedResult.results.length > 0 && (
              <ul className="space-y-2 border-t border-[#cce4d6] pt-3">
                {passedResult.results.map((r, idx) => {
                  const criterion = criterionLookup.get(r.criterion_id);
                  const label = r.text || criterion?.text || `Criterion ${idx + 1}`;
                  return (
                    <li key={r.criterion_id || idx} className="flex items-start gap-2 text-sm">
                      <span
                        aria-label="Met"
                        className="mt-0.5 shrink-0 font-semibold text-[#1f5e3b]"
                      >
                        ✓
                      </span>
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <p className="font-medium text-ink">{label}</p>
                        {r.note && <p className="text-xs leading-relaxed text-ink-muted">{r.note}</p>}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}

            <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
              <button
                type="button"
                disabled={advancing}
                onClick={() => void handleNextBlockClick()}
                className="rounded-md border border-ink bg-ink px-4 py-2 text-sm font-medium text-canvas hover:opacity-90 disabled:opacity-50"
              >
                {advancing ? 'Loading next...' : 'Next block →'}
              </button>
            </div>
          </div>
        )}

        {/* Failed Result — stays on screen, answer kept, Try again / Hint / Worked example */}
        {failedResult && (
          <div
            aria-live="polite"
            className="space-y-3.5 rounded-md border border-line-strong bg-canvas p-4"
          >
            <div className="space-y-1">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Tag tone="rose">Not met yet</Tag>
              </div>
              {failedResult.feedback && (
                <p className="text-sm leading-relaxed text-ink">{failedResult.feedback}</p>
              )}
            </div>

            {failedResult.results.length > 0 && (
              <ul className="space-y-2 border-t border-line pt-3">
                {failedResult.results.map((r, idx) => {
                  const criterion = criterionLookup.get(r.criterion_id);
                  const label = r.text || criterion?.text || `Criterion ${idx + 1}`;
                  return (
                    <li key={r.criterion_id || idx} className="flex items-start gap-2 text-sm">
                      <span
                        aria-label={r.met ? 'Met' : 'Not met'}
                        className={`mt-0.5 shrink-0 font-semibold ${
                          r.met ? 'text-[#1f5e3b]' : 'text-[#991b1b]'
                        }`}
                      >
                        {r.met ? '✓' : '✗'}
                      </span>
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <p className="font-medium text-ink">{label}</p>
                        {r.note && <p className="text-xs leading-relaxed text-ink-muted">{r.note}</p>}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="button"
                onClick={handleTryAgain}
                className="rounded-md border border-ink bg-ink px-3.5 py-1.5 text-xs font-medium text-canvas hover:opacity-90"
              >
                Try again
              </button>
              <button
                type="button"
                onClick={() => setShowHint(true)}
                className="rounded-md border border-line-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-subtle"
              >
                Hint
              </button>
              {showWorkedExampleOffer && !helpData && (
                <button
                  type="button"
                  onClick={() => void handleLoadHelp()}
                  disabled={loadingHelp}
                  className="rounded-md border border-line-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-subtle disabled:opacity-50"
                >
                  {loadingHelp ? 'Loading...' : 'See a worked example'}
                </button>
              )}
            </div>
          </div>
        )}
      </section>
    </article>
  );
}

export function TodayView({
  activeJob = null,
  planVersion = null,
  onOpenUpdates,
  onSwitchProvider,
}: TodayViewProps) {
  const hasPlan = planVersion !== null && planVersion > 0;
  const [minutes, setMinutes] = useState<TodayMinutes>(45);
  const [lowEnergy, setLowEnergy] = useState(false);

  const [home, setHome] = useState<HomeSummary | null>(null);
  const [cards, setCards] = useState<TodayCard[]>([]);
  const [planMeta, setPlanMeta] = useState<PlanResponse | null>(null);
  const [skills, setSkills] = useState<SkillState[]>([]);
  const [retrieval, setRetrieval] = useState<RetrievalCard | null>(null);

  const [hasLoaded, setHasLoaded] = useState(false);
  const [loading, setLoading] = useState(hasPlan);
  const [error, setError] = useState<string | null>(null);

  // Selected block override (e.g., clicking an "Up next" row or "Want a head start?")
  const [focusedBlockId, setFocusedBlockId] = useState<string | null>(null);
  // Pinned card while grading or showing a graded result so background refreshes never unmount it
  const [pinnedCard, setPinnedCard] = useState<TodayCard | null>(null);
  const [recallScratchpad, setRecallScratchpad] = useState('');
  const [dismissedWeekKeys, setDismissedWeekKeys] = useState<Record<string, boolean>>({});

  const weekKey = currentIsoWeekKey(home?.week?.start);
  const recallDismissed = Boolean(dismissedWeekKeys[weekKey]) || isRecallDismissedForWeek(weekKey);

  const loadAll = useCallback(async () => {
    if (!hasPlan) return;
    setLoading(true);
    setError(null);
    try {
      const [todayResult, homeResult, planResult, skillsResult] = await Promise.allSettled([
        getToday(minutes, lowEnergy),
        getHome(),
        getPlan(),
        getSkills(),
      ]);

      if (todayResult.status === 'fulfilled') {
        setCards(todayResult.value);
      } else {
        setError(getErrorMessage(todayResult.reason));
      }

      if (homeResult.status === 'fulfilled') {
        setHome(homeResult.value);
      } else if (todayResult.status === 'fulfilled') {
        // Non-fatal if home summary fails transiently while cards loaded
        setError(getErrorMessage(homeResult.reason));
      }

      if (planResult.status === 'fulfilled') {
        setPlanMeta(planResult.value);
      }

      if (skillsResult.status === 'fulfilled') {
        setSkills(skillsResult.value);
      }

      setHasLoaded(true);
    } finally {
      setLoading(false);
    }
  }, [hasPlan, minutes, lowEnergy]);

  const loadRetrieval = useCallback(async () => {
    if (!hasPlan) return;
    try {
      const card = await getRetrievalCard();
      setRetrieval(card);
    } catch {
      // Optional recall drill; ignore quietly.
    }
  }, [hasPlan]);

  useEffect(() => {
    if (hasPlan) {
      void loadAll();
    }
  }, [hasPlan, planVersion, loadAll]);

  useEffect(() => {
    if (hasPlan) {
      void loadRetrieval();
    }
  }, [hasPlan, planVersion, loadRetrieval]);

  // If activeJob is a grade job for a visible block, ensure that block is focused on mount/refresh
  const activeGradeJob =
    activeJob &&
    activeJob.kind === 'grade' &&
    (activeJob.status === 'queued' ||
      activeJob.status === 'running' ||
      activeJob.status === 'paused')
      ? activeJob
      : null;

  const activeGradeBlockId =
    activeGradeJob && typeof activeGradeJob.payload?.block_id === 'string'
      ? activeGradeJob.payload.block_id
      : null;

  useEffect(() => {
    if (!activeGradeBlockId) return;
    const isVisibleInToday = cards.some((c) => c.block.id === activeGradeBlockId);
    const isVisibleInPlan = Boolean(planMeta?.blocks?.some((b) => b.id === activeGradeBlockId));
    if (isVisibleInToday || isVisibleInPlan) {
      setFocusedBlockId(activeGradeBlockId);
    }
  }, [activeGradeBlockId, cards, planMeta]);

  const skillsById = useMemo(
    () => new Map(skills.map((s) => [s.skill_id, s.name])),
    [skills],
  );

  // Resolve the active focus card (never drops during background refresh while grading or viewing result)
  const focusCard: TodayCard | null = useMemo(() => {
    if (pinnedCard) {
      const fromToday = cards.find((c) => c.block.id === pinnedCard.block.id);
      if (fromToday) return fromToday;
      const fromPlan = buildCardFromPlan(pinnedCard.block.id, planMeta);
      if (fromPlan) return fromPlan;
      return pinnedCard;
    }
    if (focusedBlockId) {
      const fromToday = cards.find((c) => c.block.id === focusedBlockId);
      if (fromToday) return fromToday;
      const fromPlan = buildCardFromPlan(focusedBlockId, planMeta);
      if (fromPlan) return fromPlan;
    }
    return cards[0] ?? null;
  }, [pinnedCard, focusedBlockId, cards, planMeta]);

  const isCustomFocus = Boolean(
    !pinnedCard && focusedBlockId && cards[0] && focusedBlockId !== cards[0].block.id,
  );

  // Build Up next list (up to 2 items from HomeSummary.up_next, fallback to remaining Today cards)
  const upNextItems: UpNext[] = useMemo(() => {
    const focusId = focusCard?.block.id;
    const fromHome = (home?.up_next ?? []).filter((item) => item.block_id !== focusId);
    if (fromHome.length > 0) {
      return fromHome.slice(0, 2);
    }
    return cards
      .filter((c) => c.block.id !== focusId)
      .slice(0, 2)
      .map((c) => ({
        block_id: c.block.id,
        title: c.block.title,
        module_title: c.module_title,
        minutes: c.block.minutes,
      }));
  }, [home?.up_next, cards, focusCard?.block.id]);

  const hasPassedBlock =
    (home?.week?.blocks_done ?? 0) > 0 ||
    Boolean(planMeta?.blocks?.some((b) => b.status === 'passed'));

  const handleSelectUpNext = async (blockId: string) => {
    setPinnedCard(null);
    setFocusedBlockId(blockId);
    if (!cards.some((c) => c.block.id === blockId) && !planMeta?.blocks?.some((b) => b.id === blockId)) {
      try {
        const refreshedPlan = await getPlan();
        setPlanMeta(refreshedPlan);
      } catch {
        // Non-fatal
      }
    }
  };

  const handlePinCard = useCallback((card: TodayCard) => {
    setPinnedCard((prev) => (prev?.block.id === card.block.id ? prev : card));
  }, []);

  const handleNextBlock = useCallback(async () => {
    setPinnedCard(null);
    setFocusedBlockId(null);
    await Promise.all([loadAll(), loadRetrieval()]);
  }, [loadAll, loadRetrieval]);

  const handleDeferred = useCallback(async () => {
    setPinnedCard(null);
    setFocusedBlockId(null);
    await loadAll();
  }, [loadAll]);

  const handleDismissRecall = () => {
    dismissRecallForWeek(weekKey);
    setDismissedWeekKeys((prev) => ({ ...prev, [weekKey]: true }));
  };

  // Empty state: No plan yet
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
            onClick={() => navigate('start')}
            className="rounded-md border border-ink bg-ink px-4 py-2 text-sm font-medium text-canvas hover:opacity-90"
          >
            Build your plan
          </button>
        </div>
      </section>
    );
  }

  const week = home?.week ?? null;
  const streakText = home ? streakLine(home.streak_days ?? 0, hasPassedBlock) : null;
  const blocksPct =
    week && week.blocks_total > 0
      ? Math.max(0, Math.min(100, Math.round((week.blocks_done / week.blocks_total) * 100)))
      : 0;

  const currentSprint =
    planMeta?.plan?.sprints.find((s) => s.locked) ?? planMeta?.plan?.sprints[0] ?? null;
  const currentSprintUnfinished =
    week != null
      ? week.blocks_done < week.blocks_total
      : Boolean(
          currentSprint &&
            planMeta?.blocks?.some(
              (b) => currentSprint.block_ids.includes(b.id) && b.status !== 'passed',
            ),
        );
  const preparingCount =
    home?.preparing ??
    (currentSprint
      ? planMeta?.modules.filter(
          (m) =>
            currentSprint.module_ids.includes(m.id) &&
            (m.status === 'generating' || m.status === 'outline'),
        ).length ?? 0
      : 0);

  const isWeekDone =
    week != null
      ? week.blocks_total > 0 && week.blocks_done >= week.blocks_total
      : Boolean(
          currentSprint &&
            currentSprint.block_ids.length > 0 &&
            !currentSprintUnfinished,
        );

  const nextWeekBlock = isWeekDone
    ? findNextWeekFirstBlock(planMeta, week?.sprint_index ?? currentSprint?.index ?? null)
    : null;

  const retrievalSafeUrl = safeExternalUrl(retrieval?.url);

  return (
    <section aria-labelledby="today-heading" className="space-y-5">
      {/* 1. Week strip */}
      <header className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <h1 id="today-heading" className="text-2xl font-medium text-ink">
              Today
            </h1>
            {(home?.goal || planMeta?.profile?.role) && (
              <p className="mt-0.5 text-sm text-ink-muted">
                {home?.goal || planMeta?.profile?.role}
              </p>
            )}
          </div>
          {home && home.open_updates > 0 && onOpenUpdates && (
            <button
              type="button"
              onClick={onOpenUpdates}
              className="text-xs font-medium text-ink-muted underline decoration-line-strong underline-offset-2 hover:text-ink"
            >
              {home.open_updates} {home.open_updates === 1 ? 'update' : 'updates'} to review
            </button>
          )}
        </div>

        {week && (
          <div className="space-y-2.5 rounded-lg border border-line bg-surface p-4">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <p className="text-sm font-medium text-ink">
                Week {week.sprint_index} of {week.sprint_count} · {formatDay(week.start)} –{' '}
                {formatDay(week.end)}
              </p>
              <span className="text-xs tabular-nums text-ink-muted">
                {Math.round(week.minutes_done)} of {Math.round(week.minutes_planned)} min
              </span>
            </div>

            <div className="space-y-1.5">
              <div
                className="h-1.5 w-full overflow-hidden rounded-full bg-subtle"
                role="progressbar"
                aria-valuenow={week.blocks_done}
                aria-valuemin={0}
                aria-valuemax={Math.max(week.blocks_total, 1)}
                aria-label="Weekly blocks completed"
              >
                <div
                  className="h-full bg-ink transition-all duration-300"
                  style={{ width: `${blocksPct}%` }}
                />
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-muted">
                <span className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
                  <span>
                    {week.blocks_done} of {week.blocks_total}{' '}
                    {week.blocks_total === 1 ? 'block' : 'blocks'} done
                  </span>
                  {streakText && <span>{streakText}</span>}
                </span>
                {home && home.must_total > 0 && (
                  <span>
                    Must-haves proven: {home.must_proven} of {home.must_total}
                  </span>
                )}
              </div>
            </div>

            <p className="text-xs text-ink-faint">
              This week&apos;s plan is fixed. Updates you accept start{' '}
              {formatDay(week.next_boundary)}.
            </p>

            {preparingCount > 0 && (
              <p className="text-xs text-ink-muted">
                Preparing {preparingCount} more {preparingCount === 1 ? 'block' : 'blocks'}…
              </p>
            )}
          </div>
        )}

        {/* 2. Time chips + Lighter task toggle */}
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-surface px-3.5 py-2.5">
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Time available">
            <span className="mr-1 text-xs text-ink-faint">I have:</span>
            {MINUTE_OPTIONS.map((opt) => (
              <button
                key={opt}
                type="button"
                aria-pressed={minutes === opt}
                onClick={() => {
                  setPinnedCard(null);
                  setFocusedBlockId(null);
                  setMinutes(opt);
                }}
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
            onClick={() => {
              setPinnedCard(null);
              setFocusedBlockId(null);
              setLowEnergy((v) => !v);
            }}
            className={`rounded-md border px-3 py-1 text-xs font-medium transition-colors ${
              lowEnergy
                ? 'border-[#f0dfb8] bg-[#fbf3e1] text-[#7a5410]'
                : 'border-line bg-canvas text-ink-muted hover:bg-subtle hover:text-ink'
            }`}
          >
            {lowEnergy ? 'Lighter task: On' : 'Lighter task'}
          </button>
        </div>
      </header>

      {error && (
        <Banner
          tone="error"
          action={
            <button
              type="button"
              onClick={() => void loadAll()}
              className="rounded-md border border-[#991b1b] bg-surface px-3 py-1 text-xs font-medium text-[#991b1b] hover:bg-canvas"
            >
              Retry
            </button>
          }
        >
          {error}
        </Banner>
      )}

      {/* 3. Focus card (only show loading placeholder when nothing has loaded yet) */}
      {loading && !hasLoaded ? (
        <div className="rounded-lg border border-line bg-surface p-6 text-sm text-ink-muted">
          Loading today&apos;s block…
        </div>
      ) : focusCard ? (
        <FocusBlockCard
          key={focusCard.block.id}
          card={focusCard}
          skillLabel={resolveSkillLabel(focusCard, planMeta, skillsById)}
          attachedGradeJob={
            activeGradeJob && activeGradeBlockId === focusCard.block.id ? activeGradeJob : null
          }
          isCustomFocus={isCustomFocus}
          onClearCustomFocus={() => {
            setPinnedCard(null);
            setFocusedBlockId(null);
          }}
          onPinCard={handlePinCard}
          onNextBlock={handleNextBlock}
          onDeferred={handleDeferred}
          onSwitchProvider={onSwitchProvider}
        />
      ) : !error ? (
        /* 6. Specific empty states (never shown when a fetch error occurred) */
        <div className="space-y-3 rounded-lg border border-line bg-surface p-5 text-sm">
          {preparingCount > 0 ? (
            <>
              <p className="font-medium text-ink">Preparing your next blocks…</p>
              <p className="text-ink-muted">
                Sidequest is still writing the next module blocks in the background. You can check
                back shortly or inspect progress in your plan.
              </p>
              <div className="flex flex-wrap gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => void loadAll()}
                  className="rounded-md border border-ink bg-ink px-3.5 py-1.5 text-xs font-medium text-canvas hover:opacity-90"
                >
                  Refresh
                </button>
                <button
                  type="button"
                  onClick={() => navigate('plan')}
                  className="rounded-md border border-line-strong bg-canvas px-3.5 py-1.5 text-xs font-medium text-ink hover:bg-subtle"
                >
                  View plan
                </button>
              </div>
            </>
          ) : isWeekDone ? (
            <>
              <p className="font-medium text-ink">
                Week done.
                {week?.next_boundary ? ` Next week starts ${formatDay(week.next_boundary)}.` : ''}{' '}
                {nextWeekBlock ? 'Want a head start?' : ''}
              </p>
              {nextWeekBlock ? (
                <div className="space-y-2.5 rounded-md border border-line bg-canvas p-3.5">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <p className="font-medium text-ink">{nextWeekBlock.title}</p>
                    <span className="text-xs text-ink-faint">
                      {formatMinutes(nextWeekBlock.minutes, nextWeekBlock.minutes_measured)}
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => void handleSelectUpNext(nextWeekBlock.id)}
                      className="rounded-md border border-ink bg-ink px-3.5 py-1.5 text-xs font-medium text-canvas hover:opacity-90"
                    >
                      Start this block
                    </button>
                    <button
                      type="button"
                      onClick={() => navigate('plan')}
                      className="rounded-md border border-line-strong bg-surface px-3.5 py-1.5 text-xs font-medium text-ink hover:bg-subtle"
                    >
                      View plan
                    </button>
                  </div>
                </div>
              ) : (
                <div className="pt-1">
                  <button
                    type="button"
                    onClick={() => navigate('plan')}
                    className="rounded-md border border-line-strong bg-canvas px-3.5 py-1.5 text-xs font-medium text-ink hover:bg-subtle"
                  >
                    View plan
                  </button>
                </div>
              )}
            </>
          ) : currentSprintUnfinished && minutes === 20 ? (
            <>
              <p className="font-medium text-ink">Nothing fits in 20 min — try 45m</p>
              <p className="text-ink-muted">
                Your remaining blocks this week need a slightly longer sitting.
              </p>
              <div className="flex flex-wrap gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => setMinutes(45)}
                  className="rounded-md border border-ink bg-ink px-3.5 py-1.5 text-xs font-medium text-canvas hover:opacity-90"
                >
                  Try 45m
                </button>
                {lowEnergy && (
                  <button
                    type="button"
                    onClick={() => setLowEnergy(false)}
                    className="rounded-md border border-line-strong bg-canvas px-3.5 py-1.5 text-xs font-medium text-ink hover:bg-subtle"
                  >
                    Turn off Lighter task
                  </button>
                )}
              </div>
            </>
          ) : currentSprintUnfinished && minutes === 45 ? (
            <>
              <p className="font-medium text-ink">Nothing fits in 45 min — try 90m</p>
              <p className="text-ink-muted">
                Try a longer time window or turn off Lighter task to see your next block.
              </p>
              <div className="flex flex-wrap gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => setMinutes(90)}
                  className="rounded-md border border-ink bg-ink px-3.5 py-1.5 text-xs font-medium text-canvas hover:opacity-90"
                >
                  Try 90m
                </button>
                {lowEnergy && (
                  <button
                    type="button"
                    onClick={() => setLowEnergy(false)}
                    className="rounded-md border border-line-strong bg-canvas px-3.5 py-1.5 text-xs font-medium text-ink hover:bg-subtle"
                  >
                    Turn off Lighter task
                  </button>
                )}
              </div>
            </>
          ) : (
            <>
              <p className="font-medium text-ink">Nothing queued for this sitting.</p>
              <p className="text-ink-muted">
                Open your plan to move unfinished blocks forward or inspect upcoming modules.
              </p>
              <div className="pt-1">
                <button
                  type="button"
                  onClick={() => navigate('plan')}
                  className="rounded-md border border-line-strong bg-canvas px-3.5 py-1.5 text-xs font-medium text-ink hover:bg-subtle"
                >
                  View plan
                </button>
              </div>
            </>
          )}
        </div>
      ) : null}

      {/* 4. Up next */}
      {upNextItems.length > 0 && (
        <section aria-labelledby="up-next-heading" className="space-y-2">
          <h2 id="up-next-heading" className="font-sans text-xs font-medium uppercase tracking-wide text-ink-faint">
            Up next
          </h2>
          <div className="divide-y divide-line overflow-hidden rounded-lg border border-line bg-surface">
            {upNextItems.map((item) => (
              <button
                key={item.block_id}
                type="button"
                onClick={() => void handleSelectUpNext(item.block_id)}
                className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left transition-colors hover:bg-subtle/60"
              >
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium text-ink">{item.title}</p>
                  {item.module_title && (
                    <p className="truncate text-xs text-ink-muted">{item.module_title}</p>
                  )}
                </div>
                <span className="shrink-0 text-xs tabular-nums text-ink-faint">
                  ~{Math.max(1, Math.round(item.minutes))} min
                </span>
              </button>
            ))}
          </div>
        </section>
      )}

      {/* 5. Quick recall — only after at least one passed block, collapsed by default, dismiss per week */}
      {hasPassedBlock && retrieval && !recallDismissed && (
        <details className="rounded-lg border border-line bg-surface px-4 py-3">
          <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2 text-sm font-medium text-ink">
            <span>
              Quick recall
              {retrieval.title ? (
                <span className="font-normal text-ink-muted"> · {retrieval.title}</span>
              ) : null}
            </span>
            <Tag tone={retrieval.source === 'weakness' ? 'amber' : 'sky'}>
              {retrieval.source === 'weakness' ? 'Weakness review' : 'Spaced review'}
            </Tag>
          </summary>

          <div className="mt-3 space-y-3 border-t border-line pt-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-muted">
              <span>
                {retrieval.module_title}
                {retrieval.passed_on ? ` · Passed ${formatShortDate(retrieval.passed_on)}` : ''}
              </span>
              <button
                type="button"
                onClick={handleDismissRecall}
                className="text-xs text-ink-faint underline hover:text-ink"
              >
                Dismiss for this week
              </button>
            </div>

            {retrieval.weakness_text && (
              <p className="text-xs text-ink-muted">Missed earlier: {retrieval.weakness_text}</p>
            )}

            <p className="text-sm leading-relaxed text-ink">
              {retrieval.drill_prompt || retrieval.prompt}
            </p>

            <div>
              <label htmlFor="quick-recall-scratchpad" className="sr-only">
                Quick recall scratchpad
              </label>
              <textarea
                id="quick-recall-scratchpad"
                rows={2}
                value={recallScratchpad}
                onChange={(e) => setRecallScratchpad(e.target.value)}
                placeholder="Recall from memory before checking your notes…"
                className="w-full min-w-0 rounded-md border border-line-strong bg-canvas px-3 py-2 text-sm text-ink placeholder:text-ink-faint"
              />
            </div>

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
                onClick={handleDismissRecall}
                className="rounded-md border border-line-strong bg-canvas px-3 py-1 text-xs font-medium text-ink hover:bg-subtle"
              >
                Done with recall
              </button>
            </div>
          </div>
        </details>
      )}
    </section>
  );
}
