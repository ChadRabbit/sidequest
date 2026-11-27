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
  LEVEL_LABELS,
  type Block,
  type Module,
  type PlanAdjustRequest,
  type PlanResponse,
} from '../api/types';
import { Banner } from '../components/Banner';
import { JobProgress } from '../components/JobProgress';
import { Modal } from '../components/Modal';
import { Tag } from '../components/Tag';
import {
  blockStatusTone,
  moduleStatusTone,
} from '../components/tagTones';
import { TestoutPanel } from '../components/TestoutPanel';
import { formatDay } from '../lib/labels';
import { navigate } from '../lib/router';
import { formatHours, safeExternalUrl } from '../utils/url';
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
      <div className="rounded-lg border border-line bg-surface p-6 text-sm text-ink-muted">
        Loading your plan...
      </div>
    );
  }

  if (!data?.plan) {
    return (
      <section className="rounded-lg border border-line bg-surface p-6">
        <h1 className="font-serif text-2xl font-medium text-ink">Plan</h1>
        <p className="mt-2 text-sm text-ink-muted">
          You haven&apos;t built a plan yet. Complete onboarding to generate your sprints and modules.
        </p>
        <button
          type="button"
          onClick={() => navigate('start')}
          className="mt-4 rounded-md border border-ink bg-ink px-4 py-2 text-sm font-medium text-canvas hover:opacity-90"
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
  const thisWeekSprints = plan.sprints.filter((s) => s.index === thisWeekIndex);
  const comingUpSprints = plan.sprints.filter((s) => s.index > thisWeekIndex);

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

  const renderModuleRow = (mod: Module) => {
    const resource = resourceById.get(mod.resource_id);
    const safeUrl = safeExternalUrl(resource?.url);
    const modBlocks = blocksByModuleId.get(mod.id) ?? [];
    const allPassed =
      modBlocks.length > 0 && modBlocks.every((b) => b.status === 'passed');

    return (
      <li
        key={mod.id}
        id={`module-${mod.id}`}
        className="space-y-2 rounded-md border border-line bg-canvas/70 p-3"
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-sm font-medium text-ink">{mod.title}</span>
              <Tag tone={mod.must ? 'stone' : 'amber'}>
                {mod.must ? 'Must-have' : 'Nice-to-have'}
              </Tag>
              <Tag tone={moduleStatusTone(mod.status)}>{mod.status}</Tag>
              {allPassed && <Tag tone="sage">Passed</Tag>}
              {(mod.category === 'certification' || mod.category === 'license') && (
                <Tag tone="stone">Exam prep · you sit it outside Sidequest</Tag>
              )}
            </div>

            {resource && (
              <p className="text-xs text-ink-muted">
                {safeUrl ? (
                  <a
                    href={safeUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="underline decoration-line-strong underline-offset-2 hover:text-ink"
                  >
                    Open {resource.title || 'resource'} ↗
                  </a>
                ) : (
                  <span>{resource.title}</span>
                )}
                {resource.publisher ? ` · ${resource.publisher}` : ''}
                {!resource.readable ? ' · Self-check (source unreadable)' : ''}
              </p>
            )}
          </div>

          <div className="flex flex-col items-end gap-1.5">
            <div className="text-right">
              <span
                className="text-sm font-medium tabular-nums text-ink"
                title={
                  mod.hours_measured ? 'Measured from resource length' : 'Estimated duration'
                }
              >
                {formatHours(mod.hours, mod.hours_measured)}
              </span>
              <p className="text-[11px] text-ink-faint">
                whole module · to {LEVEL_LABELS[mod.reaches]}
              </p>
            </div>

            {!allPassed && (
              <button
                type="button"
                onClick={() => openModuleTestout(mod)}
                className="rounded-md border border-line-strong bg-surface px-2.5 py-1 text-xs font-medium text-ink hover:bg-subtle"
              >
                Test out
              </button>
            )}
          </div>
        </div>

        {/* Guided module error note & add-resource CTA */}
        {mod.error && (
          <div className="space-y-2 rounded-md border border-[#f0dfb8] bg-[#fbf3e1] p-3 text-xs text-[#7a5410]">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium">No good free resource found. Add your own</span>
              <button
                type="button"
                onClick={() => {
                  setResSkillId(mod.skills[0] || gaps[0]?.skill_id || '');
                  setShowAddResourceModal(true);
                }}
                className="rounded border border-[#7a5410] bg-surface px-2.5 py-1 text-xs font-medium text-[#7a5410] hover:bg-canvas"
              >
                + Add resource
              </button>
            </div>
            <p className="text-[11px] text-[#854d0e]">{mod.error}</p>
          </div>
        )}

        {/* Block list with status */}
        {modBlocks.length > 0 && (
          <div className="flex flex-wrap gap-1.5 border-t border-line pt-2">
            {modBlocks.map((b) => (
              <Tag key={b.id} tone={blockStatusTone(b.status)}>
                {b.seq}. {b.title} ({b.status.replace('_', ' ')})
              </Tag>
            ))}
          </div>
        )}
      </li>
    );
  };

  return (
    <section aria-labelledby="plan-heading" className="space-y-6 text-ink">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 id="plan-heading" className="font-serif text-2xl font-medium text-ink">
            Plan
          </h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            Version {plan.version} · Created {formatDay(plan.created_at)}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {hasEarlierUnfinishedBlocks && (
            <button
              type="button"
              onClick={() => void handleRebalance()}
              disabled={rebalancing || Boolean(adjustJobId)}
              className="rounded-md border border-line-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-subtle disabled:opacity-45"
            >
              {rebalancing ? 'Moving blocks...' : 'Move unfinished blocks forward'}
            </button>
          )}

          <button
            type="button"
            onClick={() => void handleStartStandingCheck()}
            disabled={startingStanding || Boolean(adjustJobId)}
            className="rounded-md border border-ink bg-ink px-3 py-1.5 text-xs font-medium text-canvas hover:opacity-90 disabled:opacity-45"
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
              className="rounded-md border border-[#991b1b] bg-surface px-3 py-1 text-xs font-medium text-[#991b1b] hover:bg-canvas"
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
        className={`rounded-lg border p-4 text-sm ${
          showAsFits
            ? 'border-line bg-surface'
            : 'border-[#f2dca8] bg-[#fdf3df]'
        }`}
      >
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <p
            className={`font-medium ${
              showAsFits ? 'text-ink' : 'text-[#854d0e]'
            }`}
          >
            {feasibilitySummary}
          </p>
          <span className="text-xs text-ink-faint">~ marks estimated hours</span>
        </div>
        {provisional && (
          <p className="mt-2 text-xs text-ink-muted">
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
                className="rounded-md border border-[#854d0e] bg-surface px-3 py-1.5 text-xs font-medium text-[#854d0e] hover:bg-canvas disabled:opacity-45"
              >
                {act.label}
              </button>
            ))}
          </div>
        )}
      </div>

      {(data.covered?.length ?? 0) > 0 && (
        <details className="rounded-lg border border-line bg-surface px-4 py-3 text-sm">
          <summary className="cursor-pointer font-medium text-ink">
            Already covered ({data.covered?.length}): skipped in your plan
          </summary>
          <p className="mt-2 text-xs text-ink-muted">
            Your target jobs ask for these and your background already meets the bar, so they are not in the schedule.
            Use Test out if you want to prove any of them.
          </p>
          <ul className="mt-2 flex flex-wrap gap-1.5">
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

      {/* Schedule Sprints: This week / Coming up (collapsed) / Earlier (collapsed) */}
      <section aria-labelledby="schedule-heading" className="space-y-4">
        <h2 id="schedule-heading" className="font-serif text-xl font-medium text-ink">
          Schedule
        </h2>

        {/* Earlier sprints (collapsed) */}
        {earlierSprints.length > 0 && (
          <details className="rounded-lg border border-line bg-surface p-4">
            <summary className="cursor-pointer font-medium text-ink-muted hover:text-ink">
              Earlier ({earlierSprints.length}{' '}
              {earlierSprints.length === 1 ? 'week' : 'weeks'})
            </summary>
            <div className="mt-4 space-y-4">
              {earlierSprints.map((sprint) => {
                const sprintModules = sprint.module_ids
                  .map((id) => moduleById.get(id))
                  .filter((m): m is Module => Boolean(m));

                return (
                  <article
                    key={sprint.index}
                    className="space-y-3 rounded-lg border border-line bg-canvas p-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2">
                      <span className="font-medium text-ink">Week {sprint.index}</span>
                      <span className="text-xs text-ink-muted">
                        {formatDay(sprint.start)} – {formatDay(sprint.end)}
                      </span>
                    </div>

                    {sprintModules.length === 0 ? (
                      <p className="text-xs text-ink-faint">No modules scheduled.</p>
                    ) : (
                      <ul className="space-y-2.5">
                        {sprintModules.map((mod) => renderModuleRow(mod))}
                      </ul>
                    )}
                  </article>
                );
              })}
            </div>
          </details>
        )}

        {/* This week (prominent, tagged 'Fixed this week') */}
        {thisWeekSprints.map((sprint) => {
          const sprintModules = sprint.module_ids
            .map((id) => moduleById.get(id))
            .filter((m): m is Module => Boolean(m));

          return (
            <article
              key={sprint.index}
              className="space-y-4 rounded-lg border border-line-strong bg-surface p-4 shadow-sm"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="font-serif text-lg font-medium text-ink">
                    This week · Week {sprint.index}
                  </h3>
                  <Tag tone="stone">Fixed this week</Tag>
                </div>
                <span className="text-xs text-ink-muted">
                  {formatDay(sprint.start)} – {formatDay(sprint.end)}
                </span>
              </div>

              {sprintModules.length === 0 ? (
                <p className="text-sm text-ink-faint">No modules scheduled this week.</p>
              ) : (
                <ul className="space-y-3">
                  {sprintModules.map((mod) => renderModuleRow(mod))}
                </ul>
              )}
            </article>
          );
        })}

        {/* Coming up sprints (collapsed) */}
        {comingUpSprints.length > 0 && (
          <details className="rounded-lg border border-line bg-surface p-4">
            <summary className="cursor-pointer font-medium text-ink-muted hover:text-ink">
              Coming up ({comingUpSprints.length}{' '}
              {comingUpSprints.length === 1 ? 'week' : 'weeks'})
            </summary>
            <div className="mt-4 space-y-4">
              {comingUpSprints.map((sprint) => {
                const sprintModules = sprint.module_ids
                  .map((id) => moduleById.get(id))
                  .filter((m): m is Module => Boolean(m));

                return (
                  <article
                    key={sprint.index}
                    className="space-y-3 rounded-lg border border-line bg-canvas p-3"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2">
                      <span className="font-medium text-ink">Week {sprint.index}</span>
                      <span className="text-xs text-ink-muted">
                        {formatDay(sprint.start)} – {formatDay(sprint.end)}
                      </span>
                    </div>

                    {sprintModules.length === 0 ? (
                      <p className="text-xs text-ink-faint">No modules scheduled.</p>
                    ) : (
                      <ul className="space-y-2.5">
                        {sprintModules.map((mod) => renderModuleRow(mod))}
                      </ul>
                    )}
                  </article>
                );
              })}
            </div>
          </details>
        )}
      </section>

      {/* Skills section rendered below the schedule via SkillsPanel */}
      <section aria-labelledby="skills-section-heading" className="border-t border-line pt-8">
        <h2 id="skills-section-heading" className="mb-4 font-serif text-2xl font-medium text-ink">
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
          <p className="text-xs text-ink-muted">
            Attach a custom course, book, or outline to close a skill gap in your plan.
          </p>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="res-skill" className="block text-xs font-medium text-ink-muted">
                Skill gap
              </label>
              <select
                id="res-skill"
                value={resSkillId}
                onChange={(e) => setResSkillId(e.target.value)}
                className="mt-1 w-full rounded-md border border-line-strong bg-canvas px-2.5 py-1.5 text-sm text-ink"
              >
                {gaps.map((g) => (
                  <option key={g.skill_id} value={g.skill_id}>
                    {g.name} ({g.must ? 'must' : 'nice'})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="res-title" className="block text-xs font-medium text-ink-muted">
                Title (optional)
              </label>
              <input
                id="res-title"
                type="text"
                value={resTitle}
                onChange={(e) => setResTitle(e.target.value)}
                placeholder="Course, handbook, or tutorial title"
                className="mt-1 w-full rounded-md border border-line-strong bg-canvas px-2.5 py-1.5 text-sm text-ink"
              />
            </div>
          </div>

          <div>
            <label htmlFor="res-url" className="block text-xs font-medium text-ink-muted">
              URL (optional)
            </label>
            <input
              id="res-url"
              type="url"
              value={resUrl}
              onChange={(e) => setResUrl(e.target.value)}
              placeholder="https://..."
              className="mt-1 w-full rounded-md border border-line-strong bg-canvas px-2.5 py-1.5 text-sm text-ink"
            />
          </div>

          <div>
            <label htmlFor="res-text" className="block text-xs font-medium text-ink-muted">
              Or paste syllabus / notes
            </label>
            <textarea
              id="res-text"
              rows={4}
              value={resText}
              onChange={(e) => setResText(e.target.value)}
              placeholder="Paste table of contents, syllabus, or study notes."
              className="mt-1 w-full rounded-md border border-line-strong bg-canvas px-2.5 py-1.5 text-sm text-ink"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setShowAddResourceModal(false)}
              className="rounded-md border border-line bg-surface px-3 py-1.5 text-xs font-medium text-ink-muted hover:bg-subtle"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={addingRes}
              className="rounded-md border border-ink bg-ink px-4 py-1.5 text-xs font-medium text-canvas hover:opacity-90 disabled:opacity-45"
            >
              {addingRes ? 'Saving...' : 'Save resource'}
            </button>
          </div>
        </form>
      </Modal>
    </section>
  );
}
