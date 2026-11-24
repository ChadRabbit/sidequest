import { useCallback, useEffect, useState } from 'react';
import {
  addResource,
  adjustPlan,
  getErrorMessage,
  getPlan,
  rebalancePlan,
} from '../api/client';
import {
  LEVEL_LABELS,
  type Block,
  type PlanAdjustRequest,
  type PlanResponse,
} from '../api/types';
import { JobProgress } from '../components/JobProgress';
import { Tag } from '../components/Tag';
import { blockStatusTone, moduleStatusTone } from '../components/tagTones';
import { formatHours, formatShortDate, safeExternalUrl } from '../utils/url';

interface PlanViewProps {
  onStartOnboarding: () => void;
  onSwitchProvider: () => void;
}

function parseFeasibilityOption(option: string): PlanAdjustRequest {
  const lower = option.toLowerCase();
  if (lower.includes('extend') || lower.includes('deadline')) {
    const dateMatch = option.match(/\b\d{4}-\d{2}-\d{2}\b/);
    return dateMatch
      ? { choice: 'extend', value: dateMatch[0] }
      : { choice: 'extend', value: option };
  }
  if (lower.includes('hour') || lower.includes('h/week') || lower.includes('add')) {
    const numMatch = option.match(/\b(\d+(?:\.\d+)?)\b/);
    return numMatch
      ? { choice: 'add_hours', value: Number(numMatch[1]) }
      : { choice: 'add_hours' };
  }
  return { choice: 'narrow' };
}

