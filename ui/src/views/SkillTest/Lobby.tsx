import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { getErrorMessage, getPlan, getProof } from '../../api/client';
import {
  extractTestIdFromJob,
  formatScore,
  getSkillTest,
  getSkillTestQuestionNumber,
  getSkillTestTotal,
  getSummaryQuestionNumber,
  getSummaryScore,
  isConflictError,
  listSkillTests,
  startSkillTest,
  type SkillTest,
  type SkillTestListResponse,
  type SkillTestSummary,
} from '../../api/skillTest';
import {
  LEVEL_LABELS,
  type Job,
  type PlanResponse,
  type SkillState,
} from '../../api/types';
import { Banner } from '../../components/Banner';
import { JobProgress } from '../../components/JobProgress';
import { ProofStamp, Tag } from '../../components/Tag';
import { levelTone } from '../../components/tagTones';
import { navigate } from '../../lib/router';
import { formatShortDate } from '../../utils/url';

export interface LobbyProps {
  planVersion: number | null;
  initialSkillId?: string;
  onSwitchProvider: () => void;
  onOpenRunner: (test: SkillTest) => void;
  onOpenReport: (test: SkillTest) => void;
}

interface SkillTestInfo {
  active: SkillTest | null;
  history: SkillTestSummary[];
  error?: string;
}

