import { useEffect, useMemo, useState } from 'react';
import {
  formatQuestionType,
  formatScore,
  formatVerdictLabel,
  type SkillTest,
  type VerdictStatus,
} from '../../api/skillTest';
import { LEVEL_LABELS } from '../../api/types';
import { Banner } from '../../components/Banner';
import { Disclosure } from '../../components/Disclosure';
import { ProofStamp, Tag } from '../../components/Tag';
import { levelTone, type TagTone } from '../../components/tagTones';
import { VerdictBar } from '../../components/skill-test/VerdictBar';
import { PROOF_LABEL } from '../../lib/labels';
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
  const [stampVisible, setStampVisible] = useState(false);

  useEffect(() => {
    const id = window.requestAnimationFrame(() => {
      setStampVisible(true);
    });
    return () => window.cancelAnimationFrame(id);
  }, [test.id]);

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
      <div className="mx-auto max-w-[1040px] space-y-4">
        <Banner
          tone="warning"
          action={
            <button
              type="button"
              onClick={onBackToLobby}
              className="h-8 rounded-[8px] border border-line bg-surface px-3 text-[13px] font-medium text-ink hover:bg-raised"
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
  const headerRuleClass =
    score >= 80 ? 'rule-success' : score >= 50 ? 'rule-warn' : 'rule-danger';

  const lessonRecommendations = report.recommendations.filter(
    (rec) => rec.source === 'lesson_section',
  );
  const rescueRecommendations = report.recommendations
    .filter((rec) => rec.source === 'rescue')
    .slice(0, 2);

  const resolveStrengthLabel = (entry: string): string =>
    conceptTitles.get(entry) ?? entry;

  return (
    <div className="mx-auto max-w-[1040px] space-y-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          onClick={onBackToLobby}
          className="h-9 rounded-[8px] px-3 text-[14px] font-medium text-ink-secondary transition-colors hover:bg-raised hover:text-ink"
        >
          Back to skill tests
        </button>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => onRetake(test.skill_id)}
            className="h-9 rounded-[8px] border border-line bg-surface px-4 text-[14px] font-medium text-ink transition-colors hover:bg-raised"
          >
            Retake test
          </button>
        </div>
      </div>

      {/* Score + Proof stamp header */}
      <section
        aria-label="Test result summary"
        className={`rise rounded-[12px] border border-line bg-surface p-5 space-y-5 ${headerRuleClass}`}
      >
        <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div className="space-y-1.5">
            <p className="text-[13px] text-ink-muted">
              Skill test report
              {test.updated_at ? ` · ${formatShortDate(test.updated_at)}` : ''}
            </p>
            <h1 className="font-serif text-[28px] leading-tight text-ink">
              {test.skill_name}
            </h1>
          </div>

          <div className="flex flex-wrap items-center gap-3 sm:justify-end">
            <div className="text-left sm:text-right">
              <div className="font-serif text-[44px] leading-none tabular text-ink">
                {formatScore(score)}
              </div>
              <p className="mt-1 text-[12px] text-ink-muted">Weighted score</p>
            </div>

            <div
              className={`flex flex-wrap items-center gap-2 transition-all duration-[240ms] ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none motion-reduce:transform-none ${
                stampVisible ? 'opacity-100 scale-100' : 'opacity-0 scale-[0.96]'
              }`}
            >
              <ProofStamp
                status={report.applied_status}
                label={PROOF_LABEL[report.applied_status]}
              />
              <Tag tone={levelTone(report.suggested_level)}>
                {LEVEL_LABELS[report.suggested_level]}
              </Tag>
            </div>
          </div>
        </div>

        <VerdictBar turns={test.turns} total={Math.max(20, test.turns.length)} />

        {!test.grounded && (
          <Banner tone="warning">
            {test.warning ||
              'This test ran as a topic check without a verified reading source attached, so proof is capped at Self-check until a grounded source is linked.'}
          </Banner>
        )}

        {report.review_notice && (
          <Banner tone="info">{report.review_notice}</Banner>
        )}

        {report.retest_note && (
          <div className="rounded-[8px] bg-raised p-3 text-[14px] leading-relaxed text-ink-secondary">
            {report.retest_note}
          </div>
        )}

        {report.rescue_warning && (
          <Banner tone="warning">{report.rescue_warning}</Banner>
        )}
      </section>

      {/* Strengths vs Misconceptions */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <section
          aria-labelledby="report-strengths-heading"
          className="rounded-[12px] border border-line bg-surface p-5 space-y-3"
        >
          <h2 id="report-strengths-heading" className="font-serif text-[20px] text-ink">
            Strengths
          </h2>
          {report.strengths.length === 0 ? (
            <p className="text-[14px] text-ink-muted">
              No concepts crossed the 80% threshold yet. Review the recommended sections below and try again.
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
          aria-labelledby="report-misconceptions-heading"
          className="rounded-[12px] border border-line bg-surface p-5 space-y-3"
        >
          <h2
            id="report-misconceptions-heading"
            className="font-serif text-[20px] text-ink"
          >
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
                    className="rounded-[8px] bg-raised p-3 space-y-1.5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-[14px] font-medium text-ink">
                        {item.label}
                      </span>
                      <span className="tabular rounded-[4px] bg-surface px-2 py-0.5 text-[12px] text-ink-muted">
                        Q{displayQuestionNumber}
                      </span>
                    </div>
                    {conceptTitle && (
                      <p className="text-[12px] text-ink-muted">{conceptTitle}</p>
                    )}
                    {item.evidence_quote && (
                      <blockquote className="border-l-2 border-danger pl-3 text-[13px] leading-relaxed text-ink-secondary">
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

      {/* Fix your gaps */}
      <section
        aria-labelledby="report-gaps-heading"
        className="rounded-[12px] border border-line bg-surface p-5 space-y-4"
      >
        <div className="space-y-1">
          <h2 id="report-gaps-heading" className="font-serif text-[20px] text-ink">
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
                <h3 className="text-[13px] font-medium text-ink-secondary">
                  Lesson sections to review
                </h3>
                <ul className="space-y-2">
                  {lessonRecommendations.map((rec, idx) => {
                    const safeUrl = safeExternalUrl(rec.url);
                    const conceptTitle = conceptTitles.get(rec.concept_id);
                    return (
                      <li
                        key={`${rec.concept_id}-${idx}`}
                        className="flex flex-col gap-2.5 rounded-[8px] bg-raised px-3 py-2.5 sm:flex-row sm:items-center sm:justify-between"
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
                        <div className="flex items-center gap-2">
                          <Tag tone="stone">Lesson section</Tag>
                          {safeUrl && (
                            <a
                              href={safeUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="h-8 inline-flex items-center rounded-[8px] border border-line bg-surface px-3 text-[13px] font-medium text-ink hover:bg-raised"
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
                <h3 className="text-[13px] font-medium text-ink-secondary">
                  Extra guides for your weakest concepts
                </h3>
                <ul className="space-y-2">
                  {rescueRecommendations.map((rec, idx) => {
                    const safeUrl = safeExternalUrl(rec.url);
                    const conceptTitle = conceptTitles.get(rec.concept_id);
                    return (
                      <li
                        key={`${rec.concept_id}-rescue-${idx}`}
                        className="flex flex-col gap-2.5 rounded-[8px] bg-raised px-3 py-2.5 sm:flex-row sm:items-center sm:justify-between"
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
                        <div className="flex items-center gap-2">
                          <Tag tone="sky">Guide</Tag>
                          {safeUrl && (
                            <a
                              href={safeUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="h-8 inline-flex items-center rounded-[8px] border border-line bg-surface px-3 text-[13px] font-medium text-ink hover:bg-raised"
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

      {/* Collapsible 20-turn transcript */}
      <section
        aria-label="Question transcript"
        className="rounded-[12px] border border-line bg-surface p-5"
      >
        <Disclosure
          label="Full 20-turn transcript"
          count={test.turns.length}
        >
          <div className="mt-3 divide-y divide-line">
            {test.turns.map((turn, idx) => {
              const q = turn.question;
              const qNum = idx + 1;
              const conceptTitle = conceptTitles.get(q.concept_id);
              const verdict = turn.verdict;
              return (
                <article key={q.id || idx} className="space-y-3 py-4 first:pt-2 last:pb-0">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="tabular text-[13px] font-medium text-ink">
                        Q{qNum}
                      </span>
                      <Tag tone="stone">{formatQuestionType(q.q_type)}</Tag>
                      {q.turn_kind === 'probe' && (
                        <Tag tone="rose">Checking reasoning</Tag>
                      )}
                      {q.turn_kind === 'corrective' && (
                        <Tag tone="sky">Apply the fix</Tag>
                      )}
                      {conceptTitle && (
                        <span className="text-[12px] text-ink-muted">
                          {conceptTitle}
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-2">
                      <span className="tabular rounded-[4px] bg-raised px-2 py-0.5 text-[12px] text-ink-muted">
                        L{q.difficulty}
                      </span>
                      {verdict && (
                        <Tag tone={verdictTone(verdict.status)}>
                          {formatVerdictLabel(verdict.status)}
                        </Tag>
                      )}
                    </div>
                  </div>

                  <p className="text-[14px] leading-relaxed text-ink whitespace-pre-wrap">
                    {q.prompt}
                  </p>

                  <div className="rounded-[8px] bg-raised p-3 space-y-2">
                    <p className="text-[12px] font-medium text-ink-muted">
                      Your answer
                    </p>
                    <p className="text-[13px] leading-relaxed text-ink whitespace-pre-wrap">
                      {turn.answer?.trim() || 'No answer recorded.'}
                    </p>
                  </div>

                  {verdict && (
                    <div className="space-y-1.5 text-[13px]">
                      <p className="leading-relaxed text-ink-secondary">
                        {verdict.feedback}
                      </p>
                      {verdict.evidence_quote && (
                        <blockquote className="border-l-2 border-line-strong pl-3 text-[12px] text-ink-muted">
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
  );
}
