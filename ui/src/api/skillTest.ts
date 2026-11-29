import { ApiError, requestJson } from './client';
import type { Job, Level, ProofStatus } from './types';

export interface ConceptSpec {
  id: string;
  title: string;
  resource_id: string;
  section_title: string;
  anchor_url: string;
  excerpt: string;
}

export type QuestionDifficulty = 1 | 2 | 3;
export type QuestionTurnKind = 'standard' | 'probe' | 'corrective';

export interface Question {
  id: string;
  index: number;
  concept_id: string;
  difficulty: QuestionDifficulty;
  q_type: string;
  turn_kind: QuestionTurnKind;
  prompt: string;
  rubric?: unknown;
  anchor_url: string;
}

export type VerdictStatus = 'correct' | 'partial' | 'wrong';

export interface Verdict {
  status: VerdictStatus;
  feedback: string;
  concept_id: string;
  misconception?: string | null;
  evidence_quote?: string | null;
}

export interface Turn {
  index: number;
  question: Question;
  answer: string | null;
  verdict: Verdict | null;
  answered_at: string | null;
}

export interface ReportMisconception {
  concept_id: string;
  label: string;
  evidence_quote: string;
  turn_index: number;
}

export interface ReportRecommendation {
  concept_id: string;
  title: string;
  url: string;
  source: 'lesson_section' | 'rescue';
}

export interface Report {
  weighted_score: number;
  suggested_level: Level;
  applied_status: ProofStatus;
  strengths: string[];
  misconceptions: ReportMisconception[];
  recommendations: ReportRecommendation[];
  retest_note: string;
  rescue_warning: string | null;
  review_notice?: string | null;
}

export type SkillTestStatus = 'active' | 'completed' | 'abandoned';

export interface SkillTestProgress {
  answered: number;
  total: number;
}

export interface SkillTest {
  id: string;
  skill_id: string;
  skill_name: string;
  grounded: boolean;
  proof_label: 'Defended' | 'topic check' | string;
  status: SkillTestStatus;
  concepts: ConceptSpec[];
  turns: Turn[];
  current_index: number;
  current_question: Question | null;
  progress: SkillTestProgress;
  report: Report | null;
  warning?: string | null;
  created_at: string;
  updated_at: string;
}

export interface SkillTestSummary {
  id: string;
  skill_id: string;
  skill_name?: string;
  status: SkillTestStatus;
  grounded?: boolean;
  proof_label?: string;
  weighted_score?: number | null;
  score?: number | null;
  current_index?: number;
  progress?: SkillTestProgress;
  answered?: number;
  total?: number;
  report?: Report | null;
  created_at: string;
  updated_at?: string;
}

export interface SkillTestListResponse {
  active: SkillTest | null;
  history: SkillTestSummary[];
}

export function listSkillTests(skillId?: string): Promise<SkillTestListResponse> {
  const path = skillId
    ? `/api/skill-tests?skill_id=${encodeURIComponent(skillId)}`
    : '/api/skill-tests';
  return requestJson<SkillTestListResponse>(path);
}

export function startSkillTest(skillId: string, forceNew = false): Promise<Job> {
  return requestJson<Job>('/api/skill-tests', {
    method: 'POST',
    body: JSON.stringify({
      skill_id: skillId,
      force_new: forceNew,
    }),
  });
}

export function getSkillTest(testId: string): Promise<SkillTest> {
  return requestJson<SkillTest>(`/api/skill-tests/${encodeURIComponent(testId)}`);
}

export function submitSkillTestAnswer(
  testId: string,
  turnIndex: number,
  answer: string,
): Promise<Job> {
  return requestJson<Job>(`/api/skill-tests/${encodeURIComponent(testId)}/answer`, {
    method: 'POST',
    body: JSON.stringify({
      turn_index: turnIndex,
      answer,
    }),
  });
}

export function abandonSkillTest(testId: string): Promise<void> {
  return requestJson<void>(`/api/skill-tests/${encodeURIComponent(testId)}`, {
    method: 'DELETE',
  });
}

export function isConflictError(err: unknown): err is ApiError {
  return err instanceof ApiError && err.status === 409;
}

