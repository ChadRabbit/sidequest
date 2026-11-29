import { useCallback, useEffect, useState } from 'react';
import {
  addResource,
  adjustPlan,
  getErrorMessage,
  getPlan,
  rebalancePlan,
  startStandingCheck,
} from '../api/client';
import {
  type Block,
  type Module,
  type PlanAdjustRequest,
  type PlanResponse,
} from '../api/types';
import { Banner } from '../components/Banner';
import { JobProgress } from '../components/JobProgress';
import { Modal } from '../components/Modal';
import { JourneyTimeline } from '../components/JourneyTimeline';
import { Tag } from '../components/Tag';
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

export function PlanView({ planVersion, onSwitchProvider }: PlanViewProps) {
  const [data, setData] = useState<PlanResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [adjusting, setAdjusting] = useState(false);
  const [adjustJobId, setAdjustJobId] = useState<string | null>(null);
  const [rebalancing, setRebalancing] = useState(false);

  // Testout Modal state (both standing check and per-module)
  const [testoutModal, setTestoutModal] = useState<TestoutModalState | null>(null);
  const [startingStanding, setStartingStanding] = useState(false);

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
      const response = await getPlan();
      setData(response);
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

  // Standing check testout handler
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
      <div className="rounded-[12px] border border-line bg-surface p-6 text-[14px] text-ink-muted">
        Loading your plan...
      </div>
    );
  }

  if (!data?.plan) {
    return (
      <section className="rounded-[12px] border border-line bg-surface p-6">
        <h1 className="font-serif text-[24px] font-medium text-ink">Plan</h1>
        <p className="mt-2 text-[14px] text-ink-muted">
          You haven&apos;t built a plan yet. Complete onboarding to generate your sprints and modules.
        </p>
        <button
          type="button"
          onClick={() => navigate('start')}
          className="mt-4 rounded-[8px] bg-accent px-4 py-2 text-[14px] font-medium text-on-accent hover:opacity-90 transition-opacity"
        >
          Start onboarding
        </button>
      </section>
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

  const { feasibility } = plan;

  // Determine sprint groupings
  const todayIso = new Date().toISOString().slice(0, 10);
  const thisWeekSprint =
    plan.sprints.find((s) => s.start <= todayIso && todayIso <= s.end) ??
    plan.sprints.find((s) => s.locked) ??
    plan.sprints[0];
  const thisWeekIndex = thisWeekSprint?.index ?? 1;

  const earlierSprints = plan.sprints.filter((s) => s.index < thisWeekIndex);

  // 'Move unfinished blocks forward' only when an earlier sprint has unfinished blocks
  const hasEarlierUnfinishedBlocks = earlierSprints.some((s) =>
    s.block_ids.some((bid) => {
      const b = blocksById.get(bid);
      return b && b.status !== 'passed';
    }),
  );

  // Plain feasibility text
  const neededHours = Math.round(feasibility.needed_hours);
  const availableHours = Math.round(feasibility.available_hours);
  const deadlineStr = data.profile?.deadline ? formatDay(data.profile.deadline) : '';
  const deadlineText = deadlineStr ? ` before ${deadlineStr}` : '';
  const noDeadline = !data.profile?.deadline;
  const hpw = data.profile?.hours_per_week ?? 0;
  const weeksNeeded = hpw > 0 ? Math.max(1, Math.ceil(neededHours / hpw)) : 0;
  const provisional = Boolean(plan.provisional);
  const feasibilitySummary = noDeadline && weeksNeeded > 0
    ? `About ${neededHours} h of must-have work: roughly ${weeksNeeded} ${weeksNeeded === 1 ? 'week' : 'weeks'} at ${hpw} h a week. No deadline, so go at your pace.`
    : `About ${neededHours} h of must-have work; you have ${availableHours} h${deadlineText}. ${
        feasibility.fits ? 'Fits.' : 'Needs adjustment.'
      }`;
  const showAsFits = feasibility.fits || noDeadline;

  return (
    <section aria-labelledby="plan-heading" className="space-y-6 text-ink">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 id="plan-heading" className="font-serif text-[24px] font-medium text-ink">
            Plan
          </h1>
          <p className="mt-0.5 text-[12px] text-ink-muted">
            Version {plan.version} · Created {formatDay(plan.created_at)}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {hasEarlierUnfinishedBlocks && (
            <button
              type="button"
              onClick={() => void handleRebalance()}
              disabled={rebalancing || Boolean(adjustJobId)}
              className="rounded-[8px] border border-line bg-surface px-3.5 py-2 text-[13px] font-medium text-ink hover:bg-raised disabled:opacity-40 transition-colors"
            >
              {rebalancing ? 'Moving blocks...' : 'Move unfinished blocks forward'}
            </button>
          )}

          <button
            type="button"
            onClick={() => void handleStartStandingCheck()}
            disabled={startingStanding || Boolean(adjustJobId)}
            className="rounded-[8px] bg-accent px-4 py-2 text-[13px] font-medium text-on-accent hover:opacity-90 disabled:opacity-40 transition-opacity"
          >
            {startingStanding ? 'Checking...' : 'Already know some of this? Test out'}
          </button>
        </div>
      </header>

      {error && (
        <Banner
          tone="error"
          action={
            <button
              type="button"
              onClick={() => void loadPlan()}
              className="rounded-[8px] border border-danger bg-surface px-3 py-1 text-[12px] font-medium text-danger hover:bg-danger-soft transition-colors"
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
        className={`rounded-[12px] border p-5 text-[14px] ${
          showAsFits
            ? 'border-line bg-surface'
            : 'border-line border-l-2 border-l-warn bg-warn-soft'
        }`}
      >
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <p
            className={`font-medium ${
              showAsFits ? 'text-ink' : 'text-warn'
            }`}
          >
            {feasibilitySummary}
          </p>
          <span className="text-[12px] text-ink-muted">~ marks estimated hours</span>
        </div>
        {provisional && (
          <p className="mt-2 text-[13px] text-ink-muted">
            Your first weeks are ready. Sidequest is still finding resources for the remaining skills, so these
            totals will grow in a few minutes.
          </p>
        )}

        {/* Feasibility buttons only from feasibility.actions */}
        {!showAsFits && feasibility.actions && feasibility.actions.length > 0 && (
          <div className="mt-3 flex flex-wrap gap-2">
            {feasibility.actions.map((act) => (
              <button
                key={act.label}
                type="button"
                disabled={adjusting || Boolean(adjustJobId)}
                onClick={() => void handleAdjust({ choice: act.choice, value: act.value })}
                className="rounded-[8px] border border-warn bg-surface px-3 py-1.5 text-[12px] font-medium text-warn hover:bg-warn-soft disabled:opacity-40 transition-colors"
              >
                {act.label}
              </button>
            ))}
          </div>
        )}
      </div>

      {(data.covered?.length ?? 0) > 0 && (
        <details className="rounded-[12px] border border-line bg-surface px-4 py-3 text-[14px]">
          <summary className="cursor-pointer font-medium text-ink">
            Already covered ({data.covered?.length}): skipped in your plan
          </summary>
          <p className="mt-2 text-[13px] text-ink-muted">
            Your target jobs ask for these and your background already meets the bar, so they are not in the schedule.
            Use Test out if you want to prove any of them.
          </p>
          <ul className="mt-2.5 flex flex-wrap gap-1.5">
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

      {/* Schedule: this week expanded, every other week one quiet line */}
      <section aria-labelledby="schedule-heading" className="space-y-4">
        <h2 id="schedule-heading" className="font-serif text-[20px] font-normal text-ink">
          Your journey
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
              blocksDone: sprint.block_ids.filter((bid) => blocksById.get(bid)?.status === 'passed').length,
              blocksTotal: sprint.block_ids.length,
              modules: sprintModules.map((mod) => {
                const resource = resourceById.get(mod.resource_id);
                const modBlocks = blocksByModuleId.get(mod.id) ?? [];
                return {
                  id: mod.id,
                  title: mod.title,
                  hours: Math.round(mod.hours * 10) / 10,
                  hoursEstimated: !mod.hours_measured,
                  must: mod.must,
                  status: mod.error ? 'error' : mod.status,
                  skills: (mod.skills || []).map((sid) => gaps.find((g) => g.skill_id === sid)?.name ?? sid),
                  url: safeExternalUrl(resource?.url) ?? undefined,
                  host: resource?.url ? hostOf(resource.url) : undefined,
                  passed: modBlocks.length > 0 && modBlocks.every((bk) => bk.status === 'passed'),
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
        />
      </section>

      {/* Skills section rendered below the schedule via SkillsPanel */}
      <section aria-labelledby="skills-section-heading" className="border-t border-line pt-8">
        <h2 id="skills-section-heading" className="mb-4 font-serif text-[24px] font-medium text-ink">
          Skills & Proof
        </h2>
        <SkillsPanel onSwitchProvider={onSwitchProvider} />
      </section>

      {/* Testout Modal (works inside Modal with no page-level positioning assumptions) */}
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
        <form onSubmit={(e) => void handleAddResource(e)} className="space-y-3">
          <p className="text-[13px] text-ink-muted">
            Attach a custom course, book, or outline to close a skill gap in your plan.
          </p>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="res-skill" className="block text-[12px] font-medium text-ink-muted">
                Skill gap
              </label>
              <select
                id="res-skill"
                value={resSkillId}
                onChange={(e) => setResSkillId(e.target.value)}
                className="mt-1 w-full rounded-[8px] border border-line bg-surface px-3 py-2 text-[14px] text-ink focus:border-accent focus:outline-none"
              >
                {gaps.map((g) => (
                  <option key={g.skill_id} value={g.skill_id}>
                    {g.name} ({g.must ? 'must' : 'nice'})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="res-title" className="block text-[12px] font-medium text-ink-muted">
                Title (optional)
              </label>
              <input
                id="res-title"
                type="text"
                value={resTitle}
                onChange={(e) => setResTitle(e.target.value)}
                placeholder="Course, handbook, or tutorial title"
                className="mt-1 w-full rounded-[8px] border border-line bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label htmlFor="res-url" className="block text-[12px] font-medium text-ink-muted">
              URL (optional)
            </label>
            <input
              id="res-url"
              type="url"
              value={resUrl}
              onChange={(e) => setResUrl(e.target.value)}
              placeholder="https://..."
              className="mt-1 w-full rounded-[8px] border border-line bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="res-text" className="block text-[12px] font-medium text-ink-muted">
              Or paste syllabus / notes
            </label>
            <textarea
              id="res-text"
              rows={4}
              value={resText}
              onChange={(e) => setResText(e.target.value)}
              placeholder="Paste table of contents, syllabus, or study notes."
              className="mt-1 w-full rounded-[8px] border border-line bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setShowAddResourceModal(false)}
              className="rounded-[8px] border border-line bg-surface px-3.5 py-1.5 text-[13px] font-medium text-ink hover:bg-raised transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={addingRes}
              className="rounded-[8px] bg-accent px-4 py-1.5 text-[13px] font-medium text-on-accent hover:opacity-90 disabled:opacity-40 transition-opacity"
            >
              {addingRes ? 'Saving...' : 'Save resource'}
            </button>
          </div>
        </form>
      </Modal>
    </section>
  );
}