export function Lobby({
  planVersion,
  initialSkillId,
  onSwitchProvider,
  onOpenRunner,
  onOpenReport,
}: LobbyProps) {
  const [skills, setSkills] = useState<SkillState[]>([]);
  const [planMeta, setPlanMeta] = useState<PlanResponse | null>(null);
  const [testsBySkill, setTestsBySkill] = useState<Record<string, SkillTestInfo>>({});

  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [selectedSkillId, setSelectedSkillId] = useState<string | null>(
    initialSkillId ?? null,
  );

  const [starting, setStarting] = useState(false);
  const [startJobId, setStartJobId] = useState<string | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  const [retryStartAction, setRetryStartAction] = useState<(() => void) | null>(null);
  const [conflictActiveTest, setConflictActiveTest] = useState<SkillTest | null>(null);
  const [conflictMessage, setConflictMessage] = useState<string | null>(null);
  const [openingTestId, setOpeningTestId] = useState<string | null>(null);
  const hasLoadedRef = useRef(false);

  useEffect(() => {
    if (initialSkillId) {
      setSelectedSkillId(initialSkillId);
    }
  }, [initialSkillId]);

  const loadLobby = useCallback(async () => {
    const isInitial = !hasLoadedRef.current;
    if (isInitial) {
      setLoading(true);
    } else {
      setRefreshing(true);
    }
    setError(null);

    try {
      const [proofRes, planRes] = await Promise.all([
        getProof(),
        getPlan().catch(() => null),
      ]);
      setSkills(proofRes.skills);
      setPlanMeta(planRes);
      hasLoadedRef.current = true;

      const entries = await Promise.all(
        proofRes.skills.map(async (skill): Promise<[string, SkillTestInfo]> => {
          try {
            const res: SkillTestListResponse = await listSkillTests(skill.skill_id);
            return [
              skill.skill_id,
              { active: res.active ?? null, history: res.history ?? [] },
            ];
          } catch (err) {
            return [
              skill.skill_id,
              {
                active: null,
                history: [],
                error: getErrorMessage(err),
              },
            ];
          }
        }),
      );
      setTestsBySkill(Object.fromEntries(entries));
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void loadLobby();
  }, [loadLobby, planVersion]);

  const selectedSkill = useMemo(
    () => skills.find((s) => s.skill_id === selectedSkillId) ?? null,
    [skills, selectedSkillId],
  );

  const getSkillResources = useCallback(
    (skillId: string) => {
      if (!planMeta?.resources) return [];
      const moduleResourceIds = new Set(
        (planMeta.modules ?? [])
          .filter((m) => m.skills.includes(skillId) && Boolean(m.resource_id))
          .map((m) => m.resource_id),
      );
      return planMeta.resources.filter(
        (r) => r.skills.includes(skillId) || moduleResourceIds.has(r.id),
      );
    },
    [planMeta],
  );

  const retrySkillInfo = useCallback(async (skillId: string) => {
    try {
      const res: SkillTestListResponse = await listSkillTests(skillId);
      setTestsBySkill((prev) => ({
        ...prev,
        [skillId]: { active: res.active ?? null, history: res.history ?? [] },
      }));
    } catch (err) {
      setTestsBySkill((prev) => ({
        ...prev,
        [skillId]: {
          active: prev[skillId]?.active ?? null,
          history: prev[skillId]?.history ?? [],
          error: getErrorMessage(err),
        },
      }));
    }
  }, []);

  const openPreflight = (skillId: string) => {
    setSelectedSkillId(skillId);
    setStartError(null);
    setRetryStartAction(null);
    setStartJobId(null);
    setConflictActiveTest(null);
    setConflictMessage(null);
  };

  const handleOpenExistingTest = useCallback(
    async (testOrId: SkillTest | string, targetMode: 'runner' | 'report') => {
      const id = typeof testOrId === 'string' ? testOrId : testOrId.id;
      setStartError(null);
      setRetryStartAction(null);
      setOpeningTestId(id);
      try {
        const full = await getSkillTest(id);
        if (targetMode === 'report' || (full.status === 'completed' && full.report)) {
          onOpenReport(full);
        } else {
          onOpenRunner(full);
        }
      } catch (err) {
        setStartError(getErrorMessage(err));
        setRetryStartAction(() => () => void handleOpenExistingTest(testOrId, targetMode));
      } finally {
        setOpeningTestId(null);
      }
    },
    [onOpenReport, onOpenRunner],
  );

  const handleStartTest = useCallback(async (skillId: string, forceNew = false) => {
    setStartError(null);
    setRetryStartAction(null);
    setConflictActiveTest(null);
    setConflictMessage(null);
    setStarting(true);
    try {
      const job = await startSkillTest(skillId, forceNew);
      setStartJobId(job.id);
    } catch (err) {
      if (isConflictError(err)) {
        setConflictMessage('You already have an unfinished test for this skill.');
        try {
          const latest = await listSkillTests(skillId);
          setTestsBySkill((prev) => ({
            ...prev,
            [skillId]: {
              active: latest.active ?? null,
              history: latest.history ?? [],
            },
          }));
          if (latest.active) {
            setConflictActiveTest(latest.active);
          }
        } catch {
          // Keep generic 409 message if follow-up list fails
        }
      } else {
        setStartError(getErrorMessage(err));
        setRetryStartAction(() => () => void handleStartTest(skillId, forceNew));
      }
    } finally {
      setStarting(false);
    }
  }, []);

  const handleStartJobDone = useCallback(
    async (job: Job) => {
      setStartJobId(null);
      setRetryStartAction(null);
      const testId = extractTestIdFromJob(job);
      if (testId) {
        try {
          const created = await getSkillTest(testId);
          onOpenRunner(created);
          return;
        } catch (err) {
          setStartError(getErrorMessage(err));
          setRetryStartAction(() => () => void handleOpenExistingTest(testId, 'runner'));
          return;
        }
      }
      if (selectedSkillId) {
        try {
          const res = await listSkillTests(selectedSkillId);
          if (res.active) {
            onOpenRunner(res.active);
            return;
          }
        } catch (err) {
          setStartError(getErrorMessage(err));
          setRetryStartAction(() => () => void handleStartJobDone(job));
          return;
        }
      }
      setStartError('Test setup finished, but the new session could not be opened.');
      setRetryStartAction(
        selectedSkillId ? () => () => void handleStartTest(selectedSkillId, false) : null,
      );
    },
    [handleOpenExistingTest, handleStartTest, onOpenRunner, selectedSkillId],
  );

  const handleStartJobRetried = useCallback((newJob: Job) => {
    setStartJobId(newJob.id);
  }, []);

  if (loading && skills.length === 0) {
    return (
      <div className="mx-auto max-w-[1080px] px-5 py-8 lg:px-8">
        <div className="card-paper p-6 text-[15px] text-ink-muted">
          Loading skill tests...
        </div>
      </div>
    );
  }

  // Pre-flight screen for a selected skill (calm neutral ground)
  if (selectedSkill) {
    const info = testsBySkill[selectedSkill.skill_id];
    const activeTest = conflictActiveTest ?? info?.active ?? null;
    const history = info?.history ?? [];
    const completedHistory = history.filter(
      (item) => item.status === 'completed' || getSummaryScore(item) !== null,
    );
    const linkedResources = getSkillResources(selectedSkill.skill_id);
    const hasReadableSource = linkedResources.some(
      (r) => r.readable && (r.sections?.length ?? 0) > 0,
    );

    const knownGrounded: boolean | null =
      activeTest !== null
        ? activeTest.grounded
        : completedHistory[0]?.grounded !== undefined
          ? Boolean(completedHistory[0].grounded)
          : planMeta !== null
            ? hasReadableSource
            : null;

    const resumeQuestionNum = activeTest ? getSkillTestQuestionNumber(activeTest) : null;
    const resumeTotal = activeTest ? getSkillTestTotal(activeTest) : 20;

    return (
      <div className="min-h-screen bg-ground px-5 py-7 lg:px-8">
        <div className="mx-auto max-w-[740px] space-y-6">
          <div className="flex items-center justify-between gap-3">
            <button
              type="button"
              onClick={() => {
                setSelectedSkillId(null);
                setStartJobId(null);
                setStartError(null);
                setRetryStartAction(null);
                setConflictActiveTest(null);
                setConflictMessage(null);
              }}
              className="btn-secondary min-h-[38px] px-3.5 text-[14px]"
            >
              Back to all skills
            </button>
            {refreshing && <span className="text-[13px] text-ink-muted">Updating...</span>}
          </div>

          <section
            aria-label={`Pre-flight check for ${selectedSkill.name}`}
            className="card-paper space-y-5 p-6"
          >
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="space-y-1">
                <p className="num-ui text-[13px] text-ink-muted">20-question adaptive check</p>
                <h1 className="type-h1 text-ink">{selectedSkill.name}</h1>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Tag tone={levelTone(selectedSkill.level)}>
                  {LEVEL_LABELS[selectedSkill.level]}
                </Tag>
                <ProofStamp status={selectedSkill.status} size="md" />
              </div>
            </div>

            {knownGrounded === true && (
              <Banner tone="success">
                <p className="font-semibold">Defended-eligible</p>
                <p className="mt-0.5 text-[13px]">
                  Grounded in your reading sources. Scoring 80% or higher updates this skill to
                  Defended.
                </p>
              </Banner>
            )}

            {knownGrounded === false && (
              <Banner tone="warning">
                <p className="font-semibold">Topic check</p>
                <p className="mt-0.5 text-[13px]">
                  No readable source is linked to this skill yet. Questions check general topic
                  mastery and proof caps at Self-check until a grounded reading source is attached.
                </p>
              </Banner>
            )}

            {knownGrounded === null && (
              <div className="rounded-[var(--radius-md)] border border-border bg-surface-muted p-4 text-[14px] leading-relaxed text-ink-muted">
                Questions are anchored to your reading sources when available. Scoring 80% or higher
                earns Defended on grounded skills, or Self-check for ungrounded topic checks.
              </div>
            )}

            <div className="space-y-2.5 rounded-[var(--radius-md)] border border-border bg-surface-muted p-4">
              <h2 className="type-h3 text-ink">What this test covers</h2>
              <ul className="list-disc space-y-1.5 pl-4 text-[14px] text-ink">
                <li>20 adaptive questions across levels 1 to 3</li>
                <li>Reasoning follow-ups when an answer misses a concept</li>
                <li>Score 50% or higher for Familiar, 80% or higher for Confident</li>
              </ul>

              {linkedResources.length > 0 && (
                <div className="space-y-1 border-t border-border pt-3">
                  <p className="text-[12px] font-medium text-ink-muted">Linked sources</p>
                  <ul className="space-y-1 text-[13px] text-ink-muted">
                    {linkedResources.slice(0, 4).map((res) => (
                      <li key={res.id} className="truncate">
                        {res.title}
                        {res.publisher ? ` · ${res.publisher}` : ''}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>

            {startError && (
              <Banner
                tone="error"
                action={
                  retryStartAction ? (
                    <button
                      type="button"
                      onClick={retryStartAction}
                      className="btn-secondary min-h-[34px] border-danger px-3 text-[12px] text-danger"
                    >
                      Retry
                    </button>
                  ) : undefined
                }
              >
                {startError}
              </Banner>
            )}

            {conflictMessage && (
              <Banner
                tone="warning"
                action={
                  <div className="flex flex-wrap gap-2">
                    {activeTest && (
                      <button
                        type="button"
                        disabled={openingTestId !== null}
                        onClick={() => void handleOpenExistingTest(activeTest, 'runner')}
                        className="btn-primary min-h-[34px] px-3 text-[12px]"
                      >
                        Resume your test
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={starting}
                      onClick={() => void handleStartTest(selectedSkill.skill_id, true)}
                      className="btn-secondary min-h-[34px] px-3 text-[12px]"
                    >
                      Start a fresh test
                    </button>
                  </div>
                }
              >
                {conflictMessage}
              </Banner>
            )}

            {startJobId ? (
              <JobProgress
                jobId={startJobId}
                title={`Preparing ${selectedSkill.name} skill test`}
                onDone={(job) => void handleStartJobDone(job)}
                onRetried={handleStartJobRetried}
                onSwitchProvider={onSwitchProvider}
              />
            ) : (
              <div className="flex flex-wrap items-center justify-end gap-2.5 pt-1">
                {activeTest ? (
                  <>
                    <button
                      type="button"
                      disabled={starting || openingTestId !== null}
                      onClick={() => void handleStartTest(selectedSkill.skill_id, true)}
                      className="btn-secondary"
                    >
                      Start a fresh test
                    </button>
                    <button
                      type="button"
                      disabled={starting || openingTestId !== null}
                      onClick={() => void handleOpenExistingTest(activeTest, 'runner')}
                      className="btn-primary"
                    >
                      {openingTestId === activeTest.id
                        ? 'Opening...'
                        : `Resume Q${resumeQuestionNum}/${resumeTotal}`}
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    disabled={starting}
                    onClick={() => void handleStartTest(selectedSkill.skill_id, false)}
                    className="btn-primary"
                  >
                    {starting ? 'Starting...' : 'Start 20-question test'}
                  </button>
                )}
              </div>
            )}
          </section>

          {completedHistory.length > 0 && (
            <section
              aria-labelledby="skill-history-heading"
              className="card-paper space-y-3 p-6"
            >
              <h2 id="skill-history-heading" className="type-h3 text-ink">
                Past attempts
              </h2>
              <ul className="divide-y divide-border">
                {completedHistory.map((item) => {
                  const score = getSummaryScore(item);
                  return (
                    <li
                      key={item.id}
                      className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-1 last:pb-0"
                    >
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-2.5">
                          {score !== null && (
                            <span className="num-ui text-[16px] text-ink">
                              {formatScore(score)}
                            </span>
                          )}
                          <Tag tone={item.grounded ? 'sage' : 'amber'}>
                            {item.grounded ? 'Defended check' : 'Topic check'}
                          </Tag>
                        </div>
                        <p className="text-[12px] text-ink-muted">
                          {formatShortDate(item.updated_at || item.created_at)}
                        </p>
                      </div>

                      <button
                        type="button"
                        disabled={openingTestId !== null}
                        onClick={() => void handleOpenExistingTest(item.id, 'report')}
                        className="btn-secondary min-h-[36px] px-3 text-[13px]"
                      >
                        {openingTestId === item.id ? 'Loading...' : 'View report'}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}
        </div>
      </div>
    );
  }

  // Main Lobby view (calm neutral ground)
  return (
    <div className="min-h-screen bg-ground px-5 py-7 lg:px-8">
      <div className="mx-auto max-w-[1080px] space-y-7">
        <header className="flex flex-wrap items-end justify-between gap-4 border-b border-border pb-5">
          <div className="space-y-1.5">
            <h1 className="type-h1 text-ink">Skill tests</h1>
            <p className="type-lead text-ink-muted">
              20-question adaptive checks that verify what you know and pinpoint gaps to review.
            </p>
          </div>
          {refreshing && <span className="text-[13px] text-ink-muted">Updating...</span>}
        </header>

        {error && (
          <Banner
            tone="error"
            action={
              <button
                type="button"
                onClick={() => void loadLobby()}
                className="btn-secondary min-h-[34px] border-danger px-3 text-[12px] text-danger"
              >
                Retry
              </button>
            }
          >
            {error}
          </Banner>
        )}

        {startError && (
          <Banner
            tone="error"
            action={
              retryStartAction ? (
                <button
                  type="button"
                  onClick={retryStartAction}
                  className="btn-secondary min-h-[34px] border-danger px-3 text-[12px] text-danger"
                >
                  Retry
                </button>
              ) : undefined
            }
          >
            {startError}
          </Banner>
        )}

        {skills.length === 0 ? (
          <section className="card-paper space-y-3 p-6">
            <h2 className="type-h2 text-ink">No skills in your plan yet</h2>
            <p className="text-[15px] text-ink-muted">
              Finish building your study plan to unlock 20-question skill tests for your target
              skills.
            </p>
            <div className="pt-1">
              <button
                type="button"
                onClick={() => navigate('plan')}
                className="btn-primary"
              >
                Go to plan
              </button>
            </div>
          </section>
        ) : (
          <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
            {skills.map((skill) => {
              const info = testsBySkill[skill.skill_id];
              const active = info?.active ?? null;
              const history = info?.history ?? [];
              const latestCompleted = history.find(
                (h) => h.status === 'completed' || getSummaryScore(h) !== null,
              );
              const lastScore = latestCompleted ? getSummaryScore(latestCompleted) : null;

              const linkedResources = getSkillResources(skill.skill_id);
              const hasReadable = linkedResources.some(
                (r) => r.readable && (r.sections?.length ?? 0) > 0,
              );
              const activeQNum = active ? getSkillTestQuestionNumber(active) : null;
              const activeTotal = active ? getSkillTestTotal(active) : 20;
              const summaryResumeQNum =
                !active && history[0]?.status === 'active'
                  ? getSummaryQuestionNumber(history[0])
                  : null;

              return (
                <article
                  key={skill.skill_id}
                  className="card-paper flex flex-col justify-between gap-4 p-5"
                >
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <h2 className="type-h3 text-ink">{skill.name}</h2>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Tag tone={levelTone(skill.level)}>
                          {LEVEL_LABELS[skill.level]}
                        </Tag>
                        <ProofStamp status={skill.status} size="sm" />
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-2 text-[13px]">
                      {active && activeQNum !== null && (
                        <Tag tone="sky">
                          <span className="num-ui">
                            Resume Q{activeQNum}/{activeTotal}
                          </span>
                        </Tag>
                      )}
                      {!active && summaryResumeQNum !== null && (
                        <Tag tone="sky">
                          <span className="num-ui">Resume Q{summaryResumeQNum}/20</span>
                        </Tag>
                      )}
                      {lastScore !== null && (
                        <span className="num-ui text-ink">
                          Last score: {formatScore(lastScore)}
                        </span>
                      )}
                      {lastScore === null && !active && (
                        <span className="text-ink-muted">Not tested yet</span>
                      )}
                    </div>

                    <div className="space-y-1 rounded-[var(--radius-md)] bg-surface-muted p-3.5">
                      {linkedResources.length > 0 ? (
                        <>
                          <p className="text-[12px] font-semibold text-ink">
                            {hasReadable ? 'Grounded syllabus' : 'Topic syllabus'}
                          </p>
                          <p className="truncate text-[13px] text-ink-muted">
                            {linkedResources.map((r) => r.title).join(' · ')}
                          </p>
                        </>
                      ) : (
                        <p className="text-[13px] text-ink-muted">
                          Topic check across 20 adaptive questions (levels 1 to 3).
                        </p>
                      )}
                    </div>

                    {info?.error && (
                      <Banner
                        tone="error"
                        action={
                          <button
                            type="button"
                            onClick={() => void retrySkillInfo(skill.skill_id)}
                            className="btn-secondary min-h-[30px] border-danger px-2.5 text-[12px] text-danger"
                          >
                            Retry
                          </button>
                        }
                      >
                        <span className="text-[12px]">
                          Could not check test history for this skill.
                        </span>
                      </Banner>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
                    {latestCompleted && (
                      <button
                        type="button"
                        disabled={openingTestId !== null}
                        onClick={() =>
                          void handleOpenExistingTest(latestCompleted.id, 'report')
                        }
                        className="btn-secondary min-h-[38px] px-3.5 text-[13px]"
                      >
                        {openingTestId === latestCompleted.id ? 'Opening...' : 'Last report'}
                      </button>
                    )}

                    {active && activeQNum !== null ? (
                      <>
                        <button
                          type="button"
                          onClick={() => openPreflight(skill.skill_id)}
                          className="btn-secondary min-h-[38px] px-3.5 text-[13px]"
                        >
                          Options
                        </button>
                        <button
                          type="button"
                          disabled={openingTestId !== null}
                          onClick={() => void handleOpenExistingTest(active, 'runner')}
                          className="btn-primary min-h-[38px] px-4 text-[13px]"
                        >
                          {openingTestId === active.id
                            ? 'Opening...'
                            : `Resume Q${activeQNum}/${activeTotal}`}
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        onClick={() => openPreflight(skill.skill_id)}
                        className="btn-primary min-h-[38px] px-4 text-[13px]"
                      >
                        {lastScore !== null ? 'Retake test' : 'Start test'}
                      </button>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