export function extractTestIdFromJob(job: Job): string | null {
  const res = job.result;
  if (!res || typeof res !== 'object') return null;
  const candidate = res.test_id;
  return typeof candidate === 'string' && candidate.trim() ? candidate.trim() : null;
}

export function extractAnswerJobDone(job: Job): boolean {
  const res = job.result;
  if (!res || typeof res !== 'object') return false;
  return Boolean(res.done);
}

export function getSkillTestTotal(
  test: Pick<SkillTest, 'turns' | 'progress'>,
): number {
  const fromProgress = test.progress?.total;
  if (typeof fromProgress === 'number' && fromProgress > 0) {
    return fromProgress;
  }
  return Math.max(20, test.turns?.length ?? 0);
}

export function getSkillTestQuestionNumber(
  test: Pick<SkillTest, 'turns' | 'current_index' | 'progress' | 'current_question'> & {
    status?: SkillTestStatus;
  },
): number {
  const total = getSkillTestTotal(test);
  const clamp = (n: number) => Math.min(total, Math.max(1, n));

  if (typeof test.current_question?.index === 'number') {
    return clamp(test.current_question.index + 1);
  }

  if (typeof test.current_index === 'number') {
    const currentTurn = test.turns?.[test.current_index];
    const hasUngradedCurrentTurn = currentTurn != null && currentTurn.verdict === null;
    if (
      hasUngradedCurrentTurn ||
      (test.status === 'active' && test.current_index >= 0 && test.current_index < total)
    ) {
      return clamp(test.current_index + 1);
    }
  }

  if (typeof test.progress?.answered === 'number') {
    return clamp(test.progress.answered + 1);
  }

  const gradedCount = (test.turns ?? []).filter((t) => t.verdict !== null).length;
  if (gradedCount > 0) {
    return clamp(gradedCount + 1);
  }

  return clamp((test.current_index ?? 0) + 1);
}

export function getSummaryQuestionNumber(summary: SkillTestSummary): number {
  const total = summary.progress?.total ?? summary.total ?? 20;
  const clamp = (n: number) => Math.min(total, Math.max(1, n));

  if (typeof summary.current_index === 'number') {
    return clamp(summary.current_index + 1);
  }
  const answered = summary.progress?.answered ?? summary.answered;
  if (typeof answered === 'number') {
    return clamp(answered + 1);
  }
  return 1;
}

export function getSummaryScore(summary: SkillTestSummary): number | null {
  if (typeof summary.weighted_score === 'number') return summary.weighted_score;
  if (typeof summary.score === 'number') return summary.score;
  if (typeof summary.report?.weighted_score === 'number') {
    return summary.report.weighted_score;
  }
  return null;
}

export function formatScore(score: number): string {
  const rounded = Math.round(score * 10) / 10;
  return Number.isInteger(rounded) ? `${rounded}%` : `${rounded.toFixed(1)}%`;
}

const QUESTION_TYPE_LABELS: Record<string, string> = {
  scenario: 'Scenario',
  diagnose_bug: 'Diagnose bug',
  explain_why: 'Explain why',
  compare: 'Compare',
  applied: 'Applied scenario',
  applied_scenario: 'Applied scenario',
  concept: 'Concept check',
  concept_check: 'Concept check',
  conceptual: 'Concept check',
  debugging: 'Debugging',
  debug: 'Debugging',
  tradeoff: 'Trade-off',
  trade_off: 'Trade-off',
  architecture: 'Architecture',
  design: 'System design',
  system_design: 'System design',
  code_review: 'Code review',
  edge_case: 'Edge case',
  diagnosis: 'Diagnosis',
  recall: 'Recall',
  synthesis: 'Synthesis',
};

export function formatQuestionType(qType: string | undefined | null): string {
  if (!qType) return 'Applied question';
  const normalized = qType.trim().toLowerCase().replace(/[\s-]+/g, '_');
  if (QUESTION_TYPE_LABELS[normalized]) {
    return QUESTION_TYPE_LABELS[normalized];
  }
  const words = normalized.replace(/_/g, ' ').trim();
  if (!words) return 'Applied question';
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function formatVerdictLabel(status: VerdictStatus): string {
  switch (status) {
    case 'correct':
      return 'Correct';
    case 'partial':
      return 'Partial credit';
    case 'wrong':
      return 'Needs work';
  }
}