export function PlanView({ onStartOnboarding, onSwitchProvider }: PlanViewProps) {
  const [data, setData] = useState<PlanResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [adjusting, setAdjusting] = useState(false);
  const [adjustJobId, setAdjustJobId] = useState<string | null>(null);
  const [rebalancing, setRebalancing] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  // Add user resource panel
  const [showAddResource, setShowAddResource] = useState(false);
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
  }, [loadPlan]);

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
      setNotice('Unfinished blocks from past sprints were moved forward.');
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setRebalancing(false);
    }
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
      setShowAddResource(false);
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
      <section className="rounded-lg border border-line bg-surface p-6 text-sm text-ink-muted">
        Loading your plan...
      </section>
    );
  }

  if (!data?.plan) {
    return (
      <section className="rounded-lg border border-line bg-surface p-6">
        <h1 className="text-2xl font-medium text-ink">Plan</h1>
        <p className="mt-2 text-sm text-ink-muted">
          You haven&apos;t built a plan yet. Complete onboarding to generate your sprints and
          modules.
        </p>
        <button
          type="button"
          onClick={onStartOnboarding}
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

  return (
    <section aria-labelledby="plan-heading" className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 id="plan-heading" className="text-2xl font-medium text-ink">
            Plan
          </h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            Version {plan.version} · {plan.reason} · Created {formatShortDate(plan.created_at)}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void handleRebalance()}
            disabled={rebalancing || Boolean(adjustJobId)}
            className="rounded-md border border-line-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-subtle disabled:opacity-45"
          >
            {rebalancing ? 'Rebalancing...' : 'Rebalance'}
          </button>
          {gaps.length > 0 && (
            <button
              type="button"
              onClick={() => setShowAddResource((v) => !v)}
              className="rounded-md border border-line bg-canvas px-3 py-1.5 text-xs font-medium text-ink-muted hover:bg-subtle hover:text-ink"
            >
              {showAddResource ? 'Close resource form' : '+ Add resource'}
            </button>
          )}
        </div>
      </header>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-[#f2ccc9] bg-[#fbeae9] p-3.5 text-sm text-[#991b1b]"
        >
          {error}
        </div>
      )}

      {notice && (
        <div
          role="status"
          className="rounded-lg border border-[#cce4d6] bg-[#e7f3ec] p-3 text-xs text-[#1f5e3b]"
        >
          {notice}
        </div>
      )}

      {adjustJobId && (
        <JobProgress
          jobId={adjustJobId}
          title="Adjusting your plan"
          onDone={handleAdjustDone}
          onSwitchProvider={onSwitchProvider}
        />
      )}

      {/* Feasibility banner */}
      {!feasibility.fits ? (
        <div
          role="region"
          aria-label="Schedule feasibility warning"
          className="space-y-3 rounded-lg border border-[#f2dca8] bg-[#fdf3df] p-4"
        >
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <Tag tone="amber">Over schedule</Tag>
              <span className="text-sm font-medium text-[#854d0e]">
                {Math.round(feasibility.needed_hours * 10) / 10}h needed vs{' '}
                {Math.round(feasibility.available_hours * 10) / 10}h available
              </span>
            </div>
            <p className="text-sm text-[#854d0e]">
              Your must-have modules need more hours than your current pace allows before the
              deadline. Pick a trade-off to adjust the plan:
            </p>
          </div>

          <div className="flex flex-wrap gap-2">
            {feasibility.options.length > 0 ? (
              feasibility.options.map((option) => (
                <button
                  key={option}
                  type="button"
                  disabled={adjusting || Boolean(adjustJobId)}
                  onClick={() => void handleAdjust(parseFeasibilityOption(option))}
                  className="rounded-md border border-[#854d0e] bg-surface px-3 py-1.5 text-xs font-medium text-[#854d0e] hover:bg-canvas disabled:opacity-45"
                >
                  {option}
                </button>
              ))
            ) : (
              <>
                <button
                  type="button"
                  disabled={adjusting || Boolean(adjustJobId)}
                  onClick={() => void handleAdjust({ choice: 'extend' })}
                  className="rounded-md border border-[#854d0e] bg-surface px-3 py-1.5 text-xs font-medium text-[#854d0e] hover:bg-canvas disabled:opacity-45"
                >
                  Extend deadline
                </button>
                <button
                  type="button"
                  disabled={adjusting || Boolean(adjustJobId)}
                  onClick={() => void handleAdjust({ choice: 'add_hours' })}
                  className="rounded-md border border-[#854d0e] bg-surface px-3 py-1.5 text-xs font-medium text-[#854d0e] hover:bg-canvas disabled:opacity-45"
                >
                  Add hours per week
                </button>
                <button
                  type="button"
                  disabled={adjusting || Boolean(adjustJobId)}
                  onClick={() => void handleAdjust({ choice: 'narrow' })}
                  className="rounded-md border border-[#854d0e] bg-surface px-3 py-1.5 text-xs font-medium text-[#854d0e] hover:bg-canvas disabled:opacity-45"
                >
                  Narrow target
                </button>
              </>
            )}
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line bg-surface px-4 py-3 text-sm">
          <div className="flex items-center gap-2">
            <Tag tone="sage">Fits your schedule</Tag>
            <span className="text-ink-muted">
              {Math.round(feasibility.needed_hours * 10) / 10}h must-have work of{' '}
              {Math.round(feasibility.available_hours * 10) / 10}h available
            </span>
          </div>
          <span className="text-xs text-ink-faint">~ marks estimated hours</span>
        </div>
      )}

      {/* Optional Add Resource Form */}
      {showAddResource && gaps.length > 0 && (
        <form
          onSubmit={(e) => void handleAddResource(e)}
          className="space-y-3 rounded-lg border border-line bg-surface p-4"
        >
          <h2 className="text-base font-medium text-ink">Add your own resource for a gap</h2>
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
                placeholder="Course, book, or handbook title"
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
              rows={3}
              value={resText}
              onChange={(e) => setResText(e.target.value)}
              placeholder="Paste a table of contents, chapter outline, or notes."
              className="mt-1 w-full rounded-md border border-line-strong bg-canvas px-2.5 py-1.5 text-sm text-ink"
            />
          </div>
          <div className="flex justify-end">
            <button
              type="submit"
              disabled={addingRes}
              className="rounded-md border border-ink bg-ink px-3.5 py-1.5 text-xs font-medium text-canvas hover:opacity-90 disabled:opacity-45"
            >
              {addingRes ? 'Saving...' : 'Save resource'}
            </button>
          </div>
        </form>
      )}

      {/* Sprints list */}
      <div className="space-y-4">
        {plan.sprints.map((sprint) => {
          const sprintModules = sprint.module_ids
            .map((id) => moduleById.get(id))
            .filter((m): m is NonNullable<typeof m> => Boolean(m));
          const sprintBlocks = sprint.block_ids
            .map((id) => blocksById.get(id))
            .filter((b): b is Block => Boolean(b));

          return (
            <article
              key={sprint.index}
              className="space-y-3 rounded-lg border border-line bg-surface p-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-lg font-medium text-ink">Sprint {sprint.index}</h2>
                  {sprint.locked && <Tag tone="sky">Locked</Tag>}
                </div>
                <span className="text-xs text-ink-muted">
                  {formatShortDate(sprint.start)} – {formatShortDate(sprint.end)}
                </span>
              </div>

              {sprintModules.length === 0 ? (
                <p className="text-sm text-ink-faint">No modules scheduled in this sprint.</p>
              ) : (
                <ul className="space-y-3">
                  {sprintModules.map((mod) => {
                    const resource = resourceById.get(mod.resource_id);
                    const safeUrl = safeExternalUrl(resource?.url);
                    const modBlocks = blocksByModuleId.get(mod.id) ?? [];

                    return (
                      <li
                        key={mod.id}
                        className="space-y-2 rounded-md border border-line bg-canvas/70 p-3"
                      >
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div className="space-y-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="text-sm font-medium text-ink">{mod.title}</span>
                              <Tag tone={mod.must ? 'stone' : 'amber'}>
                                {mod.must ? 'Must-have' : 'Nice-to-have'}
                              </Tag>
                              <Tag tone={moduleStatusTone(mod.status)}>{mod.status}</Tag>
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
                                    {resource.title} ↗
                                  </a>
                                ) : (
                                  resource.title
                                )}
                                {resource.publisher ? ` · ${resource.publisher}` : ''}
                                {!resource.readable ? ' · Self-check (source unreadable)' : ''}
                              </p>
                            )}
                          </div>

                          <div className="text-right">
                            <span
                              className="text-sm font-medium tabular-nums text-ink"
                              title={
                                mod.hours_measured
                                  ? 'Measured from resource length'
                                  : 'Estimated duration'
                              }
                            >
                              {formatHours(mod.hours, mod.hours_measured)}
                            </span>
                            <p className="text-[11px] text-ink-faint">
                              {mod.hours_measured ? 'measured' : 'estimate'} · to{' '}
                              {LEVEL_LABELS[mod.reaches]}
                            </p>
                          </div>
                        </div>

                        {mod.error && (
                          <p className="text-xs text-[#991b1b]">{mod.error}</p>
                        )}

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
                  })}
                </ul>
              )}

              {sprintBlocks.length === 0 && sprint.block_ids.length > 0 && (
                <p className="text-xs text-ink-faint">
                  {sprint.block_ids.length}{' '}
                  {sprint.block_ids.length === 1 ? 'block' : 'blocks'} scheduled in this sprint
                </p>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
}
