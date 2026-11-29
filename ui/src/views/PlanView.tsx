import { useCallback, useEffect, useState } from 'react';
import {
  addResource,
  adjustPlan,
  getErrorMessage,
  getPlan,
  getProof,
  rebalancePlan,
  startStandingCheck,
} from '../api/client';
import {
  type Block,
  type Module,
  type PlanAdjustRequest,
  type PlanResponse,
  type ProofResponse,
  type ProofStatus,
} from '../api/types';
import { Banner } from '../components/Banner';
import { ProofCard } from '../components/brand/ProofCard';
import { type ProofTier } from '../components/brand/ProofStamp';
import { TrailPattern } from '../components/brand/TrailPattern';
import { JobProgress } from '../components/JobProgress';
import { JourneyTimeline, type JourneyModule } from '../components/JourneyTimeline';
import { Modal } from '../components/Modal';
import { ProofStamp, Tag } from '../components/Tag';
import { TestoutPanel } from '../components/TestoutPanel';
import { formatDay, hostOf } from '../lib/labels';
import { navigate } from '../lib/router';
import { safeExternalUrl } from '../utils/url';
import { SkillsPanel } from './ProofView';

interface PlanViewProps {
  planVersion?: number | null;
  onSwitchProvider: () => void;
}

interface TestoutModalState {
  open: boolean;
  moduleId: string;
  moduleTitle: string;
  queue?: string[];
  queueIndex?: number;
}

const TIER_RANK: Record<ProofStatus, number> = {
  self_assessed: 0,
  self_check: 1,
  defended: 2,
  artifact_backed: 3,
};

