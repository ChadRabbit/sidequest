import { useCallback, useEffect, useState } from 'react';
import {
  getDecodedPostings,
  getErrorMessage,
  getProgress,
  getProof,
} from '../api/client';
import {
  LEVEL_LABELS,
  type DecodedPosting,
  type ProgressPoint,
  type ProofResponse,
  type ProofStatus,
} from '../api/types';
import { Banner } from '../components/Banner';
import { Tag } from '../components/Tag';
import { PROOF_LABEL, PROOF_MEANING, formatDay } from '../lib/labels';

const PROOF_TIERS: ProofStatus[] = [
  'artifact_backed',
  'defended',
  'self_check',
  'self_assessed',
];

export interface SkillsPanelProps {
  onSwitchProvider?: () => void;
}

export function SkillsPanel({ onSwitchProvider }: SkillsPanelProps) {
  const [data, setData] = useState<ProofResponse | null>(null);
  const [progressPoints, setProgressPoints] = useState<ProgressPoint[]>([]);
  const [decodedPostings, setDecodedPostings] = useState<DecodedPosting[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [proofRes, progressRes, decodedRes] = await Promise.all([
        getProof(),
        getProgress().catch(() => [] as ProgressPoint[]),
        getDecodedPostings().catch(() => [] as DecodedPosting[]),
      ]);
      setData(proofRes);
      setProgressPoints(progressRes);
      setDecodedPostings(decodedRes);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  if (loading && !data) {
    return (
      <div className="rounded-[12px] border border-line bg-surface p-6 text-[14px] text-ink-muted">
        Loading skills and proof...
      </div>
    );
  }

  const skills = data?.skills ?? [];
  const openWeaknesses = (data?.weaknesses ?? []).filter((w) => w.open);
  const recentAttempts = [...(data?.attempts ?? [])].sort((a, b) =>
    b.created_at.localeCompare(a.created_at),
  );

  const defendedCount = skills.filter(
    (s) => s.status === 'defended' || s.status === 'artifact_backed',
  ).length;

  const maxWeekHours = Math.max(1, ...progressPoints.map((pt) => pt.hours));
  const maxWeekBlocks = Math.max(1, ...progressPoints.map((pt) => pt.blocks_passed));

  // Map posting IDs to human titles
  const postingTitleMap = new Map<string, string>();
  for (const p of decodedPostings) {
    const title = p.title || (p.company ? `${p.company} posting` : 'Target job');
    postingTitleMap.set(p.posting_id, title);
  }

  // Get latest posting fit bars
  const latestPoint = progressPoints[progressPoints.length - 1];
  const postingFitEntries = latestPoint
    ? Object.entries(latestPoint.posting_fit ?? {})
    : [];

  return (
    <div className="space-y-6 text-ink">
      {error && (
        <Banner
          tone="error"
          action={
            <div className="flex gap-2">
              {onSwitchProvider && (
                <button
                  type="button"
                  onClick={onSwitchProvider}
                  className="rounded-[8px] border border-line bg-surface px-2.5 py-1 text-[12px] font-medium text-ink hover:bg-raised transition-colors"
                >
                  Switch provider
                </button>
              )}
              <button
                type="button"
                onClick={() => void loadData()}
                className="rounded-[8px] border border-danger bg-surface px-3 py-1 text-[12px] font-medium text-danger hover:bg-danger-soft transition-colors"
              >
                Retry
              </button>
            </div>
          }
        >
          {error}
        </Banner>
      )}

      {/* Proof legend */}
      <details className="space-y-3 rounded-[12px] border border-line bg-surface p-4">
        <summary className="cursor-pointer text-[14px] font-medium text-ink">What the proof labels mean</summary>
        <div className="grid grid-cols-1 gap-2.5 pt-2 sm:grid-cols-2">
          {PROOF_TIERS.map((tier) => (
            <div
              key={tier}
              className="space-y-1 rounded-[8px] bg-raised p-3"
            >
              <div className="flex items-center gap-2">
                <Tag proofStatus={tier}>{PROOF_LABEL[tier]}</Tag>
              </div>
              <p className="text-[12px] leading-relaxed text-ink-muted">
                {PROOF_MEANING[tier]}
              </p>
            </div>
          ))}
        </div>
      </details>

      {/* Summary stats */}
      <div className="grid grid-cols-3 gap-3">
        <div className="rounded-[12px] border border-line bg-surface p-4">
          <p className="text-[12px] font-medium text-ink-muted">Defended skills</p>
          <p className="mt-1 font-serif text-[28px] font-normal leading-tight tabular text-ink">
            {defendedCount} / {skills.length}
          </p>
        </div>
        <div className="rounded-[12px] border border-line bg-surface p-4">
          <p className="text-[12px] font-medium text-ink-muted">Open weaknesses</p>
          <p className="mt-1 text-[16px] font-semibold leading-tight tabular text-ink">
            {openWeaknesses.length}
          </p>
        </div>
        <div className="rounded-[12px] border border-line bg-surface p-4">
          <p className="text-[12px] font-medium text-ink-muted">Total checks</p>
          <p className="mt-1 text-[16px] font-semibold leading-tight tabular text-ink">
            {recentAttempts.length}
          </p>
        </div>
      </div>

      {/* Skills table */}
      <section aria-labelledby="skills-table-heading" className="space-y-3">
        <div className="flex items-baseline justify-between gap-2">
          <h3 id="skills-table-heading" className="font-serif text-[20px] font-medium text-ink">
            Skills ({skills.length})
          </h3>
          <span className="text-[12px] text-ink-muted">
            Proof builds as you pass grounded practice blocks
          </span>
        </div>

        {skills.length === 0 ? (
          <p className="text-[14px] text-ink-muted">No skills logged in this plan yet.</p>
        ) : (
          <div className="overflow-x-auto rounded-[12px] border border-line bg-surface">
            <table className="w-full min-w-[500px] divide-y divide-line text-left text-[14px]">
              <thead className="bg-raised text-[12px] font-medium text-ink-muted">
                <tr>
                  <th scope="col" className="px-4 py-2.5">
                    Skill
                  </th>
                  <th scope="col" className="px-4 py-2.5">
                    Level
                  </th>
                  <th scope="col" className="px-4 py-2.5">
                    Proof
                  </th>
                  <th scope="col" className="px-4 py-2.5">
                    Evidence
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {skills.map((skill, idx) => (
                  <tr key={idx} className="hover:bg-raised/40 transition-colors">
                    <td className="px-4 py-2.5 font-medium text-ink">{skill.name}</td>
                    <td className="px-4 py-2.5">
                      <Tag tone="stone">{LEVEL_LABELS[skill.level]}</Tag>
                    </td>
                    <td className="px-4 py-2.5">
                      <Tag proofStatus={skill.status}>
                        {PROOF_LABEL[skill.status]}
                      </Tag>
                    </td>
                    <td className="px-4 py-2.5 text-[12px] text-ink-muted">
                      {skill.evidence && skill.evidence.length > 0 ? (
                        <ul className="list-disc space-y-0.5 pl-3">
                          {skill.evidence.map((ev, evIdx) => (
                            <li key={evIdx}>{ev}</li>
                          ))}
                        </ul>
                      ) : (
                        <span className="text-ink-faint">No evidence yet</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Open weaknesses */}
      <section aria-labelledby="weaknesses-heading" className="space-y-3">
        <div className="flex items-baseline justify-between gap-2">
          <h3 id="weaknesses-heading" className="font-serif text-[20px] font-medium text-ink">
            Open weaknesses ({openWeaknesses.length})
          </h3>
          <span className="text-[12px] text-ink-muted">
            Targeted in future practice blocks until passed
          </span>
        </div>

        {openWeaknesses.length === 0 ? (
          <div className="rounded-[12px] border border-line bg-surface p-4 text-[13px] text-ink-muted">
            No open weaknesses. All practice criteria met so far.
          </div>
        ) : (
          <ul className="space-y-2">
            {openWeaknesses.map((w, idx) => (
              <li
                key={idx}
                className="space-y-1 rounded-[8px] border-l-2 border-warn bg-warn-soft p-3.5 text-[13px] text-warn"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 font-medium">
                  <span className="text-ink">
                    {w.skill_name || 'Skill'}{' '}
                    <span className="font-normal text-ink-secondary">
                      · from {w.block_title || 'Practice block'}
                    </span>
                  </span>
                  <span className="text-[11px] text-warn">
                    {formatDay(w.created_at)}
                  </span>
                </div>
                <p className="leading-relaxed text-ink">{w.text}</p>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Recent attempts collapsed with criterion text */}
      {recentAttempts.length > 0 && (
        <details className="rounded-[12px] border border-line bg-surface p-4">
          <summary className="cursor-pointer font-serif text-[18px] font-medium text-ink">
            Recent attempts ({recentAttempts.length})
          </summary>
          <div className="mt-4 space-y-3">
            {recentAttempts.map((att, idx) => (
              <div
                key={idx}
                className="space-y-2 rounded-[8px] bg-raised p-3.5"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Tag tone={att.passed ? 'sage' : 'rose'}>
                      {att.passed ? 'Passed' : 'Not met'}
                    </Tag>
                    <span className="text-[13px] font-medium text-ink">
                      {att.block_title || 'Practice block'}
                    </span>
                  </div>
                  <span className="text-[11px] tabular text-ink-muted">
                    {formatDay(att.created_at)}
                  </span>
                </div>

                {att.feedback && (
                  <p className="text-[13px] leading-relaxed text-ink-secondary">
                    {att.feedback}
                  </p>
                )}

                {att.results.length > 0 && (
                  <ul className="space-y-1.5 border-t border-line/60 pt-2 text-[12px]">
                    {att.results.map((res, rIdx) => (
                      <li key={rIdx} className="flex items-start gap-2">
                        <Tag tone={res.met ? 'sage' : 'rose'}>
                          {res.met ? 'Met' : 'Missed'}
                        </Tag>
                        <div className="min-w-0 flex-1">
                          <p className="font-medium text-ink">
                            {res.text || 'Criterion'}
                          </p>
                          {res.note && (
                            <p className="text-ink-muted">{res.note}</p>
                          )}
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </div>
        </details>
      )}

      {/* Weekly progress chart & Posting fit bars */}
      <section aria-labelledby="progress-heading" className="space-y-4">
        <h3 id="progress-heading" className="font-serif text-[20px] font-medium text-ink">
          Progress over time
        </h3>

        {progressPoints.length === 0 ? (
          <p className="text-[13px] text-ink-muted">
            Progress points will appear as you complete weekly sprints.
          </p>
        ) : (
          <div className="space-y-3 rounded-[12px] border border-line bg-surface p-4">
            <p className="text-[12px] font-medium text-ink-muted">Weekly hours & blocks</p>
            <div className="space-y-2">
              {progressPoints.map((pt, idx) => {
                const hourPct = Math.round((pt.hours / maxWeekHours) * 100);
                const blockPct = Math.round((pt.blocks_passed / maxWeekBlocks) * 100);
                return (
                  <div key={idx} className="space-y-1 text-[12px]">
                    <div className="flex justify-between text-ink-secondary">
                      <span>Week of {formatDay(pt.week_start)}</span>
                      <span className="tabular">
                        {pt.blocks_passed} blocks · {pt.hours}h
                      </span>
                    </div>
                    <div className="flex h-1.5 w-full gap-1 overflow-hidden rounded-[4px] bg-raised">
                      <div
                        className="bg-accent rounded-[4px]"
                        style={{ width: `${Math.max(4, hourPct)}%` }}
                        title={`${pt.hours} hours`}
                      />
                      <div
                        className="bg-line-strong rounded-[4px]"
                        style={{ width: `${Math.max(4, blockPct)}%` }}
                        title={`${pt.blocks_passed} blocks passed`}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* Posting fit bars by title */}
        {postingFitEntries.length > 0 && (
          <div className="space-y-3 rounded-[12px] border border-line bg-surface p-4">
            <p className="text-[12px] font-medium text-ink-muted">
              Target job fit (latest status)
            </p>
            <div className="space-y-2.5">
              {postingFitEntries.map(([postingId, fitScore]) => {
                const title = postingTitleMap.get(postingId) || 'Target job';
                const pct = Math.round(fitScore * 100);
                return (
                  <div key={postingId} className="space-y-1">
                    <div className="flex items-center justify-between text-[12px]">
                      <span className="font-medium text-ink">{title}</span>
                      <span className="tabular text-ink-muted">{pct}% of must-haves proven</span>
                    </div>
                    <div className="h-1 w-full overflow-hidden rounded-[4px] bg-raised">
                      <div
                        className="h-full bg-accent rounded-[4px] fill-bar"
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}

export interface ProofViewProps {
  onSwitchProvider?: () => void;
}

/** Thin wrapper around SkillsPanel for compatibility */
export function ProofView({ onSwitchProvider }: ProofViewProps) {
  return (
    <section aria-labelledby="proof-view-heading" className="space-y-6">
      <header className="space-y-1">
        <h1 id="proof-view-heading" className="font-serif text-[24px] leading-tight font-medium text-ink">
          Proof & Skills
        </h1>
        <p className="text-[14px] text-ink-muted">
          Honest labels for every skill: Self-assessed, Self-check, Defended, or Artifact-backed.
        </p>
      </header>
      <SkillsPanel onSwitchProvider={onSwitchProvider} />
    </section>
  );
}
