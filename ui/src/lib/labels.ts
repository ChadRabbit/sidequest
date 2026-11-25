import type { GapType, ProofStatus, ProposalImpact } from '../api/types';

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
  gate: 'Must obtain (certificate/license)',
};

export const IMPACT_LABEL: Record<ProposalImpact, string> = {
  hard: 'Needs a fix',
  replaces: 'Swap a resource',
  integrates: 'Small addition',
  fyi: 'For your info',
};

export function formatMinutes(min: number): string {
  if (!Number.isFinite(min) || min <= 0) return '0 min';
  if (min < 60) return `${Math.round(min)} min`;
  const h = Math.floor(min / 60);
  const m = Math.round(min % 60);
  return m ? `${h} h ${m} min` : `${h} h`;
}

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
