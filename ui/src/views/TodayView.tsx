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
import { Disclosure } from '../components/Disclosure';
import { JobProgress } from '../components/JobProgress';
import { PassResult } from '../components/PassResult';
import { ProofStamp, Tag } from '../components/Tag';
import { blockStatusTone } from '../components/tagTones';
import { WeekRail, type WeekRailNode } from '../components/WeekRail';
import { PROOF_MEANING, formatDay, hostOf } from '../lib/labels';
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
  const criteria = (block.rubric && block.rubric.criteria) || [];
  const mustCount = criteria.filter((c) => c.must).length || criteria.length;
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

/** A block title scraped from a page can be a URL or a run of menu items; fall back to the lesson's own name. */
function displayBlockTitle(
  title: string,
  resourceTitle?: string | null,
  moduleTitle?: string | null,
): string {
  const fallback = resourceTitle || moduleTitle || title;
  if (/^https?:\/\//.test(title)) return fallback;
  const capitalWords = (title.match(/\b[A-Z][a-z]+/g) ?? []).length;
  if (title.length > 60 && capitalWords >= 4) return fallback;
  return title;
}

function sameName(a: string, b: string): boolean {
  const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  const x = norm(a);
  const y = norm(b);
  return x === y || x.includes(y) || y.includes(x);
}

function findNextWeekFirstBlock(
  planMeta: PlanResponse | null,
  currentSprintIndex: number | null,
): Block | null {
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

function buildLocalHint(
  block: Block,
  latestAttempt: Attempt | null,
  resourceTitle: string,
): string[] {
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

  const blockConcepts = block.concepts || [];
  if (blockConcepts.length > 0) {
    const sampleConcepts = blockConcepts.slice(0, 3).join(', ');
    hints.push(
      `Use concrete reasoning tied to ${sampleConcepts}${resourceTitle ? ` from ${resourceTitle}` : ''} rather than general definitions.`,
    );
  }

  if (hints.length === 0) {
    hints.push(
      'State a clear decision, explain why it fits this scenario, and note one trade-off.',
    );
  }
  return hints;
}

/** Flat vector switchback illustration for empty/summit states */
function TrailIllustration({ variant }: { variant: 'map' | 'summit' }) {
  if (variant === 'summit') {
    return (
      <svg
        viewBox="0 0 180 96"
        className="h-20 w-auto shrink-0"
        fill="none"
        aria-hidden="true"
      >
        <path
          d="M12 84L64 26L102 62L134 32L168 84H12Z"
          fill="#ECE6D9"
          stroke="#161A18"
          strokeWidth="2"
          strokeLinejoin="round"
        />
        <path
          d="M64 26L64 8M64 8L86 14L64 20"
          stroke="#B83812"
          strokeWidth="2.5"
          strokeLinecap="round"
          strokeLinejoin="round"
          fill="#FF7A45"
        />
        <circle cx="134" cy="32" r="4" fill="#123A30" />
      </svg>
    );
  }
  return (
    <svg
      viewBox="0 0 180 96"
      className="h-20 w-auto shrink-0"
      fill="none"
      aria-hidden="true"
    >
      <rect x="4" y="8" width="172" height="80" rx="10" fill="#ECE6D9" stroke="#D5CEBE" strokeWidth="1.5" />
      <path
        d="M28 68H86A14 14 0 0 0 86 40H64A14 14 0 0 1 64 18H142"
        stroke="#123A30"
        strokeWidth="3"
        strokeLinecap="round"
      />
      <circle cx="28" cy="68" r="6" fill="#123A30" />
      <path d="M148 10L156 18L148 26L140 18Z" fill="#B83812" />
    </svg>
  );
}

interface FocusBlockCardProps {
  card: TodayCard;
  skillLabel: string;
  targetRole?: string;
  blocksPassed?: number;
  blocksTotal?: number;
  attachedGradeJob: Job | null;
  isCustomFocus: boolean;
  onClearCustomFocus: () => void;
  onPinCard: (card: TodayCard) => void;
  onBlockPassed: (blockId: string) => void;
  onNextBlock: () => Promise<void>;
  onDeferred: () => Promise<void>;
  onSwitchProvider: () => void;
}

function FocusBlockCard({
  card,
  skillLabel,
  targetRole,
  blocksPassed,
  blocksTotal,
  attachedGradeJob,
  isCustomFocus,
  onClearCustomFocus,
  onPinCard,
  onBlockPassed,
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
  const [, setAdvancing] = useState(false);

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
          onBlockPassed(block.id);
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
    [block.id, card, draftKey, onBlockPassed, onPinCard],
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
    <article className="card-paper space-y-6 border-l-4 border-l-field-pine p-5 sm:p-8">
      <div className="space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span
              title={PROOF_MEANING[card.proof_label]}
              className="inline-flex items-center gap-2 text-[13px] font-medium text-ink-muted"
            >
              <span>Pass to earn</span>
              <ProofStamp status={card.proof_label} size="sm" />
            </span>
            <Tag tone="stone">
              <span className="num-ui">{formatMinutes(block.minutes, block.minutes_measured)}</span>
            </Tag>
            {localStatus !== 'todo' && (
              <Tag tone={blockStatusTone(localStatus)}>{BLOCK_STATUS_TEXT[localStatus]}</Tag>
            )}
          </div>
          {isCustomFocus && (
            <button
              type="button"
              onClick={onClearCustomFocus}
              className="cursor-pointer text-[13px] font-medium text-accent underline underline-offset-2 hover:text-accent-hover"
            >
              Back to recommended
            </button>
          )}
        </div>

        <h2 className="type-h2 text-ink">
          {displayBlockTitle(block.title, card.resource_title, card.module_title)}
        </h2>

        {card.module_title && (
          <p className="text-[14px] text-ink-muted">
            <span className="font-medium text-ink">{card.module_title}</span>
            {card.resource_title && !sameName(card.module_title, card.resource_title)
              ? ` · ${card.resource_title}`
              : ''}
          </p>
        )}
      </div>

      {/* Step 1: Study */}
      <section
        aria-labelledby={`step-study-${block.id}`}
        className="space-y-3.5 rounded-[var(--radius-md)] border border-border bg-surface-muted p-5"
      >
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 id={`step-study-${block.id}`} className="type-h3 text-ink">
            Step 1 · Study the source
          </h3>
          <span className="num-ui text-[13px] text-ink-muted">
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
              className="group flex max-w-full items-center justify-between gap-3 rounded-[var(--radius-md)] border border-border-strong bg-surface px-4 py-3 text-left text-[15px] font-medium text-ink transition-colors hover:bg-ground"
            >
              <span className="min-w-0 break-words">
                {formatOpenLabel(card.resource_title, safeUrl)}
              </span>
              <span
                aria-hidden="true"
                className="shrink-0 text-accent transition-transform duration-180 group-hover:translate-x-0.5"
              >
                ↗
              </span>
            </a>
          </div>
        ) : (
          <p className="text-[14px] text-ink-muted">
            Study from your own notes or resource for {card.resource_title || card.module_title}.
          </p>
        )}

        {card.why && (
          <p className="text-[14px] leading-relaxed text-ink-muted">{card.why}</p>
        )}

        {(block.concepts || []).length > 0 && (
          <Disclosure label="Key points in this lesson" count={(block.concepts || []).length}>
            <ul className="list-disc space-y-1.5 pl-5 text-[14px] text-ink">
              {(block.concepts || []).map((concept) => (
                <li key={concept}>{concept}</li>
              ))}
            </ul>
          </Disclosure>
        )}
      </section>

      {/* Step 2: Prove it */}
      <section
        aria-labelledby={`step-prove-${block.id}`}
        className="space-y-4 border-t border-border pt-5"
      >
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 id={`step-prove-${block.id}`} className="type-h3 text-ink">
            Step 2 · Defend what you learned
          </h3>
          {localAttempts > 0 && (
            <span className="num-ui text-[13px] text-ink-muted">
              {localAttempts} {localAttempts === 1 ? 'attempt' : 'attempts'}
            </span>
          )}
        </div>

        <p className="text-[16px] leading-[1.6] text-ink">{block.prompt}</p>

        {((block.rubric && block.rubric.criteria) || []).length > 0 && (
          <details className="rounded-[var(--radius-md)] border border-border bg-surface-muted px-4 py-3 text-[13px] text-ink-muted">
            <summary className="cursor-pointer font-medium text-ink">
              What a good answer covers (<span className="num-ui">{block.rubric.criteria.length}</span>{' '}
              {block.rubric.criteria.length === 1 ? 'criterion' : 'criteria'})
            </summary>
            <ul className="mt-2.5 list-disc space-y-1.5 pl-4 text-ink">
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
            className="space-y-2 rounded-[var(--radius-md)] border border-border bg-surface-muted p-4 text-[14px] text-ink"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-[13px] font-semibold text-ink">Hint</span>
              <button
                type="button"
                onClick={() => setShowHint(false)}
                className="cursor-pointer text-[13px] font-medium text-ink-muted underline hover:text-ink"
              >
                Hide
              </button>
            </div>
            <ul className="list-disc space-y-1 pl-4 text-[14px] leading-relaxed text-ink">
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
                className="btn-secondary min-h-[34px] border-warning px-3 text-[12px] text-warning-ink"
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
          <div className="space-y-3 rounded-[var(--radius-md)] border border-border bg-surface-muted p-4 text-[14px]">
            {helpData.worked_example && (
              <div className="space-y-1">
                <p className="text-[13px] font-semibold text-ink">Worked example</p>
                <p className="whitespace-pre-wrap leading-relaxed text-ink">
                  {helpData.worked_example}
                </p>
              </div>
            )}

            {helpData.drill_prompt && (
              <div className="border-t border-border pt-3">
                {!showDrill ? (
                  <button
                    type="button"
                    onClick={() => {
                      setShowDrill(true);
                      answerRef.current?.focus();
                    }}
                    className="btn-secondary min-h-[36px] px-3.5 text-[13px]"
                  >
                    Try the smaller drill
                  </button>
                ) : (
                  <div className="space-y-1">
                    <p className="text-[13px] font-semibold text-ink">Smaller drill</p>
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
          <form onSubmit={(e) => void handleSubmitAnswer(e)} className="space-y-3.5">
            <div>
              <label htmlFor={`answer-${block.id}`} className="sr-only">
                Your answer for {block.title}
              </label>
              <textarea
                ref={answerRef}
                id={`answer-${block.id}`}
                rows={6}
                value={answer}
                onChange={(e) => handleAnswerChange(e.target.value)}
                disabled={gradeJobBusy}
                placeholder="Write your answer in your own words. Focus on concrete trade-offs and decisions."
                className="min-h-[160px] w-full min-w-0 rounded-[var(--radius-md)] border border-border-strong bg-surface px-3.5 py-3 text-[15px] leading-relaxed text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none disabled:opacity-60"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2.5">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => void handleDefer()}
                  disabled={deferring || gradeJobBusy}
                  className="btn-secondary min-h-[40px] px-3.5 text-[14px]"
                >
                  {deferring ? 'Deferring...' : 'Not now'}
                </button>
                <button
                  type="button"
                  onClick={() => setShowHint((v) => !v)}
                  disabled={gradeJobBusy}
                  className="btn-secondary min-h-[40px] px-3.5 text-[14px]"
                >
                  {showHint ? 'Hide hint' : 'Hint'}
                </button>
              </div>

              <button
                type="submit"
                disabled={submitting || gradeJobBusy}
                className="btn-primary"
              >
                {submitting ? 'Submitting...' : 'Submit answer'}
              </button>
            </div>
          </form>
        )}

        {gradeJobId && (
          <JobProgress
            jobId={gradeJobId}
            title="Grading your answer"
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

        {/* Passed Result */}
        {passedResult && (
          <PassResult
            passed
            proofLabel={card.proof_label}
            skillName={skillLabel}
            note={passedResult.feedback ?? ''}
            criteria={passedResult.results.map((r, idx) => ({
              text: r.text || criterionLookup.get(r.criterion_id)?.text || `Criterion ${idx + 1}`,
              met: true,
              note: r.note ?? '',
            }))}
            attempts={block.attempts}
            targetRole={targetRole}
            blocksPassed={blocksPassed}
            blocksTotal={blocksTotal}
            onContinue={() => void handleNextBlockClick()}
          />
        )}

        {/* Failed Result */}
        {failedResult && (
          <div
            aria-live="polite"
            className="card-paper space-y-4 border-l-4 border-l-danger p-5"
          >
            <div className="space-y-1.5">
              <p className="type-h2 text-ink">Not met yet</p>
              {failedResult.feedback && (
                <p className="text-[15px] leading-relaxed text-ink">{failedResult.feedback}</p>
              )}
            </div>

            {failedResult.results.length > 0 && (
              <ul className="space-y-2 border-t border-border pt-3">
                {failedResult.results.map((r, idx) => {
                  const criterion = criterionLookup.get(r.criterion_id);
                  const label = r.text || criterion?.text || `Criterion ${idx + 1}`;
                  return (
                    <li key={r.criterion_id || idx} className="flex items-start gap-2.5 text-[14px]">
                      <span
                        aria-label={r.met ? 'Met' : 'Not met'}
                        className={`mt-0.5 shrink-0 ${
                          r.met ? 'text-success' : 'text-danger'
                        }`}
                      >
                        {r.met ? (
                          <svg
                            className="h-4 w-4"
                            viewBox="0 0 16 16"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="2"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            aria-hidden="true"
                          >
                            <polyline points="3.5 8.5 6.5 11.5 12.5 4.5" />
                          </svg>
                        ) : (
                          <svg
                            className="h-4 w-4"
                            viewBox="0 0 16 16"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="2"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            aria-hidden="true"
                          >
                            <line x1="4" y1="4" x2="12" y2="12" />
                            <line x1="12" y1="4" x2="4" y2="12" />
                          </svg>
                        )}
                      </span>
                      <div className="min-w-0 flex-1 space-y-0.5">
                        <p className="font-medium text-ink">{label}</p>
                        {r.note && (
                          <p className="text-[13px] leading-relaxed text-ink-muted">{r.note}</p>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}

            <div className="flex flex-wrap items-center gap-2.5 pt-1">
              <button type="button" onClick={handleTryAgain} className="btn-primary">
                Try again
              </button>
              <button
                type="button"
                onClick={() => setShowHint(true)}
                className="btn-secondary"
              >
                Hint
              </button>
              {showWorkedExampleOffer && !helpData && (
                <button
                  type="button"
                  onClick={() => void handleLoadHelp()}
                  disabled={loadingHelp}
                  className="btn-secondary"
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

  const [focusedBlockId, setFocusedBlockId] = useState<string | null>(null);
  const [pinnedCard, setPinnedCard] = useState<TodayCard | null>(null);
  const [justPassedId, setJustPassedId] = useState<string | null>(null);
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

  const focusCard: TodayCard | null = useMemo(() => {
    const cardList = Array.isArray(cards) ? cards : [];
    if (pinnedCard) {
      const fromToday = cardList.find((c) => c.block.id === pinnedCard.block.id);
      if (fromToday) return fromToday;
      const fromPlan = buildCardFromPlan(pinnedCard.block.id, planMeta);
      if (fromPlan) return fromPlan;
      return pinnedCard;
    }
    if (focusedBlockId) {
      const fromToday = cardList.find((c) => c.block.id === focusedBlockId);
      if (fromToday) return fromToday;
      const fromPlan = buildCardFromPlan(focusedBlockId, planMeta);
      if (fromPlan) return fromPlan;
    }
    return cardList[0] ?? null;
  }, [pinnedCard, focusedBlockId, cards, planMeta]);

  const isCustomFocus = Boolean(
    !pinnedCard && focusedBlockId && Array.isArray(cards) && cards[0] && focusedBlockId !== cards[0].block.id,
  );

  const upNextItems: UpNext[] = useMemo(() => {
    const focusId = focusCard?.block.id;
    const fromHome = (home?.up_next ?? []).filter((item) => item.block_id !== focusId);
    if (fromHome.length > 0) {
      return fromHome.slice(0, 3);
    }
    const cardList = Array.isArray(cards) ? cards : [];
    return cardList
      .filter((c) => c.block.id !== focusId)
      .slice(0, 3)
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
    if (
      !(Array.isArray(cards) && cards.some((c) => c.block.id === blockId)) &&
      !planMeta?.blocks?.some((b) => b.id === blockId)
    ) {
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

  const handleBlockPassed = useCallback((blockId: string) => {
    setJustPassedId(blockId);
  }, []);

  const handleNextBlock = useCallback(async () => {
    setPinnedCard(null);
    setFocusedBlockId(null);
    setJustPassedId(null);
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
      <div className="bg-ground px-5 py-8 lg:px-8">
        <section
          aria-labelledby="today-empty-heading"
          className="card-paper mx-auto flex max-w-[760px] flex-col gap-5 p-6 sm:flex-row sm:items-center sm:justify-between sm:p-8"
        >
          <div className="space-y-3">
            <h1 id="today-empty-heading" className="type-h1 text-ink">
              No trail mapped yet
            </h1>
            <div className="space-y-2 text-[15px] leading-relaxed text-ink-muted">
              <p>
                Give Sidequest your background, the role you want, and 1 to 5 real job postings.
              </p>
              <p>
                It maps a weekly reading trail that fits your hours and stamps every skill you
                defend.
              </p>
            </div>
            <div className="pt-2">
              <button
                type="button"
                onClick={() => navigate('start')}
                className="btn-primary"
              >
                Build your plan
              </button>
            </div>
          </div>
          <TrailIllustration variant="map" />
        </section>
      </div>
    );
  }

  const week = home?.week ?? null;
  const currentSprint =
    (week
      ? planMeta?.plan?.sprints.find((s) => s.index === week.sprint_index)
      : undefined) ??
    planMeta?.plan?.sprints.find((s) => s.locked) ??
    planMeta?.plan?.sprints[0] ??
    null;

  // Build WeekRail nodes from sprint blocks
  const weekRailNodes: WeekRailNode[] = (() => {
    if (!currentSprint || !planMeta?.blocks) return [];
    const blockById = new Map(planMeta.blocks.map((b) => [b.id, b]));
    const modById = new Map(planMeta.modules.map((m) => [m.id, m]));
    const resById = new Map(planMeta.resources.map((r) => [r.id, r]));

    const rawBlocks = currentSprint.block_ids
      .map((bid) => blockById.get(bid))
      .filter((b): b is Block => Boolean(b));

    return rawBlocks.map((b) => {
      const mod = modById.get(b.module_id);
      const res = mod ? resById.get(mod.resource_id) : undefined;
      return {
        id: b.id,
        title: displayBlockTitle(b.title, res?.title, mod?.title),
        status: b.id === justPassedId ? 'passed' : b.status,
        minutes: b.minutes,
      };
    });
  })();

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
  const targetRoleLabel = home?.goal || planMeta?.profile?.role || '';
  const blocksPassedCount = week?.blocks_done ?? 0;
  const blocksTotalCount = week?.blocks_total ?? weekRailNodes.length;
  const stampsEarnedCount =
    skills.filter((s) => s.status === 'defended' || s.status === 'artifact_backed').length ||
    (home?.must_proven ?? 0);

  return (
    <section aria-labelledby="today-heading" className="min-h-screen bg-ground">
      {/* Hero Moment — Full-bleed Ochre Sun Week-Trail Header */}
      <div className="bg-field-ochre px-5 py-6 text-on-ochre lg:px-8 lg:py-7">
        <div className="mx-auto max-w-[1080px]">
          <div className="flex flex-wrap items-end justify-between gap-5">
            <div className="min-w-0 space-y-1.5">
              <div className="flex flex-wrap items-center gap-3">
                <h1 id="today-heading" className="type-h1 text-on-ochre">
                  {week ? `Week ${week.sprint_index} trail` : 'Today'}
                </h1>
                {home && home.open_updates > 0 && onOpenUpdates && (
                  <button
                    type="button"
                    onClick={onOpenUpdates}
                    className="num-ui inline-flex min-h-[32px] cursor-pointer items-center gap-1.5 rounded-[var(--radius-sm)] bg-[#161A18] px-3 py-1 text-[13px] font-semibold text-[#F2C14E] transition-opacity hover:opacity-90"
                  >
                    <span className="h-2 w-2 rounded-full bg-[#FF7A45]" aria-hidden="true" />
                    {home.open_updates} {home.open_updates === 1 ? 'update' : 'updates'}
                  </button>
                )}
              </div>
              {targetRoleLabel && (
                <p className="text-[15px] font-medium text-on-ochre-muted">
                  Target: {targetRoleLabel}
                </p>
              )}
            </div>

            <div className="flex flex-wrap items-end gap-6 sm:gap-8">
              <div>
                <div className="num-display text-on-ochre">
                  {blocksPassedCount}/{blocksTotalCount}
                </div>
                <div className="mt-1 text-[13px] font-medium text-on-ochre-muted">
                  blocks passed
                </div>
              </div>
              <div>
                <div className="num-display text-on-ochre">{stampsEarnedCount}</div>
                <div className="mt-1 text-[13px] font-medium text-on-ochre-muted">
                  stamps earned
                </div>
              </div>
            </div>
          </div>

          {home && (
            <div className="mt-6">
              <WeekRail
                home={home}
                nodes={weekRailNodes}
                activeBlockId={focusCard?.block.id ?? null}
                justPassedId={justPassedId}
                onSelectUpNext={(id) => void handleSelectUpNext(id)}
              />
            </div>
          )}
        </div>
      </div>

      {/* Lesson & Grading Area (Calm Neutral Ground) */}
      <div className="mx-auto grid max-w-[1080px] items-start gap-6 px-5 py-7 lg:grid-cols-[minmax(0,1fr)_300px] lg:px-8">
        <div className="min-w-0 space-y-5">
          {/* Time chips + Lighter task toggle */}
          <div className="card-paper flex flex-wrap items-center justify-between gap-3 px-4 py-3">
            <div
              className="flex flex-wrap items-center gap-2"
              role="group"
              aria-label="Time available"
            >
              <span className="mr-1 text-[13px] font-medium text-ink-muted">I have:</span>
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
                  className={`num-ui min-h-[36px] cursor-pointer rounded-[var(--radius-sm)] border px-3 text-[13px] transition-colors ${
                    minutes === opt
                      ? 'border-border-strong bg-field-pine text-on-pine'
                      : 'border-border bg-surface text-ink hover:bg-surface-muted'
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
              className={`min-h-[36px] cursor-pointer rounded-[var(--radius-sm)] border px-3.5 text-[13px] font-medium transition-colors ${
                lowEnergy
                  ? 'border-warning bg-warning-bg text-warning-ink'
                  : 'border-border bg-surface text-ink-muted hover:bg-surface-muted hover:text-ink'
              }`}
            >
              {lowEnergy ? 'Lighter task: On' : 'Lighter task'}
            </button>
          </div>

          {error && (
            <Banner
              tone="error"
              action={
                <button
                  type="button"
                  onClick={() => void loadAll()}
                  className="btn-secondary min-h-[34px] border-danger px-3 text-[12px] text-danger"
                >
                  Retry
                </button>
              }
            >
              {error}
            </Banner>
          )}

          {/* Focus Card */}
          {loading && !hasLoaded ? (
            <div className="card-paper p-6 text-[15px] text-ink-muted">
              Loading today&apos;s block…
            </div>
          ) : focusCard ? (
            <FocusBlockCard
              key={focusCard.block.id}
              card={focusCard}
              skillLabel={resolveSkillLabel(focusCard, planMeta, skillsById)}
              targetRole={targetRoleLabel || undefined}
              blocksPassed={blocksPassedCount}
              blocksTotal={blocksTotalCount}
              attachedGradeJob={
                activeGradeJob && activeGradeBlockId === focusCard.block.id
                  ? activeGradeJob
                  : null
              }
              isCustomFocus={isCustomFocus}
              onClearCustomFocus={() => {
                setPinnedCard(null);
                setFocusedBlockId(null);
              }}
              onPinCard={handlePinCard}
              onBlockPassed={handleBlockPassed}
              onNextBlock={handleNextBlock}
              onDeferred={handleDeferred}
              onSwitchProvider={onSwitchProvider}
            />
          ) : !error ? (
            <div className="card-paper flex flex-col gap-4 p-6 sm:flex-row sm:items-center sm:justify-between">
              <div className="space-y-3 text-[15px]">
                {preparingCount > 0 ? (
                  <>
                    <p className="type-h3 text-ink">Preparing your next blocks…</p>
                    <p className="text-[14px] text-ink-muted">
                      Sidequest is still writing the next module blocks in the background. Check
                      back shortly or inspect progress in your plan.
                    </p>
                    <div className="flex flex-wrap gap-2.5 pt-1">
                      <button
                        type="button"
                        onClick={() => void loadAll()}
                        className="btn-primary min-h-[40px] px-4 text-[14px]"
                      >
                        Refresh
                      </button>
                      <button
                        type="button"
                        onClick={() => navigate('plan')}
                        className="btn-secondary min-h-[40px] px-4 text-[14px]"
                      >
                        View plan
                      </button>
                    </div>
                  </>
                ) : isWeekDone ? (
                  <>
                    <p className="type-h2 text-ink">Week complete — summit reached.</p>
                    <p className="text-[14px] text-ink-muted">
                      {week?.next_boundary
                        ? `Next week opens ${formatDay(week.next_boundary)}.`
                        : 'Every block on this week’s trail is passed.'}{' '}
                      {nextWeekBlock ? 'Want a head start on the next leg?' : ''}
                    </p>
                    {nextWeekBlock ? (
                      <div className="space-y-3 rounded-[var(--radius-md)] border border-border bg-surface-muted p-4">
                        <div className="flex flex-wrap items-baseline justify-between gap-2">
                          <p className="font-semibold text-ink">{nextWeekBlock.title}</p>
                          <span className="num-ui text-[13px] text-ink-muted">
                            {formatMinutes(
                              nextWeekBlock.minutes,
                              nextWeekBlock.minutes_measured,
                            )}
                          </span>
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="button"
                            onClick={() => void handleSelectUpNext(nextWeekBlock.id)}
                            className="btn-primary min-h-[40px] px-4 text-[14px]"
                          >
                            Start this block
                          </button>
                          <button
                            type="button"
                            onClick={() => navigate('plan')}
                            className="btn-secondary min-h-[40px] px-4 text-[14px]"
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
                          className="btn-secondary min-h-[40px] px-4 text-[14px]"
                        >
                          View plan
                        </button>
                      </div>
                    )}
                  </>
                ) : currentSprintUnfinished && minutes === 20 ? (
                  <>
                    <p className="type-h3 text-ink">Nothing fits in 20 min — try 45m</p>
                    <p className="text-[14px] text-ink-muted">
                      Your remaining blocks this week need a slightly longer sitting.
                    </p>
                    <div className="flex flex-wrap gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => setMinutes(45)}
                        className="btn-primary min-h-[40px] px-4 text-[14px]"
                      >
                        Try 45m
                      </button>
                      {lowEnergy && (
                        <button
                          type="button"
                          onClick={() => setLowEnergy(false)}
                          className="btn-secondary min-h-[40px] px-4 text-[14px]"
                        >
                          Turn off Lighter task
                        </button>
                      )}
                    </div>
                  </>
                ) : currentSprintUnfinished && minutes === 45 ? (
                  <>
                    <p className="type-h3 text-ink">Nothing fits in 45 min — try 90m</p>
                    <p className="text-[14px] text-ink-muted">
                      Try a longer time window or turn off Lighter task to see your next block.
                    </p>
                    <div className="flex flex-wrap gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => setMinutes(90)}
                        className="btn-primary min-h-[40px] px-4 text-[14px]"
                      >
                        Try 90m
                      </button>
                      {lowEnergy && (
                        <button
                          type="button"
                          onClick={() => setLowEnergy(false)}
                          className="btn-secondary min-h-[40px] px-4 text-[14px]"
                        >
                          Turn off Lighter task
                        </button>
                      )}
                    </div>
                  </>
                ) : (
                  <>
                    <p className="type-h3 text-ink">Nothing queued for this sitting.</p>
                    <p className="text-[14px] text-ink-muted">
                      Open your plan to move unfinished blocks forward or inspect upcoming modules.
                    </p>
                    <div className="pt-1">
                      <button
                        type="button"
                        onClick={() => navigate('plan')}
                        className="btn-secondary min-h-[40px] px-4 text-[14px]"
                      >
                        View plan
                      </button>
                    </div>
                  </>
                )}
              </div>
              <TrailIllustration variant={isWeekDone ? 'summit' : 'map'} />
            </div>
          ) : null}

          {/* Quick recall */}
          {hasPassedBlock && retrieval && !recallDismissed && (
            <details className="card-paper px-5 py-4">
              <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2 text-[15px] font-medium text-ink">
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

              <div className="mt-3 space-y-3 border-t border-border pt-3">
                <div className="flex flex-wrap items-center justify-between gap-2 text-[13px] text-ink-muted">
                  <span>
                    {retrieval.module_title}
                    {retrieval.passed_on
                      ? ` · Passed ${formatShortDate(retrieval.passed_on)}`
                      : ''}
                  </span>
                  <button
                    type="button"
                    onClick={handleDismissRecall}
                    className="cursor-pointer text-[13px] text-ink-muted underline hover:text-ink"
                  >
                    Dismiss for this week
                  </button>
                </div>

                {retrieval.weakness_text && (
                  <p className="text-[13px] text-ink-muted">
                    Missed earlier: {retrieval.weakness_text}
                  </p>
                )}

                <p className="text-[15px] leading-relaxed text-ink">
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
                    className="w-full min-w-0 rounded-[var(--radius-md)] border border-border-strong bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
                  />
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2">
                  {retrievalSafeUrl ? (
                    <a
                      href={retrievalSafeUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-[13px] font-medium text-ink-muted underline decoration-border-strong underline-offset-2 hover:text-ink"
                    >
                      Review source ↗
                    </a>
                  ) : (
                    <span />
                  )}
                  <button
                    type="button"
                    onClick={handleDismissRecall}
                    className="btn-secondary min-h-[36px] px-3 text-[13px]"
                  >
                    Done with recall
                  </button>
                </div>
              </div>
            </details>
          )}
        </div>

        {/* Right Trail Sidebar */}
        <aside className="space-y-4 lg:sticky lg:top-6">
          {home && (
            <div className="card-paper space-y-3 p-5">
              <div className="flex items-baseline justify-between gap-2">
                <h2 className="type-h3 text-ink">Must-have proof</h2>
                <span className="num-ui text-[15px] text-ink">
                  {home.must_proven}/{home.must_total}
                </span>
              </div>
              <div className="h-2 w-full overflow-hidden rounded-[var(--radius-pill)] bg-surface-muted">
                <div
                  className="fill-bar h-full rounded-[var(--radius-pill)] bg-success"
                  style={{
                    width: `${
                      home.must_total > 0
                        ? Math.min(100, Math.round((home.must_proven / home.must_total) * 100))
                        : 0
                    }%`,
                  }}
                />
              </div>
              <p className="text-[13px] text-ink-muted">
                Pass grounded scenario checks to upgrade skills from self-assessed to Defended.
              </p>
            </div>
          )}

          {upNextItems.length > 0 && (
            <section aria-labelledby="up-next-heading" className="card-paper overflow-hidden">
              <div className="border-b border-border bg-surface-muted px-5 py-3">
                <h2 id="up-next-heading" className="type-h3 text-ink">
                  Up next on trail
                </h2>
              </div>
              <div className="divide-y divide-border">
                {upNextItems.map((item) => (
                  <button
                    key={item.block_id}
                    type="button"
                    onClick={() => void handleSelectUpNext(item.block_id)}
                    className="flex w-full cursor-pointer items-center justify-between gap-3 px-5 py-3.5 text-left transition-colors hover:bg-surface-muted/60"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-[14px] font-medium text-ink">{item.title}</p>
                      {item.module_title && (
                        <p className="truncate text-[12px] text-ink-muted">{item.module_title}</p>
                      )}
                    </div>
                    <span className="num-ui shrink-0 rounded-[var(--radius-sm)] bg-surface-muted px-2 py-0.5 text-[12px] text-ink-muted">
                      ~{Math.max(1, Math.round(item.minutes))}m
                    </span>
                  </button>
                ))}
              </div>
            </section>
          )}
        </aside>
      </div>
    </section>
  );
}