export function PlanView({ planVersion, onSwitchProvider }: PlanViewProps) {
  const [data, setData] = useState<PlanResponse | null>(null);
  const [proofData, setProofData] = useState<ProofResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [adjusting, setAdjusting] = useState(false);
  const [adjustJobId, setAdjustJobId] = useState<string | null>(null);
  const [rebalancing, setRebalancing] = useState(false);

  // Testout Modal state
  const [testoutModal, setTestoutModal] = useState<TestoutModalState | null>(null);
  const [startingStanding, setStartingStanding] = useState(false);

  // ProofCard export modal
  const [proofCardModule, setProofCardModule] = useState<JourneyModule | null>(null);

  // Add resource modal
  const [showAddResourceModal, setShowAddResourceModal] = useState(false);
  const [resSkillId, setResSkillId] = useState('');
  const [resTitle, setResTitle] = useState('');
  const [resUrl, setResUrl] = useState('');
  const [resText, setResText] = useState('');
  const [addingRes, setAddingRes] = useState(false);

  const loadPlan = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [response, proofRes] = await Promise.all([
        getPlan(),
        getProof().catch(() => null),
      ]);
      setData(response);
      if (proofRes) setProofData(proofRes);
      if (response.gaps.length > 0 && !resSkillId) {
        setResSkillId(response.gaps[0].skill_id);
      }
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [resSkillId]);

  useEffect(() => {
    void loadPlan();
  }, [loadPlan, planVersion]);

  const handleAdjust = async (req: PlanAdjustRequest) => {
    setError(null);
    setNotice(null);
    setAdjusting(true);
    try {
      const job = await adjustPlan(req);
      setAdjustJobId(job.id);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setAdjusting(false);
    }
  };

  const handleAdjustDone = useCallback(() => {
    setAdjustJobId(null);
    setNotice('Plan updated.');
    void loadPlan();
  }, [loadPlan]);

  const handleRebalance = async () => {
    setError(null);
    setNotice(null);
    setRebalancing(true);
    try {
      const updatedPlan = await rebalancePlan();
      setData((prev) => (prev ? { ...prev, plan: updatedPlan } : prev));
      setNotice('Unfinished blocks from earlier sprints were moved forward.');
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setRebalancing(false);
    }
  };

  const handleStartStandingCheck = async () => {
    setError(null);
    setNotice(null);
    setStartingStanding(true);
    try {
      const res = await startStandingCheck();
      if (!res.module_ids || res.module_ids.length === 0) {
        setNotice('No eligible must-have modules to test out of right now.');
        return;
      }
      const firstModId = res.module_ids[0];
      const mod = data?.modules.find((m) => m.id === firstModId);
      setTestoutModal({
        open: true,
        moduleId: firstModId,
        moduleTitle: mod?.title ?? firstModId,
        queue: res.module_ids,
        queueIndex: 0,
      });
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setStartingStanding(false);
    }
  };

  const handleAdvanceStanding = () => {
    if (!testoutModal?.queue) return;
    const nextIdx = (testoutModal.queueIndex ?? 0) + 1;
    if (nextIdx < testoutModal.queue.length) {
      const nextModId = testoutModal.queue[nextIdx];
      const mod = data?.modules.find((m) => m.id === nextModId);
      setTestoutModal({
        open: true,
        moduleId: nextModId,
        moduleTitle: mod?.title ?? nextModId,
        queue: testoutModal.queue,
        queueIndex: nextIdx,
      });
    } else {
      setTestoutModal(null);
      setNotice('Finished standing test-out check. Skills updated.');
      void loadPlan();
    }
  };

  const openModuleTestout = (mod: Module) => {
    setTestoutModal({
      open: true,
      moduleId: mod.id,
      moduleTitle: mod.title,
    });
  };

  const closeTestoutModal = () => {
    setTestoutModal(null);
  };

  const handleAddResource = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!resSkillId || (!resUrl.trim() && !resText.trim())) {
      setError('Choose a skill and enter a URL or paste notes/syllabus text.');
      return;
    }
    setError(null);
    setAddingRes(true);
    try {
      await addResource({
        skill_id: resSkillId,
        title: resTitle.trim() || undefined,
        url: resUrl.trim() || undefined,
        text: resText.trim() || undefined,
      });
      setResTitle('');
      setResUrl('');
      setResText('');
      setShowAddResourceModal(false);
      setNotice('Resource saved.');
      await loadPlan();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setAddingRes(false);
    }
  };

  if (loading && !data) {
    return (
      <div className="mx-auto max-w-[1080px] px-5 py-8 lg:px-8">
        <div className="card-paper p-6 text-[15px] text-ink-muted">
          Loading your expedition map...
        </div>
      </div>
    );
  }

  if (!data?.plan) {
    return (
      <div className="mx-auto max-w-[1080px] px-5 py-8 lg:px-8">
        <section className="card-paper space-y-4 p-6 sm:p-8">
          <h1 className="type-h1 text-ink">Plan</h1>
          <p className="text-[15px] text-ink-muted">
            You haven&apos;t built a plan yet. Complete onboarding to generate your sprints and
            modules.
          </p>
          <div>
            <button
              type="button"
              onClick={() => navigate('start')}
              className="btn-primary"
            >
              Start onboarding
            </button>
          </div>
        </section>
      </div>
    );
  }

  const { plan, modules, resources, gaps } = data;
  const moduleById = new Map(modules.map((m) => [m.id, m]));
  const resourceById = new Map(resources.map((r) => [r.id, r]));
  const blocksById = new Map<string, Block>((data.blocks ?? []).map((b) => [b.id, b]));
  const blocksByModuleId = new Map<string, Block[]>();
  for (const b of data.blocks ?? []) {
    const arr = blocksByModuleId.get(b.module_id) ?? [];
    arr.push(b);
    blocksByModuleId.set(b.module_id, arr);
  }

  const skillStatusById = new Map<string, ProofStatus>();
  const tierCounts: Record<ProofStatus, number> = {
    self_assessed: 0,
    self_check: 0,
    defended: 0,
    artifact_backed: 0,
  };
  for (const sk of proofData?.skills ?? []) {
    skillStatusById.set(sk.skill_id, sk.status);
    tierCounts[sk.status] += 1;
  }

  const totalBlocksCount = (data.blocks ?? []).length;
  const passedBlocksCount = (data.blocks ?? []).filter((b) => b.status === 'passed').length;
  const completePercent =
    totalBlocksCount > 0 ? Math.round((passedBlocksCount / totalBlocksCount) * 100) : 0;

  const { feasibility } = plan;

  const todayIso = new Date().toISOString().slice(0, 10);
  const thisWeekSprint =
    plan.sprints.find((s) => s.start <= todayIso && todayIso <= s.end) ??
    plan.sprints.find((s) => s.locked) ??
    plan.sprints[0];
  const thisWeekIndex = thisWeekSprint?.index ?? 1;

  const earlierSprints = plan.sprints.filter((s) => s.index < thisWeekIndex);
  const hasEarlierUnfinishedBlocks = earlierSprints.some((s) =>
    s.block_ids.some((bid) => {
      const b = blocksById.get(bid);
      return b && b.status !== 'passed';
    }),
  );

  const neededHours = Math.round(feasibility.needed_hours);
  const availableHours = Math.round(feasibility.available_hours);
  const deadlineStr = data.profile?.deadline ? formatDay(data.profile.deadline) : '';
  const deadlineText = deadlineStr ? ` before ${deadlineStr}` : '';
  const noDeadline = !data.profile?.deadline;
  const hpw = data.profile?.hours_per_week ?? 0;
  const weeksNeeded = hpw > 0 ? Math.max(1, Math.ceil(neededHours / hpw)) : 0;
  const provisional = Boolean(plan.provisional);
  const feasibilitySummary =
    noDeadline && weeksNeeded > 0
      ? `About ${neededHours} h of must-have work: roughly ${weeksNeeded} ${weeksNeeded === 1 ? 'week' : 'weeks'} at ${hpw} h a week. No deadline, so go at your pace.`
      : `About ${neededHours} h of must-have work; you have ${availableHours} h${deadlineText}. ${
          feasibility.fits ? 'Fits.' : 'Needs adjustment.'
        }`;
  const showAsFits = feasibility.fits || noDeadline;

  const todayDateLabel = new Date().toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });

  return (
    <section aria-labelledby="plan-heading" className="min-h-screen bg-ground text-ink">
      {/* Hero Moment — Full-bleed Atlas Cobalt Expedition Header */}
      <header className="relative overflow-hidden bg-field-cobalt px-5 py-6 text-on-cobalt lg:px-8 lg:py-8">
        <TrailPattern
          variant="contours"
          tone="cobalt"
          className="pointer-events-none absolute right-0 bottom-0 h-[240px] w-[340px] opacity-85"
        />

        <div className="relative z-10 mx-auto max-w-[1080px] space-y-5">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="space-y-1.5">
              <p className="num-ui text-[13px] text-on-cobalt-muted">
                Plan v{plan.version} · Created {formatDay(plan.created_at)}
              </p>
              <h1 id="plan-heading" className="type-h1 text-on-cobalt">
                Your expedition map.
              </h1>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              {hasEarlierUnfinishedBlocks && (
                <button
                  type="button"
                  onClick={() => void handleRebalance()}
                  disabled={rebalancing || Boolean(adjustJobId)}
                  className="min-h-[44px] cursor-pointer rounded-[var(--radius-md)] border border-[#C4D9E6] bg-transparent px-4 text-[14px] font-medium text-on-cobalt transition-colors hover:bg-field-cobalt-line disabled:opacity-45"
                >
                  {rebalancing ? 'Moving blocks...' : 'Move unfinished blocks forward'}
                </button>
              )}

              <button
                type="button"
                onClick={() => void handleStartStandingCheck()}
                disabled={startingStanding || Boolean(adjustJobId)}
                className="btn-primary"
              >
                {startingStanding ? 'Checking...' : 'Already know some of this? Test out'}
              </button>
            </div>
          </div>

          <div className="flex flex-wrap items-end justify-between gap-6 border-t border-field-cobalt-line pt-5">
            <div className="flex flex-wrap items-end gap-8">
              <div>
                <div className="num-display text-on-cobalt">{completePercent}%</div>
                <div className="mt-1 text-[13px] text-on-cobalt-muted">complete</div>
              </div>
              <div>
                <div className="num-display text-on-cobalt">{plan.sprints.length}</div>
                <div className="mt-1 text-[13px] text-on-cobalt-muted">
                  {plan.sprints.length === 1 ? 'week' : 'weeks'}
                </div>
              </div>
            </div>

            {proofData && (
              <div
                aria-label="Proof tier counts"
                className="flex flex-wrap items-center gap-2.5"
              >
                {(
                  [
                    'artifact_backed',
                    'defended',
                    'self_check',
                    'self_assessed',
                  ] as ProofStatus[]
                ).map((st) => (
                  <div
                    key={st}
                    className="inline-flex items-center gap-2 rounded-[var(--radius-sm)] bg-[#102F42] px-2.5 py-1"
                  >
                    <ProofStamp status={st} size="sm" />
                    <span className="num-ui text-[13px] text-on-cobalt">
                      {tierCounts[st]}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </header>

      <div className="mx-auto max-w-[1080px] space-y-7 px-5 py-7 lg:px-8">
        {error && (
          <Banner
            tone="error"
            action={
              <button
                type="button"
                onClick={() => void loadPlan()}
                className="btn-secondary min-h-[34px] border-danger px-3 text-[12px] text-danger"
              >
                Retry
              </button>
            }
          >
            {error}
          </Banner>
        )}

        {notice && <Banner tone="success">{notice}</Banner>}

        {adjustJobId && (
          <JobProgress
            jobId={adjustJobId}
            title="Adjusting your plan"
            onDone={handleAdjustDone}
            onSwitchProvider={onSwitchProvider}
          />
        )}

        {/* Summary card in plain words */}
        <div
          className={`card-paper p-5 text-[15px] ${
            showAsFits ? '' : 'border-l-4 border-l-warning bg-warning-bg text-warning-ink'
          }`}
        >
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <p className="font-medium text-ink">{feasibilitySummary}</p>
            <span className="text-[12px] text-ink-muted">~ marks estimated hours</span>
          </div>
          {provisional && (
            <p className="mt-2 text-[13px] text-ink-muted">
              Your first weeks are ready. Sidequest is still finding resources for the remaining
              skills, so these totals will grow in a few minutes.
            </p>
          )}

          {!showAsFits && feasibility.actions && feasibility.actions.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-2">
              {feasibility.actions.map((act) => (
                <button
                  key={act.label}
                  type="button"
                  disabled={adjusting || Boolean(adjustJobId)}
                  onClick={() => void handleAdjust({ choice: act.choice, value: act.value })}
                  className="btn-secondary min-h-[36px] border-warning px-3 text-[13px] text-warning-ink"
                >
                  {act.label}
                </button>
              ))}
            </div>
          )}
        </div>

        {(data.covered?.length ?? 0) > 0 && (
          <details className="card-paper px-5 py-3.5 text-[14px]">
            <summary className="cursor-pointer font-medium text-ink">
              Already covered (<span className="num-ui">{data.covered?.length}</span>): skipped in
              your plan
            </summary>
            <p className="mt-2 text-[13px] text-ink-muted">
              Your target jobs ask for these and your background already meets the bar, so they are
              not in the schedule. Use Test out if you want to prove any of them.
            </p>
            <ul className="mt-3 flex flex-wrap gap-2">
              {data.covered?.map((c) => (
                <li key={c.skill_id}>
                  <Tag tone="stone">
                    {c.name} · {c.level.toLowerCase()}
                  </Tag>
                </li>
              ))}
            </ul>
          </details>
        )}

        {/* Schedule Timeline */}
        <section aria-labelledby="schedule-heading" className="space-y-4">
          <h2 id="schedule-heading" className="type-h2 text-ink">
            Weekly trail
          </h2>
          <JourneyTimeline
            weeks={plan.sprints.map((sprint) => {
              const sprintModules = sprint.module_ids
                .map((id) => moduleById.get(id))
                .filter((m): m is Module => Boolean(m));
              return {
                index: sprint.index,
                start: sprint.start,
                end: sprint.end,
                isCurrent: sprint.index === thisWeekIndex,
                isPast: sprint.index < thisWeekIndex,
                blocksDone: sprint.block_ids.filter(
                  (bid) => blocksById.get(bid)?.status === 'passed',
                ).length,
                blocksTotal: sprint.block_ids.length,
                modules: sprintModules.map((mod) => {
                  const resource = resourceById.get(mod.resource_id);
                  const modBlocks = blocksByModuleId.get(mod.id) ?? [];
                  let highestStatus: ProofStatus | undefined;
                  for (const sid of mod.skills || []) {
                    const st = skillStatusById.get(sid);
                    if (st && (!highestStatus || TIER_RANK[st] > TIER_RANK[highestStatus])) {
                      highestStatus = st;
                    }
                  }
                  return {
                    id: mod.id,
                    title: mod.title,
                    hours: Math.round(mod.hours * 10) / 10,
                    hoursEstimated: !mod.hours_measured,
                    must: mod.must,
                    status: mod.error ? 'error' : mod.status,
                    skills: (mod.skills || []).map(
                      (sid) => gaps.find((g) => g.skill_id === sid)?.name ?? sid,
                    ),
                    proofTier: highestStatus
                      ? (highestStatus.replace('_', '-') as ProofTier)
                      : undefined,
                    url: safeExternalUrl(resource?.url) ?? undefined,
                    host: resource?.url ? hostOf(resource.url) : undefined,
                    passed:
                      modBlocks.length > 0 && modBlocks.every((bk) => bk.status === 'passed'),
                    examPrep: mod.category === 'certification' || mod.category === 'license',
                    error: mod.error || undefined,
                    unreadable: Boolean(resource && !resource.readable),
                  };
                }),
              };
            })}
            onTestOut={(id) => {
              const mod = moduleById.get(id);
              if (mod) openModuleTestout(mod);
            }}
            onAddResource={(id) => {
              const mod = moduleById.get(id);
              setResSkillId(mod?.skills[0] || gaps[0]?.skill_id || '');
              setShowAddResourceModal(true);
            }}
            onOpenProofCard={(mod) => setProofCardModule(mod)}
          />
        </section>

        {/* Skills & Proof */}
        <section aria-labelledby="skills-section-heading" className="border-t border-border pt-8">
          <h2 id="skills-section-heading" className="type-h2 mb-4 text-ink">
            Skills &amp; proof stamps
          </h2>
          <SkillsPanel
            onSwitchProvider={onSwitchProvider}
            targetRole={data.profile?.role}
          />
        </section>
      </div>

      {/* ProofCard modal for passed modules */}
      {proofCardModule && (
        <ProofCard
          open={Boolean(proofCardModule)}
          onClose={() => setProofCardModule(null)}
          mode="proof"
          skillName={proofCardModule.skills[0] || proofCardModule.title}
          tier={
            proofCardModule.proofTier === 'artifact-backed'
              ? 'artifact-backed'
              : 'defended'
          }
          targetRole={data.profile?.role}
          dateLabel={todayDateLabel}
          blocksPassed={
            (blocksByModuleId.get(proofCardModule.id) ?? []).filter(
              (b) => b.status === 'passed',
            ).length
          }
          blocksTotal={(blocksByModuleId.get(proofCardModule.id) ?? []).length}
        />
      )}

      {/* Testout Modal */}
      <Modal
        open={Boolean(testoutModal?.open)}
        title={
          testoutModal?.queue
            ? `Where do I stand? (${(testoutModal.queueIndex ?? 0) + 1} of ${testoutModal.queue.length})`
            : `Test out · ${testoutModal?.moduleTitle ?? ''}`
        }
        onClose={closeTestoutModal}
      >
        {testoutModal && (
          <TestoutPanel
            moduleId={testoutModal.moduleId}
            moduleTitle={testoutModal.moduleTitle}
            headerLabel={
              testoutModal.queue
                ? `Standing check · ${(testoutModal.queueIndex ?? 0) + 1} of ${testoutModal.queue.length}`
                : 'Module test-out'
            }
            onClose={closeTestoutModal}
            onCompleted={({ passed }) => {
              if (passed) {
                setNotice(`Passed test-out for "${testoutModal.moduleTitle}".`);
                void loadPlan();
              }
            }}
            onSwitchProvider={onSwitchProvider}
            nextLabel={
              testoutModal.queue &&
              (testoutModal.queueIndex ?? 0) + 1 < testoutModal.queue.length
                ? 'Next module →'
                : testoutModal.queue
                  ? 'Finish check'
                  : undefined
            }
            onNext={testoutModal.queue ? handleAdvanceStanding : undefined}
          />
        )}
      </Modal>

      {/* Add Resource Modal */}
      <Modal
        open={showAddResourceModal}
        title="Add your own resource"
        onClose={() => setShowAddResourceModal(false)}
      >
        <form onSubmit={(e) => void handleAddResource(e)} className="space-y-4">
          <p className="text-[14px] text-ink-muted">
            Attach a custom course, book, or outline to close a skill gap in your plan.
          </p>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="res-skill" className="block text-[13px] font-medium text-ink-muted">
                Skill gap
              </label>
              <select
                id="res-skill"
                value={resSkillId}
                onChange={(e) => setResSkillId(e.target.value)}
                className="mt-1 w-full rounded-[var(--radius-md)] border border-border-strong bg-surface px-3 py-2 text-[14px] text-ink focus:border-accent focus:outline-none"
              >
                {gaps.map((g) => (
                  <option key={g.skill_id} value={g.skill_id}>
                    {g.name} ({g.must ? 'must' : 'nice'})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="res-title" className="block text-[13px] font-medium text-ink-muted">
                Title (optional)
              </label>
              <input
                id="res-title"
                type="text"
                value={resTitle}
                onChange={(e) => setResTitle(e.target.value)}
                placeholder="Course, handbook, or tutorial title"
                className="mt-1 w-full rounded-[var(--radius-md)] border border-border-strong bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label htmlFor="res-url" className="block text-[13px] font-medium text-ink-muted">
              URL (optional)
            </label>
            <input
              id="res-url"
              type="url"
              value={resUrl}
              onChange={(e) => setResUrl(e.target.value)}
              placeholder="https://..."
              className="mt-1 w-full rounded-[var(--radius-md)] border border-border-strong bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="res-text" className="block text-[13px] font-medium text-ink-muted">
              Or paste syllabus / notes
            </label>
            <textarea
              id="res-text"
              rows={4}
              value={resText}
              onChange={(e) => setResText(e.target.value)}
              placeholder="Paste table of contents, syllabus, or study notes."
              className="mt-1 w-full rounded-[var(--radius-md)] border border-border-strong bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setShowAddResourceModal(false)}
              className="btn-secondary"
            >
              Cancel
            </button>
            <button type="submit" disabled={addingRes} className="btn-primary">
              {addingRes ? 'Saving...' : 'Save resource'}
            </button>
          </div>
        </form>
      </Modal>
    </section>
  );
}
