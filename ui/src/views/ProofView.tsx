import { useCallback, useEffect, useState } from 'react';
import {
  getDecodedPostings,
  getErrorMessage,
  getPlan,
  getProgress,
  getProof,
  startStandingCheck,
} from '../api/client';
import {
  LEVEL_LABELS,
  PROOF_STATUS_LABELS,
  type DecodedPosting,
  type Module,
  type ProgressPoint,
  type ProofResponse,
  type ProofStatus,
} from '../api/types';
import { Tag } from '../components/Tag';
import { levelTone, proofStatusTone } from '../components/tagTones';
import { TestoutPanel } from '../components/TestoutPanel';
import { formatShortDate } from '../utils/url';

interface ProofViewProps {
  onSwitchProvider: () => void;
}

const PROOF_TIERS: { key: ProofStatus; label: string; barClass: string }[] = [
  { key: 'artifact_backed', label: 'Artifact-backed', barClass: 'bg-[#2b4c6f]' },
  { key: 'defended', label: 'Defended', barClass: 'bg-[#1f5e3b]' },
  { key: 'self_check', label: 'Self-check', barClass: 'bg-[#b45309]' },
  { key: 'self_assessed', label: 'Self-assessed', barClass: 'bg-[#cfc8bd]' },
];

export function ProofView({ onSwitchProvider }: ProofViewProps) {
  const [data, setData] = useState<ProofResponse | null>(null);
  const [progressPoints, setProgressPoints] = useState<ProgressPoint[]>([]);
  const [decodedPostings, setDecodedPostings] = useState<DecodedPosting[]>([]);
  const [modulesById, setModulesById] = useState<Map<string, Module>>(new Map());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // "Where do I stand?" sequential test-out session
  const [startingStanding, setStartingStanding] = useState(false);
  const [standingQueue, setStandingQueue] = useState<string[]>([]);
  const [standingIndex, setStandingIndex] = useState(0);
  const [standingResults, setStandingResults] = useState<Record<string, boolean>>({});
  const [standingSummary, setStandingSummary] = useState<string | null>(null);

  const loadProof = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [proofRes, progressRes, decodedRes, planRes] = await Promise.all([
        getProof(),
        getProgress().catch(() => [] as ProgressPoint[]),
        getDecodedPostings().catch(() => [] as DecodedPosting[]),
        getPlan().catch(() => null),
      ]);
      setData(proofRes);
      setProgressPoints(progressRes);
      setDecodedPostings(decodedRes);
      if (planRes?.modules) {
        setModulesById(new Map(planRes.modules.map((m) => [m.id, m])));
      }
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadProof();
  }, [loadProof]);

  const handleStartStanding = async () => {
    setError(null);
    setStandingSummary(null);
    setStartingStanding(true);
    try {
      const res = await startStandingCheck();
      if (!res.module_ids || res.module_ids.length === 0) {
        setStandingSummary(
          'No eligible must-have modules to test out of right now. Complete onboarding or check your plan.',
        );
        return;
      }
      setStandingQueue(res.module_ids);
      setStandingIndex(0);
      setStandingResults({});
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setStartingStanding(false);
    }
  };

  const handleStandingStepDone = (moduleId: string, passed: boolean) => {
    setStandingResults((prev) => ({ ...prev, [moduleId]: passed }));
    void loadProof();
  };

  const handleAdvanceStanding = () => {
    if (standingIndex + 1 < standingQueue.length) {
      setStandingIndex((i) => i + 1);
    } else {
      const passedCount = Object.values(standingResults).filter(Boolean).length;
      setStandingSummary(
        `Standing check finished: passed ${passedCount} of ${standingQueue.length} ${
          standingQueue.length === 1 ? 'module' : 'modules'
        }.`,
      );
      setStandingQueue([]);
      setStandingIndex(0);
      void loadProof();
    }
  };

  if (loading && !data) {
    return (
      <section className="rounded-lg border border-line bg-surface p-6 text-sm text-ink-muted">
        Loading your proof record...
      </section>
    );
  }

  const skills = data?.skills ?? [];
  const openWeaknesses = (data?.weaknesses ?? []).filter((w) => w.open);
  const closedWeaknessCount = (data?.weaknesses ?? []).length - openWeaknesses.length;
  const recentAttempts = [...(data?.attempts ?? [])].sort((a, b) =>
    b.created_at.localeCompare(a.created_at),
  );

  const defendedCount = skills.filter(
    (s) => s.status === 'defended' || s.status === 'artifact_backed',
  ).length;
  const passedAttempts = recentAttempts.filter((a) => a.passed).length;

  const activeStandingModuleId = standingQueue[standingIndex] ?? null;
  const activeStandingModule = activeStandingModuleId
    ? modulesById.get(activeStandingModuleId)
    : undefined;

  const maxWeekHours = Math.max(
    1,
    ...progressPoints.map((pt) => pt.hours),
  );
  const maxWeekBlocks = Math.max(
    1,
    ...progressPoints.map((pt) => pt.blocks_passed),
  );

  const postingLookup = new Map(decodedPostings.map((p) => [p.posting_id, p]));
  const trackedPostingIds = Array.from(
    new Set(progressPoints.flatMap((pt) => Object.keys(pt.posting_fit ?? {}))),
  );

  return (
    <section aria-labelledby="proof-heading" className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h1 id="proof-heading" className="text-2xl font-medium text-ink">
            Proof
          </h1>
          <p className="text-sm text-ink-muted">
            Honest labels for every skill: Self-assessed, Self-check, Defended, or Artifact-backed.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void handleStartStanding()}
          disabled={startingStanding || standingQueue.length > 0}
          className="rounded-md border border-ink bg-ink px-3.5 py-1.5 text-xs font-medium text-canvas hover:opacity-90 disabled:opacity-45"
        >
          {startingStanding ? 'Checking...' : 'Where do I stand?'}
        </button>
      </header>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-[#f2ccc9] bg-[#fbeae9] p-3.5 text-sm text-[#991b1b]"
        >
          {error}
        </div>
      )}

      {standingSummary && (
        <div
          role="status"
          className="rounded-lg border border-[#cce4d6] bg-[#e7f3ec] p-3 text-xs text-[#1f5e3b]"
        >
          {standingSummary}
        </div>
      )}

      {/* Sequential "Where do I stand?" test-out flow */}
      {activeStandingModuleId && (
        <TestoutPanel
          key={activeStandingModuleId}
          moduleId={activeStandingModuleId}
          moduleTitle={activeStandingModule?.title ?? activeStandingModuleId}
          headerLabel={`Where do I stand? · ${standingIndex + 1} of ${standingQueue.length}`}
          onClose={() => {
            setStandingQueue([]);
            setStandingIndex(0);
          }}
          onCompleted={({ passed }) =>
            handleStandingStepDone(activeStandingModuleId, passed)
          }
          nextLabel={
            standingIndex + 1 < standingQueue.length ? 'Next module →' : 'Finish check'
          }
          onNext={handleAdvanceStanding}
          onSwitchProvider={onSwitchProvider}
        />
      )}

      {/* Raw counts summary */}
      <div className="grid grid-cols-3 gap-2.5">
        <div className="rounded-lg border border-line bg-surface p-3">
          <p className="text-xs text-ink-faint">Defended skills</p>
          <p className="mt-1 text-lg font-medium tabular-nums text-ink">
            {defendedCount} / {skills.length}
          </p>
        </div>
        <div className="rounded-lg border border-line bg-surface p-3">
          <p className="text-xs text-ink-faint">Open weaknesses</p>
          <p className="mt-1 text-lg font-medium tabular-nums text-ink">{openWeaknesses.length}</p>
        </div>
        <div className="rounded-lg border border-line bg-surface p-3">
          <p className="text-xs text-ink-faint">Passed checks</p>
          <p className="mt-1 text-lg font-medium tabular-nums text-ink">
            {passedAttempts} / {recentAttempts.length}
          </p>
        </div>
      </div>

      {/* Progress over time (simple bars & tables, no chart library) */}
      <section
        aria-labelledby="progress-heading"
        className="space-y-4 rounded-lg border border-line bg-surface p-4"
      >
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="progress-heading" className="text-base font-medium text-ink">
            Progress
          </h2>
          <span className="text-xs text-ink-faint">Weekly blocks, hours, proof tiers, and fit</span>
        </div>

        {progressPoints.length === 0 ? (
          <p className="text-sm text-ink-muted">
            Weekly progress appears here once you start passing blocks.
          </p>
        ) : (
          <div className="space-y-5">
            {/* Blocks passed & hours per week */}
            <div className="space-y-2">
              <p className="text-xs font-medium uppercase tracking-wide text-ink-faint">
                Blocks passed &amp; hours by week
              </p>
              <div className="space-y-2">
                {progressPoints.map((pt) => {
                  const hoursPct = Math.round((pt.hours / maxWeekHours) * 100);
                  const blocksPct = Math.round((pt.blocks_passed / maxWeekBlocks) * 100);
                  const barPct = pt.hours > 0 ? Math.max(4, hoursPct) : pt.blocks_passed > 0 ? Math.max(4, blocksPct) : 0;

                  return (
                    <div
                      key={pt.week_start}
                      className="grid grid-cols-[5.5rem_1fr_auto] items-center gap-2.5 text-xs"
                    >
                      <span className="tabular-nums text-ink-muted">
                        {formatShortDate(pt.week_start).replace(/,\s*\d{4}$/, '')}
                      </span>
                      <div className="h-2.5 w-full overflow-hidden rounded-full bg-subtle">
                        <div
                          className="h-full rounded-full bg-ink transition-all"
                          style={{ width: `${barPct}%` }}
                        />
                      </div>
                      <span className="whitespace-nowrap tabular-nums text-ink">
                        {pt.blocks_passed} {pt.blocks_passed === 1 ? 'block' : 'blocks'} ·{' '}
                        {Math.round(pt.hours * 10) / 10}h
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Skills by proof tier */}
            <div className="space-y-2 border-t border-line pt-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-medium uppercase tracking-wide text-ink-faint">
                  Skills by proof tier
                </p>
                <div className="flex flex-wrap gap-2 text-[11px] text-ink-muted">
                  {PROOF_TIERS.map((tier) => (
                    <span key={tier.key} className="inline-flex items-center gap-1">
                      <span className={`inline-block h-2 w-2 rounded-full ${tier.barClass}`} />
                      {tier.label}
                    </span>
                  ))}
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-line text-ink-faint">
                      <th scope="col" className="py-1.5 pr-3 font-medium">
                        Week
                      </th>
                      <th scope="col" className="w-full py-1.5 pr-3 font-medium">
                        Distribution
                      </th>
                      <th scope="col" className="whitespace-nowrap py-1.5 text-right font-medium">
                        Defended
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {progressPoints.map((pt) => {
                      const counts = pt.skills_by_proof ?? {};
                      const total = PROOF_TIERS.reduce(
                        (sum, tier) => sum + (counts[tier.key] ?? 0),
                        0,
                      );
                      const defended =
                        (counts.defended ?? 0) + (counts.artifact_backed ?? 0);

                      return (
                        <tr key={`tiers-${pt.week_start}`}>
                          <td className="whitespace-nowrap py-2 pr-3 tabular-nums text-ink-muted">
                            {formatShortDate(pt.week_start).replace(/,\s*\d{4}$/, '')}
                          </td>
                          <td className="py-2 pr-3">
                            <div
                              className="flex h-2.5 w-full overflow-hidden rounded-full bg-subtle"
                              title={PROOF_TIERS.map(
                                (t) => `${t.label}: ${counts[t.key] ?? 0}`,
                              ).join(' · ')}
                            >
                              {total > 0 &&
                                PROOF_TIERS.map((tier) => {
                                  const n = counts[tier.key] ?? 0;
                                  if (n <= 0) return null;
                                  return (
                                    <div
                                      key={tier.key}
                                      className={tier.barClass}
                                      style={{ width: `${(n / total) * 100}%` }}
                                    />
                                  );
                                })}
                            </div>
                          </td>
                          <td className="whitespace-nowrap py-2 text-right tabular-nums text-ink">
                            {defended}/{total}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Posting fit over time */}
            {trackedPostingIds.length > 0 && (
              <div className="space-y-2 border-t border-line pt-4">
                <p className="text-xs font-medium uppercase tracking-wide text-ink-faint">
                  Target posting fit (must-haves defended)
                </p>
                <div className="space-y-2.5">
                  {trackedPostingIds.map((pid) => {
                    const posting = postingLookup.get(pid);
                    const firstVal = progressPoints[0]?.posting_fit?.[pid] ?? 0;
                    const latestVal =
                      progressPoints[progressPoints.length - 1]?.posting_fit?.[pid] ?? 0;
                    const total = posting?.must_total ?? Math.max(latestVal, 1);
                    const pct = total > 0 ? Math.min(100, Math.round((latestVal / total) * 100)) : 0;

                    return (
                      <div key={pid} className="space-y-1 text-xs">
                        <div className="flex flex-wrap items-baseline justify-between gap-2">
                          <span className="font-medium text-ink">
                            {posting?.title || pid}
                            {posting?.company ? ` · ${posting.company}` : ''}
                          </span>
                          <span className="tabular-nums text-ink-muted">
                            {progressPoints.length > 1
                              ? `${firstVal}/${total} → ${latestVal}/${total} defended`
                              : `${latestVal}/${total} defended`}
                          </span>
                        </div>
                        <div className="h-2 w-full overflow-hidden rounded-full bg-subtle">
                          <div
                            className="h-full rounded-full bg-[#1f5e3b]"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      {/* Skills table */}
      <div className="rounded-lg border border-line bg-surface">
        <div className="border-b border-line px-4 py-3">
          <h2 className="text-base font-medium text-ink">Skills ({skills.length})</h2>
        </div>

        {skills.length === 0 ? (
          <p className="p-4 text-sm text-ink-muted">
            No skills recorded yet. Finish onboarding to populate your skill profile.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-line bg-canvas/60 text-xs text-ink-faint">
                  <th scope="col" className="px-4 py-2.5 font-medium">
                    Skill
                  </th>
                  <th scope="col" className="px-3 py-2.5 font-medium">
                    Level
                  </th>
                  <th scope="col" className="px-3 py-2.5 font-medium">
                    Proof status
                  </th>
                  <th scope="col" className="px-4 py-2.5 font-medium">
                    Evidence
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {skills.map((skill) => (
                  <tr key={skill.skill_id} className="align-top">
                    <td className="px-4 py-3 font-medium text-ink">{skill.name}</td>
                    <td className="whitespace-nowrap px-3 py-3">
                      <Tag tone={levelTone(skill.level)}>{LEVEL_LABELS[skill.level]}</Tag>
                    </td>
                    <td className="whitespace-nowrap px-3 py-3">
                      <Tag tone={proofStatusTone(skill.status)}>
                        {PROOF_STATUS_LABELS[skill.status]}
                      </Tag>
                    </td>
                    <td className="px-4 py-3 text-xs text-ink-muted">
                      {skill.evidence.length > 0 ? skill.evidence.join(' · ') : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Open weaknesses */}
      <div className="rounded-lg border border-line bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-medium text-ink">
            Open weaknesses ({openWeaknesses.length})
          </h2>
          {closedWeaknessCount > 0 && (
            <span className="text-xs text-ink-faint">{closedWeaknessCount} resolved</span>
          )}
        </div>

        {openWeaknesses.length === 0 ? (
          <p className="mt-2 text-sm text-ink-muted">
            No open weaknesses right now. Missed rubric criteria appear here until you pass them.
          </p>
        ) : (
          <ul className="mt-3 space-y-2.5">
            {openWeaknesses.map((w) => (
              <li
                key={w.id}
                className="space-y-1 rounded-md border border-line bg-canvas/70 p-3 text-sm"
              >
                <p className="text-ink">{w.text}</p>
                <div className="flex flex-wrap items-center gap-2 text-xs text-ink-faint">
                  <Tag tone="amber">{w.skill_id}</Tag>
                  <span>Block {w.block_id}</span>
                  <span>·</span>
                  <span>{formatShortDate(w.created_at)}</span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* Recent attempts */}
      <div className="rounded-lg border border-line bg-surface p-4">
        <h2 className="text-base font-medium text-ink">
          Recent attempts ({recentAttempts.length})
        </h2>

        {recentAttempts.length === 0 ? (
          <p className="mt-2 text-sm text-ink-muted">
            No graded checks yet. Submit an answer on a Today block to see rubric results here.
          </p>
        ) : (
          <ul className="mt-3 space-y-3">
            {recentAttempts.map((attempt) => (
              <li
                key={attempt.id}
                className="space-y-2.5 rounded-md border border-line bg-canvas/70 p-3.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <Tag tone={attempt.passed ? 'sage' : 'rose'}>
                      {attempt.passed ? 'Passed' : 'Not met'}
                    </Tag>
                    <span className="text-xs font-medium text-ink">Block {attempt.block_id}</span>
                    {attempt.model && (
                      <span className="text-xs text-ink-faint">{attempt.model}</span>
                    )}
                  </div>
                  <span className="text-xs text-ink-faint">
                    {formatShortDate(attempt.created_at)}
                  </span>
                </div>

                <p className="text-sm leading-relaxed text-ink">{attempt.feedback}</p>

                {attempt.results.length > 0 && (
                  <ul className="space-y-1.5 border-t border-line pt-2 text-xs">
                    {attempt.results.map((r) => (
                      <li key={r.criterion_id} className="flex flex-wrap items-baseline gap-2">
                        <Tag tone={r.met ? 'sage' : 'rose'}>
                          {r.met ? 'Met' : 'Not met'}
                        </Tag>
                        <span className="font-medium text-ink">{r.criterion_id}</span>
                        {r.note && <span className="text-ink-muted">— {r.note}</span>}
                      </li>
                    ))}
                  </ul>
                )}

                {attempt.answer && (
                  <details className="text-xs text-ink-muted">
                    <summary className="cursor-pointer font-medium text-ink-faint hover:text-ink">
                      Your submitted answer
                    </summary>
                    <p className="mt-1.5 whitespace-pre-wrap rounded border border-line bg-surface p-2.5 text-ink">
                      {attempt.answer}
                    </p>
                  </details>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
