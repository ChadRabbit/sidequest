import { useMemo, useState } from 'react';
import {
  formatQuestionType,
  formatVerdictLabel,
  type SkillTest,
  type VerdictStatus,
} from '../../api/skillTest';
import { LEVEL_LABELS } from '../../api/types';
import { Banner } from '../../components/Banner';
import { ProofCard, type VerdictOutcome } from '../../components/brand/ProofCard';
import { TrailPattern } from '../../components/brand/TrailPattern';
import { Disclosure } from '../../components/Disclosure';
import { VerdictBar } from '../../components/skill-test/VerdictBar';
import { ProofStamp, Tag } from '../../components/Tag';
import { levelTone, type TagTone } from '../../components/tagTones';
import { navigate } from '../../lib/router';
import { formatShortDate, safeExternalUrl } from '../../utils/url';

export interface ReportProps {
  test: SkillTest;
  onBackToLobby: () => void;
  onRetake: (skillId: string) => void;
}

function verdictTone(status: VerdictStatus): TagTone {
  switch (status) {
    case 'correct':
      return 'sage';
    case 'partial':
      return 'amber';
    case 'wrong':
      return 'rose';
  }
}

export function Report({ test, onBackToLobby, onRetake }: ReportProps) {
  const [proofCardOpen, setProofCardOpen] = useState(false);

  const conceptTitles = useMemo(() => {
    const map = new Map<string, string>();
    for (const c of test.concepts ?? []) {
      if (c.id && c.title) {
        map.set(c.id, c.title);
      }
    }
    return map;
  }, [test.concepts]);

  const report = test.report;
  if (!report) {
    return (
      <div className="mx-auto max-w-[1080px] px-5 py-8 lg:px-8">
        <Banner
          tone="warning"
          action={
            <button
              type="button"
              onClick={onBackToLobby}
              className="btn-secondary min-h-[34px] px-3 text-[13px]"
            >
              Back to skill tests
            </button>
          }
        >
          This test report is not ready yet.
        </Banner>
      </div>
    );
  }

  const score = report.weighted_score;
  const roundedScore = Math.round(score * 10) / 10;
  const displayScore = Number.isInteger(roundedScore)
    ? `${roundedScore}`
    : roundedScore.toFixed(1);

  const lessonRecommendations = report.recommendations.filter(
    (rec) => rec.source === 'lesson_section',
  );
  const rescueRecommendations = report.recommendations
    .filter((rec) => rec.source === 'rescue')
    .slice(0, 2);

  const resolveStrengthLabel = (entry: string): string =>
    conceptTitles.get(entry) ?? entry;

  const canShareProofCard =
    report.applied_status === 'defended' ||
    report.applied_status === 'artifact_backed';

  const cardTier =
    report.applied_status === 'artifact_backed' ? 'artifact-backed' : 'defended';

  const verdictOutcomes: VerdictOutcome[] = test.turns
    .slice(0, 20)
    .map((t) => {
      const s = t.verdict?.status;
      if (s === 'correct') return 'pass';
      if (s === 'partial') return 'partial';
      return 'miss';
    });

  let correctCount = 0;
  let partialCount = 0;
  let wrongCount = 0;
  for (const t of test.turns) {
    if (t.verdict?.status === 'correct') correctCount += 1;
    else if (t.verdict?.status === 'partial') partialCount += 1;
    else if (t.verdict?.status === 'wrong') wrongCount += 1;
  }

  const reportSummarySentence =
    score >= 80 && test.grounded
      ? 'Strong defence across your grounded reading sources — this skill is stamped Defended.'
      : score >= 80
        ? 'Strong topic mastery across all 20 adaptive turns.'
        : score >= 50
          ? 'Solid working foundation with a few targeted concepts left to reinforce.'
          : 'Early check complete — review the recommended sections below before retrying.';

  const dateLabel =
    formatShortDate(test.updated_at || test.created_at) ||
    new Date().toLocaleDateString(undefined, {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
    });

  return (
    <div className="min-h-screen bg-ground text-ink">
      {/* Hero Moment — Full-bleed Forest Pine Score Poster */}
      <section
        aria-label="Test result summary"
        className="anim-poster-enter relative overflow-hidden bg-field-pine px-5 py-8 text-on-pine lg:px-8 lg:py-10"
      >
        <TrailPattern
          variant="contours"
          tone="pine"
          className="pointer-events-none absolute right-0 bottom-0 hidden h-[210px] w-[280px] opacity-75 lg:block"
        />

        <div className="relative z-10 mx-auto max-w-[1080px]">
          {/* Top row */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-3 text-[14px] text-on-pine-muted">
              <span>Skill test report</span>
              <span aria-hidden="true">·</span>
              <span className="num-ui">{dateLabel}</span>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={onBackToLobby}
                className="min-h-[36px] cursor-pointer rounded-[var(--radius-sm)] px-3 text-[13px] font-medium text-on-pine-muted transition-colors hover:bg-field-pine-line hover:text-on-pine"
              >
                Back to skill tests
              </button>
              <button
                type="button"
                onClick={() => onRetake(test.skill_id)}
                className="min-h-[36px] cursor-pointer rounded-[var(--radius-sm)] border border-field-pine-line px-3.5 text-[13px] font-medium text-on-pine transition-colors hover:bg-field-pine-line"
              >
                Retake test
              </button>
            </div>
          </div>

          {/* Main poster grid */}
          <div className="mt-4 grid items-end gap-6 lg:grid-cols-[1fr_auto]">
            <div className="max-w-[560px]">
              <h1 className="type-hero text-on-pine">{test.skill_name}</h1>
              <div className="mt-4 flex flex-wrap items-center gap-2.5">
                <ProofStamp
                  status={report.applied_status}
                  size="lg"
                  animated
                />
                <Tag tone={levelTone(report.suggested_level)}>
                  {LEVEL_LABELS[report.suggested_level]}
                </Tag>
              </div>
              <p className="mt-3 max-w-[54ch] text-[15px] leading-relaxed text-on-pine-muted">
                {reportSummarySentence}
              </p>
            </div>

            <div className="space-y-3">
              <div className="flex items-baseline gap-2">
                <span className="num-display text-on-pine">{displayScore}</span>
                <span className="num-ui text-[24px] font-medium text-on-pine-muted">
                  / 100
                </span>
              </div>
              <VerdictBar
                turns={test.turns}
                total={Math.max(20, test.turns.length)}
                onDark
                stagger
                className="w-full sm:w-[280px]"
              />
            </div>
          </div>

          {/* Poster Action row */}
          <div className="mt-6 flex flex-wrap items-center gap-3">
            {canShareProofCard && (
              <button
                type="button"
                onClick={() => setProofCardOpen(true)}
                className="btn-primary"
              >
                Share proof card
              </button>
            )}
            <button
              type="button"
              onClick={() => navigate('today')}
              className="min-h-[44px] cursor-pointer rounded-[var(--radius-md)] border border-[#BBD3C9] bg-transparent px-5 text-[15px] font-medium text-on-pine transition-colors hover:bg-field-pine-line"
            >
              Return to trail
            </button>
          </div>
        </div>
      </section>

      {/* Report Body on Calm Neutral Ground */}
      <div className="mx-auto max-w-[1080px] space-y-6 px-5 py-7 lg:px-8">
        {!test.grounded && (
          <Banner tone="warning">
            {test.warning ||
              'This test ran as a topic check without a verified reading source attached, so proof is capped at Self-check until a grounded source is linked.'}
          </Banner>
        )}

        {report.review_notice && <Banner tone="info">{report.review_notice}</Banner>}

        {report.retest_note && (
          <div className="card-paper p-4 text-[14px] leading-relaxed text-ink-muted">
            {report.retest_note}
          </div>
        )}

        {report.rescue_warning && (
          <Banner tone="warning">{report.rescue_warning}</Banner>
        )}

        {/* Balanced 2-Column Layout: Left stacks Strengths + Fix your gaps, Right has Misconceptions */}
        <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[1fr_1.15fr]">
          <div className="space-y-6">
            <section
              aria-labelledby="report-strengths-heading"
              className="card-paper space-y-4 p-6"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 id="report-strengths-heading" className="type-h2 text-ink">
                  Strengths
                </h2>
                <div className="flex flex-wrap items-center gap-1.5 text-[12px]">
                  <span className="num-ui rounded-[var(--radius-sm)] bg-success-bg px-2 py-0.5 text-success-ink">
                    {correctCount} pass
                  </span>
                  <span className="num-ui rounded-[var(--radius-sm)] bg-warning-bg px-2 py-0.5 text-warning-ink">
                    {partialCount} partial
                  </span>
                  <span className="num-ui rounded-[var(--radius-sm)] bg-danger-bg px-2 py-0.5 text-danger-ink">
                    {wrongCount} miss
                  </span>
                </div>
              </div>

              {report.strengths.length === 0 ? (
                <p className="text-[14px] leading-relaxed text-ink-muted">
                  No concepts crossed the 80% threshold yet. Review the targeted sections below and
                  try again.
                </p>
              ) : (
                <ul className="space-y-2.5">
                  {report.strengths.map((item, idx) => (
                    <li key={idx} className="flex items-start gap-2.5 text-[14px] text-ink">
                      <svg
                        aria-hidden="true"
                        viewBox="0 0 16 16"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        className="mt-1 h-4 w-4 shrink-0 text-success"
                      >
                        <polyline points="3.5 8.5 6.5 11.5 12.5 4.5" />
                      </svg>
                      <span>{resolveStrengthLabel(item)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section
              aria-labelledby="report-gaps-heading"
              className="card-paper space-y-4 p-6"
            >
              <div className="space-y-1">
                <h2 id="report-gaps-heading" className="type-h2 text-ink">
                  Fix your gaps
                </h2>
                <p className="text-[13px] text-ink-muted">
                  Targeted lesson sections and study guides for concepts scoring under 70%.
                </p>
              </div>

              {lessonRecommendations.length === 0 && rescueRecommendations.length === 0 ? (
                <p className="text-[14px] text-ink-muted">
                  No concepts fell below 70% in this assessment.
                </p>
              ) : (
                <div className="space-y-4">
                  {lessonRecommendations.length > 0 && (
                    <div className="space-y-2">
                      <h3 className="text-[13px] font-semibold text-ink-muted">
                        Lesson sections to review
                      </h3>
                      <ul className="space-y-2">
                        {lessonRecommendations.map((rec, idx) => {
                          const safeUrl = safeExternalUrl(rec.url);
                          const conceptTitle = conceptTitles.get(rec.concept_id);
                          return (
                            <li
                              key={`${rec.concept_id}-${idx}`}
                              className="flex flex-col gap-2.5 rounded-[var(--radius-md)] bg-surface-muted px-3.5 py-3 sm:flex-row sm:items-center sm:justify-between"
                            >
                              <div className="min-w-0 flex-1 space-y-0.5">
                                <div className="text-[14px] font-medium text-ink">
                                  {rec.title}
                                </div>
                                {conceptTitle && conceptTitle !== rec.title && (
                                  <div className="text-[12px] text-ink-muted">
                                    {conceptTitle}
                                  </div>
                                )}
                              </div>
                              <div className="flex shrink-0 items-center gap-2">
                                <Tag tone="stone">Lesson section</Tag>
                                {safeUrl && (
                                  <a
                                    href={safeUrl}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="btn-secondary min-h-[34px] px-3 text-[12px]"
                                  >
                                    Open section
                                  </a>
                                )}
                              </div>
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  )}

                  {rescueRecommendations.length > 0 && (
                    <div className="space-y-2">
                      <h3 className="text-[13px] font-semibold text-ink-muted">
                        Extra guides for your weakest concepts
                      </h3>
                      <ul className="space-y-2">
                        {rescueRecommendations.map((rec, idx) => {
                          const safeUrl = safeExternalUrl(rec.url);
                          const conceptTitle = conceptTitles.get(rec.concept_id);
                          return (
                            <li
                              key={`${rec.concept_id}-rescue-${idx}`}
                              className="flex flex-col gap-2.5 rounded-[var(--radius-md)] bg-surface-muted px-3.5 py-3 sm:flex-row sm:items-center sm:justify-between"
                            >
                              <div className="min-w-0 flex-1 space-y-0.5">
                                <div className="text-[14px] font-medium text-ink">
                                  {rec.title}
                                </div>
                                {conceptTitle && conceptTitle !== rec.title && (
                                  <div className="text-[12px] text-ink-muted">
                                    {conceptTitle}
                                  </div>
                                )}
                              </div>
                              <div className="flex shrink-0 items-center gap-2">
                                <Tag tone="sky">Guide</Tag>
                                {safeUrl && (
                                  <a
                                    href={safeUrl}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="btn-secondary min-h-[34px] px-3 text-[12px]"
                                  >
                                    Read guide
                                  </a>
                                )}
                              </div>
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  )}
                </div>
              )}
            </section>
          </div>

          {/* Right column: Misconceptions */}
          <section
            aria-labelledby="report-misconceptions-heading"
            className="card-paper space-y-4 p-6"
          >
            <h2 id="report-misconceptions-heading" className="type-h2 text-ink">
              Misconceptions
            </h2>
            {report.misconceptions.length === 0 ? (
              <p className="text-[14px] text-ink-muted">
                No specific misconceptions were flagged across your answers.
              </p>
            ) : (
              <ul className="space-y-3">
                {report.misconceptions.map((item, idx) => {
                  const conceptTitle = conceptTitles.get(item.concept_id);
                  const zeroBased = (test.turns[0]?.index ?? 0) === 0;
                  const displayQuestionNumber = zeroBased
                    ? item.turn_index + 1
                    : item.turn_index;
                  return (
                    <li
                      key={`${item.concept_id}-${item.turn_index}-${idx}`}
                      className="space-y-2 rounded-[var(--radius-md)] bg-surface-muted p-4"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-[14px] font-semibold text-ink">
                          {item.label}
                        </span>
                        <span className="num-ui rounded-[var(--radius-sm)] border border-border bg-surface px-2 py-0.5 text-[12px] text-ink-muted">
                          Q{displayQuestionNumber}
                        </span>
                      </div>
                      {conceptTitle && (
                        <p className="text-[12px] text-ink-muted">{conceptTitle}</p>
                      )}
                      {item.evidence_quote && (
                        <blockquote className="border-l-2 border-danger pl-3 text-[13px] leading-relaxed text-ink">
                          {item.evidence_quote}
                        </blockquote>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </div>

        {/* Collapsible 20-turn transcript */}
        <section aria-label="Question transcript" className="card-paper px-6 py-4">
          <Disclosure label="Full 20-turn transcript" count={test.turns.length}>
            <div className="mt-3 divide-y divide-border">
              {test.turns.map((turn, idx) => {
                const q = turn.question;
                const qNum = idx + 1;
                const conceptTitle = conceptTitles.get(q.concept_id);
                const verdict = turn.verdict;
                return (
                  <article key={q.id || idx} className="space-y-3 py-4 first:pt-2 last:pb-0">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="num-ui text-[14px] text-ink">Q{qNum}</span>
                        <Tag tone="stone">{formatQuestionType(q.q_type)}</Tag>
                        {q.turn_kind === 'probe' && (
                          <Tag tone="rose">Checking reasoning</Tag>
                        )}
                        {q.turn_kind === 'corrective' && (
                          <Tag tone="sky">Apply the fix</Tag>
                        )}
                        {conceptTitle && (
                          <span className="text-[13px] text-ink-muted">{conceptTitle}</span>
                        )}
                      </div>

                      <div className="flex items-center gap-2">
                        <span className="num-ui rounded-[var(--radius-sm)] bg-surface-muted px-2 py-0.5 text-[12px] text-ink-muted">
                          L{q.difficulty}
                        </span>
                        {verdict && (
                          <Tag tone={verdictTone(verdict.status)}>
                            {formatVerdictLabel(verdict.status)}
                          </Tag>
                        )}
                      </div>
                    </div>

                    <p className="whitespace-pre-wrap text-[15px] leading-relaxed text-ink">
                      {q.prompt}
                    </p>

                    <div className="space-y-1.5 rounded-[var(--radius-md)] bg-surface-muted p-3.5">
                      <p className="text-[12px] font-semibold text-ink-muted">Your answer</p>
                      <p className="whitespace-pre-wrap text-[14px] leading-relaxed text-ink">
                        {turn.answer?.trim() || 'No answer recorded.'}
                      </p>
                    </div>

                    {verdict && (
                      <div className="space-y-1.5 text-[14px]">
                        <p className="leading-relaxed text-ink-muted">{verdict.feedback}</p>
                        {verdict.evidence_quote && (
                          <blockquote className="border-l-2 border-border-strong pl-3 text-[13px] text-ink-muted">
                            {verdict.evidence_quote}
                          </blockquote>
                        )}
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          </Disclosure>
        </section>
      </div>

      {canShareProofCard && (
        <ProofCard
          open={proofCardOpen}
          onClose={() => setProofCardOpen(false)}
          mode="skill-test"
          skillName={test.skill_name}
          tier={cardTier}
          dateLabel={dateLabel}
          score={Math.round(score)}
          verdicts={verdictOutcomes}
        />
      )}
    </div>
  );
}
