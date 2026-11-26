import type { GapType, ProofStatus, ProposalImpact, Seniority } from '../api/types';

/** One place for user-facing wording. Views must use these instead of raw enum values. */
export const PROOF_LABEL: Record<ProofStatus, string> = {
  self_assessed: 'Self-assessed',
  self_check: 'Self-check',
  defended: 'Defended',
  artifact_backed: 'Artifact-backed',
};

export const PROOF_MEANING: Record<ProofStatus, string> = {
  self_assessed: 'Your own rating. Nothing checked yet.',
  self_check: 'You passed a check written from the topic, not from a source you read.',
  defended: 'You answered an applied question graded against a source you read.',
  artifact_backed: 'You built something that shows it.',
};

export const GAP_LABEL: Record<GapType, string> = {
  met: 'You have this',
  studyable: 'In your plan',
  unproven_claim: 'Claimed, not proven yet',
  gate: 'Hard requirement (license or years of experience)',
};

export const IMPACT_LABEL: Record<ProposalImpact, string> = {
  hard: 'Needs a fix',
  replaces: 'Swap a resource',
  integrates: 'Small addition',
  fyi: 'For your info',
};

export function formatDay(iso: string): string {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' });
}

export function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, '');
  } catch {
    return '';
  }
}

export const SENIORITY_LABEL: Record<Seniority, string> = {
  entry: 'Entry level',
  mid: 'Mid level',
  senior: 'Senior',
};
