import { useCallback, useEffect, useState } from 'react';
import { getErrorMessage, getProof } from '../api/client';
import { LEVEL_LABELS, PROOF_STATUS_LABELS, type ProofResponse } from '../api/types';
import { Tag } from '../components/Tag';
import { levelTone, proofStatusTone } from '../components/tagTones';
import { formatShortDate } from '../utils/url';

export function ProofView() {
  const [data, setData] = useState<ProofResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadProof = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await getProof();
      setData(response);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadProof();
  }, [loadProof]);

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

  return (
    <section aria-labelledby="proof-heading" className="space-y-6">
      <header className="space-y-1">
        <h1 id="proof-heading" className="text-2xl font-medium text-ink">
          Proof
        </h1>
        <p className="text-sm text-ink-muted">
          Honest labels for every skill: Self-assessed, Self-check, Defended, or Artifact-backed.
        </p>
      </header>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-[#f2ccc9] bg-[#fbeae9] p-3.5 text-sm text-[#991b1b]"
        >
          {error}
        </div>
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
