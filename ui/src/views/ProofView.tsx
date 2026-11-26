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
import { levelTone, proofStatusTone } from '../components/tagTones';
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
      <div className="rounded-lg border border-line bg-surface p-6 text-sm text-ink-muted">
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
                  className="rounded-md border border-line bg-surface px-2.5 py-1 text-xs font-medium text-ink hover:bg-subtle"
                >
                  Switch provider
                </button>
              )}
              <button
                type="button"
                onClick={() => void loadData()}
                className="rounded-md border border-[#991b1b] bg-surface px-3 py-1 text-xs font-medium text-[#991b1b] hover:bg-canvas"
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
      <details className="space-y-3 rounded-lg border border-line bg-surface p-3">
        <summary className="cursor-pointer text-sm font-medium text-ink">What the proof labels mean</summary>
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          {PROOF_TIERS.map((tier) => (
            <div
              key={tier}
              className="space-y-1 rounded-lg border border-line bg-surface p-3"
            >
              <div className="flex items-center gap-2">
                <Tag tone={proofStatusTone(tier)}>{PROOF_LABEL[tier]}</Tag>
              </div>
              <p className="text-xs leading-relaxed text-ink-muted">
                {PROOF_MEANING[tier]}
              </p>
            </div>
          ))}
        </div>
      </details>

      {/* Summary stats */}
      <div className="grid grid-cols-3 gap-2.5">
        <div className="rounded-lg border border-line bg-surface p-3">
          <p className="text-xs text-ink-faint">Defended skills</p>
          <p className="mt-1 text-lg font-medium tabular-nums text-ink">
            {defendedCount} / {skills.length}
          </p>
        </div>
        <div className="rounded-lg border border-line bg-surface p-3">
          <p className="text-xs text-ink-faint">Open weaknesses</p>
          <p className="mt-1 text-lg font-medium tabular-nums text-ink">
            {openWeaknesses.length}
          </p>
        </div>
        <div className="rounded-lg border border-line bg-surface p-3">
          <p className="text-xs text-ink-faint">Total checks</p>
          <p className="mt-1 text-lg font-medium tabular-nums text-ink">
            {recentAttempts.length}
          </p>
        </div>
      </div>

      {/* Skills table */}
      <section aria-labelledby="skills-table-heading" className="space-y-3">
        <div className="flex items-baseline justify-between gap-2">
          <h3 id="skills-table-heading" className="font-serif text-lg font-medium text-ink">
            Skills ({skills.length})
          </h3>
          <span className="text-xs text-ink-faint">
            Proof builds as you pass grounded practice blocks
          </span>
        </div>

        {skills.length === 0 ? (
          <p className="text-sm text-ink-muted">No skills logged in this plan yet.</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-line bg-surface">
            <table className="w-full min-w-[500px] divide-y divide-line text-left text-sm">
              <thead className="bg-canvas/60 text-xs font-medium text-ink-muted">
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
                  <tr key={idx} className="hover:bg-subtle/40">
                    <td className="px-4 py-2.5 font-medium text-ink">{skill.name}</td>
                    <td className="px-4 py-2.5">
                      <Tag tone={levelTone(skill.level)}>{LEVEL_LABELS[skill.level]}</Tag>
                    </td>
                    <td className="px-4 py-2.5">
                      <Tag tone={proofStatusTone(skill.status)}>
                        {PROOF_LABEL[skill.status]}
                      </Tag>
                    </td>
                    <td className="px-4 py-2.5 text-xs text-ink-muted">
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
          <h3 id="weaknesses-heading" className="font-serif text-lg font-medium text-ink">
            Open weaknesses ({openWeaknesses.length})
          </h3>
          <span className="text-xs text-ink-faint">
            Targeted in future practice blocks until passed
          </span>
        </div>

        {openWeaknesses.length === 0 ? (
          <div className="rounded-lg border border-line bg-surface p-4 text-xs text-ink-muted">
            No open weaknesses. All practice criteria met so far.
          </div>
        ) : (
          <ul className="space-y-2">
            {openWeaknesses.map((w, idx) => (
              <li
                key={idx}
                className="space-y-1 rounded-lg border border-[#f0dfb8] bg-[#fbf3e1] p-3 text-xs text-[#7a5410]"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 font-medium">
                  <span className="text-ink">
                    {w.skill_name || 'Skill'}{' '}
                    <span className="font-normal text-ink-muted">
                      · from {w.block_title || 'Practice block'}
                    </span>
                  </span>
                  <span className="text-[11px] text-[#7a5410]">
                    {formatDay(w.created_at)}
                  </span>
                </div>
                <p className="leading-relaxed">{w.text}</p>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Recent attempts collapsed with criterion text */}
      {recentAttempts.length > 0 && (
        <details className="rounded-lg border border-line bg-surface p-4">
          <summary className="cursor-pointer font-serif text-base font-medium text-ink">
            Recent attempts ({recentAttempts.length})
          </summary>
          <div className="mt-4 space-y-3">
            {recentAttempts.map((att, idx) => (
              <div
                key={idx}
                className="space-y-2 rounded-md border border-line bg-canvas/60 p-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Tag tone={att.passed ? 'sage' : 'rose'}>
                      {att.passed ? 'Passed' : 'Not met'}
                    </Tag>
                    <span className="text-xs font-medium text-ink">
                      {att.block_title || 'Practice block'}
                    </span>
                  </div>
                  <span className="text-[11px] text-ink-faint">
                    {formatDay(att.created_at)}
                  </span>
                </div>

                {att.feedback && (
                  <p className="text-xs leading-relaxed text-ink-muted">
                    {att.feedback}
                  </p>
                )}

                {att.results.length > 0 && (
                  <ul className="space-y-1 border-t border-line pt-2 text-xs">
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
        <h3 id="progress-heading" className="font-serif text-lg font-medium text-ink">
          Progress over time
        </h3>

        {progressPoints.length === 0 ? (
          <p className="text-xs text-ink-faint">
            Progress points will appear as you complete weekly sprints.
          </p>
        ) : (
          <div className="space-y-3 rounded-lg border border-line bg-surface p-4">
            <p className="text-xs font-medium text-ink-muted">Weekly hours & blocks</p>
            <div className="space-y-2">
              {progressPoints.map((pt, idx) => {
                const hourPct = Math.round((pt.hours / maxWeekHours) * 100);
                const blockPct = Math.round((pt.blocks_passed / maxWeekBlocks) * 100);
                return (
                  <div key={idx} className="space-y-1 text-xs">
                    <div className="flex justify-between text-ink-muted">
                      <span>Week of {formatDay(pt.week_start)}</span>
                      <span>
                        {pt.blocks_passed} blocks · {pt.hours}h
                      </span>
                    </div>
                    <div className="flex h-2 w-full gap-1 overflow-hidden rounded bg-subtle">
                      <div
                        className="bg-ink"
                        style={{ width: `${Math.max(4, hourPct)}%` }}
                        title={`${pt.hours} hours`}
                      />
                      <div
                        className="bg-line-strong"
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
          <div className="space-y-3 rounded-lg border border-line bg-surface p-4">
            <p className="text-xs font-medium text-ink-muted">
              Target job fit (latest status)
            </p>
            <div className="space-y-2.5">
              {postingFitEntries.map(([postingId, fitScore]) => {
                const title = postingTitleMap.get(postingId) || 'Target job';
                const pct = Math.round(fitScore * 100);
                return (
                  <div key={postingId} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-ink">{title}</span>
                      <span className="tabular-nums text-ink-muted">{pct}% of must-haves proven</span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-subtle">
                      <div
                        className="h-full bg-ink transition-all"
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
        <h1 id="proof-view-heading" className="font-serif text-2xl font-medium text-ink">
          Proof & Skills
        </h1>
        <p className="text-sm text-ink-muted">
          Honest labels for every skill: Self-assessed, Self-check, Defended, or Artifact-backed.
        </p>
      </header>
      <SkillsPanel onSwitchProvider={onSwitchProvider} />
    </section>
  );
}
