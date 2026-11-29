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
  type SkillState,
} from '../api/types';
import { Banner } from '../components/Banner';
import { ProofCard } from '../components/brand/ProofCard';
import { ProofStamp, Tag } from '../components/Tag';
import { PROOF_MEANING, formatDay } from '../lib/labels';

const PROOF_TIERS: ProofStatus[] = [
  'artifact_backed',
  'defended',
  'self_check',
  'self_assessed',
];

export interface SkillsPanelProps {
  onSwitchProvider?: () => void;
  targetRole?: string;
}

export function SkillsPanel({ onSwitchProvider, targetRole }: SkillsPanelProps) {
  const [data, setData] = useState<ProofResponse | null>(null);
  const [progressPoints, setProgressPoints] = useState<ProgressPoint[]>([]);
  const [decodedPostings, setDecodedPostings] = useState<DecodedPosting[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [proofModalSkill, setProofModalSkill] = useState<SkillState | null>(null);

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
      <div className="card-paper p-6 text-[15px] text-ink-muted">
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

  const postingTitleMap = new Map<string, string>();
  for (const p of decodedPostings) {
    const title = p.title || (p.company ? `${p.company} posting` : 'Target job');
    postingTitleMap.set(p.posting_id, title);
  }

  const latestPoint = progressPoints[progressPoints.length - 1];
  const postingFitEntries = latestPoint
    ? Object.entries(latestPoint.posting_fit ?? {})
    : [];

  const todayDateLabel = new Date().toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });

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
                  className="btn-secondary min-h-[34px] px-2.5 text-[12px]"
                >
                  Switch provider
                </button>
              )}
              <button
                type="button"
                onClick={() => void loadData()}
                className="btn-secondary min-h-[34px] border-danger px-3 text-[12px] text-danger"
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
      <details className="card-paper space-y-3 p-4">
        <summary className="cursor-pointer text-[14px] font-medium text-ink">
          What the four proof stamps mean
        </summary>
        <div className="grid grid-cols-1 gap-3 pt-2 sm:grid-cols-2">
          {PROOF_TIERS.map((tier) => (
            <div
              key={tier}
              className="space-y-1.5 rounded-[var(--radius-md)] bg-surface-muted p-3.5"
            >
              <div className="flex items-center gap-2">
                <ProofStamp status={tier} size="sm" />
              </div>
              <p className="text-[13px] leading-relaxed text-ink-muted">
                {PROOF_MEANING[tier]}
              </p>
            </div>
          ))}
        </div>
      </details>

      {/* Summary stats */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="card-paper p-5">
          <p className="text-[13px] font-medium text-ink-muted">Defended skills</p>
          <p className="num-display mt-2 text-[32px] text-ink">
            {defendedCount} / {skills.length}
          </p>
        </div>
        <div className="card-paper p-5">
          <p className="text-[13px] font-medium text-ink-muted">Open weaknesses</p>
          <p className="num-display mt-2 text-[32px] text-ink">
            {openWeaknesses.length}
          </p>
        </div>
        <div className="card-paper p-5">
          <p className="text-[13px] font-medium text-ink-muted">Total checks</p>
          <p className="num-display mt-2 text-[32px] text-ink">
            {recentAttempts.length}
          </p>
        </div>
      </div>

      {/* Skills table */}
      <section aria-labelledby="skills-table-heading" className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 id="skills-table-heading" className="type-h3 text-ink">
            Skills (<span className="num-ui">{skills.length}</span>)
          </h3>
          <span className="text-[13px] text-ink-muted">
            Proof builds as you pass grounded practice blocks
          </span>
        </div>

        {skills.length === 0 ? (
          <p className="text-[14px] text-ink-muted">No skills logged in this plan yet.</p>
        ) : (
          <div className="card-paper overflow-x-auto">
            <table className="w-full min-w-[560px] divide-y divide-border text-left text-[14px]">
              <thead className="bg-surface-muted text-[13px] font-medium text-ink-muted">
                <tr>
                  <th scope="col" className="px-4 py-3">
                    Skill
                  </th>
                  <th scope="col" className="px-4 py-3">
                    Level
                  </th>
                  <th scope="col" className="px-4 py-3">
                    Proof stamp
                  </th>
                  <th scope="col" className="px-4 py-3">
                    Evidence
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {skills.map((skill, idx) => {
                  const canExport =
                    skill.status === 'defended' || skill.status === 'artifact_backed';
                  return (
                    <tr key={skill.skill_id || idx} className="transition-colors hover:bg-surface-muted/40">
                      <td className="px-4 py-3 font-medium text-ink">
                        <div className="flex flex-wrap items-center gap-2">
                          <span>{skill.name}</span>
                          {canExport && (
                            <button
                              type="button"
                              onClick={() => setProofModalSkill(skill)}
                              className="cursor-pointer rounded-[var(--radius-sm)] border border-border bg-surface px-2 py-0.5 text-[12px] font-medium text-ink transition-colors hover:bg-surface-muted"
                            >
                              Proof card
                            </button>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <Tag tone="stone">{LEVEL_LABELS[skill.level]}</Tag>
                      </td>
                      <td className="px-4 py-3">
                        <ProofStamp status={skill.status} size="sm" />
                      </td>
                      <td className="px-4 py-3 text-[13px] text-ink-muted">
                        {skill.evidence && skill.evidence.length > 0 ? (
                          <ul className="list-disc space-y-0.5 pl-4">
                            {skill.evidence.map((ev, evIdx) => (
                              <li key={evIdx}>{ev}</li>
                            ))}
                          </ul>
                        ) : (
                          <span className="text-ink-muted/70">No evidence yet</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Open weaknesses */}
      <section aria-labelledby="weaknesses-heading" className="space-y-3">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 id="weaknesses-heading" className="type-h3 text-ink">
            Open weaknesses (<span className="num-ui">{openWeaknesses.length}</span>)
          </h3>
          <span className="text-[13px] text-ink-muted">
            Targeted in future practice blocks until passed
          </span>
        </div>

        {openWeaknesses.length === 0 ? (
          <div className="card-paper p-4 text-[14px] text-ink-muted">
            No open weaknesses. All practice criteria met so far.
          </div>
        ) : (
          <ul className="space-y-2.5">
            {openWeaknesses.map((w, idx) => (
              <li
                key={idx}
                className="space-y-1 rounded-[var(--radius-md)] border border-warning/30 border-l-4 border-l-warning bg-warning-bg p-4 text-[14px] text-warning-ink"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 font-medium">
                  <span className="text-ink">
                    {w.skill_name || 'Skill'}{' '}
                    <span className="font-normal text-ink-muted">
                      · from {w.block_title || 'Practice block'}
                    </span>
                  </span>
                  <span className="num-ui text-[12px] text-warning-ink">
                    {formatDay(w.created_at)}
                  </span>
                </div>
                <p className="leading-relaxed text-ink">{w.text}</p>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Recent attempts */}
      {recentAttempts.length > 0 && (
        <details className="card-paper p-5">
          <summary className="type-h3 cursor-pointer text-ink">
            Recent attempts (<span className="num-ui">{recentAttempts.length}</span>)
          </summary>
          <div className="mt-4 space-y-3">
            {recentAttempts.map((att, idx) => (
              <div
                key={idx}
                className="space-y-2 rounded-[var(--radius-md)] bg-surface-muted p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Tag tone={att.passed ? 'sage' : 'rose'}>
                      {att.passed ? 'Passed' : 'Not met'}
                    </Tag>
                    <span className="text-[14px] font-medium text-ink">
                      {att.block_title || 'Practice block'}
                    </span>
                  </div>
                  <span className="num-ui text-[12px] text-ink-muted">
                    {formatDay(att.created_at)}
                  </span>
                </div>

                {att.feedback && (
                  <p className="text-[13px] leading-relaxed text-ink-muted">{att.feedback}</p>
                )}

                {att.results.length > 0 && (
                  <ul className="space-y-1.5 border-t border-border pt-2.5 text-[13px]">
                    {att.results.map((res, rIdx) => (
                      <li key={rIdx} className="flex items-start gap-2">
                        <Tag tone={res.met ? 'sage' : 'rose'}>
                          {res.met ? 'Met' : 'Missed'}
                        </Tag>
                        <div className="min-w-0 flex-1">
                          <p className="font-medium text-ink">{res.text || 'Criterion'}</p>
                          {res.note && <p className="text-ink-muted">{res.note}</p>}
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
        <h3 id="progress-heading" className="type-h3 text-ink">
          Progress over time
        </h3>

        {progressPoints.length === 0 ? (
          <p className="text-[14px] text-ink-muted">
            Progress points will appear as you complete weekly sprints.
          </p>
        ) : (
          <div className="card-paper space-y-3 p-5">
            <p className="text-[13px] font-medium text-ink-muted">Weekly hours &amp; blocks</p>
            <div className="space-y-3">
              {progressPoints.map((pt, idx) => {
                const hourPct = Math.round((pt.hours / maxWeekHours) * 100);
                const blockPct = Math.round((pt.blocks_passed / maxWeekBlocks) * 100);
                return (
                  <div key={idx} className="space-y-1.5 text-[13px]">
                    <div className="flex justify-between text-ink">
                      <span>Week of {formatDay(pt.week_start)}</span>
                      <span className="num-ui text-ink-muted">
                        {pt.blocks_passed} blocks · {pt.hours}h
                      </span>
                    </div>
                    <div className="flex h-2 w-full gap-1 overflow-hidden rounded-[var(--radius-pill)] bg-surface-muted">
                      <div
                        className="rounded-[var(--radius-pill)] bg-success"
                        style={{ width: `${Math.max(4, hourPct)}%` }}
                        title={`${pt.hours} hours`}
                      />
                      <div
                        className="rounded-[var(--radius-pill)] bg-field-ochre"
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

        {postingFitEntries.length > 0 && (
          <div className="card-paper space-y-3 p-5">
            <p className="text-[13px] font-medium text-ink-muted">
              Target job fit (latest status)
            </p>
            <div className="space-y-3">
              {postingFitEntries.map(([postingId, fitScore]) => {
                const title = postingTitleMap.get(postingId) || 'Target job';
                const pct = Math.round(fitScore * 100);
                return (
                  <div key={postingId} className="space-y-1.5">
                    <div className="flex items-center justify-between text-[13px]">
                      <span className="font-medium text-ink">{title}</span>
                      <span className="num-ui text-ink-muted">
                        {pct}% of must-haves proven
                      </span>
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-[var(--radius-pill)] bg-surface-muted">
                      <div
                        className="fill-bar h-full rounded-[var(--radius-pill)] bg-stamp-defended-border"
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

      {proofModalSkill && (
        <ProofCard
          open={Boolean(proofModalSkill)}
          onClose={() => setProofModalSkill(null)}
          mode="proof"
          skillName={proofModalSkill.name}
          tier={
            proofModalSkill.status === 'artifact_backed'
              ? 'artifact-backed'
              : 'defended'
          }
          targetRole={targetRole}
          dateLabel={todayDateLabel}
          blocksPassed={Math.max(1, proofModalSkill.evidence?.length ?? 1)}
          blocksTotal={Math.max(1, proofModalSkill.evidence?.length ?? 1)}
        />
      )}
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
        <h1 id="proof-view-heading" className="type-h1 text-ink">
          Proof &amp; skills
        </h1>
        <p className="text-[15px] text-ink-muted">
          Honest labels for every skill: Self-assessed, Self-check, Defended, or Artifact-backed.
        </p>
      </header>
      <SkillsPanel onSwitchProvider={onSwitchProvider} />
    </section>
  );
}
