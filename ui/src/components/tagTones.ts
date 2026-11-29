import type {
  ApplicationStatus,
  BlockStatus,
  GapType,
  Level,
  ModuleStatus,
  ProofStatus,
  ProposalImpact,
  WatchTier,
} from '../api/types';

export type TagTone = 'stone' | 'sage' | 'amber' | 'rose' | 'sky';

export function proofStatusTone(status: ProofStatus): TagTone {
  switch (status) {
    case 'defended':
      return 'sage';
    case 'artifact_backed':
      return 'sky';
    case 'self_check':
      return 'amber';
    case 'self_assessed':
    default:
      return 'stone';
  }
}

export function proofTierClasses(status: ProofStatus): string {
  switch (status) {
    case 'artifact_backed':
      return 'proof-tier-artifact-backed';
    case 'defended':
      return 'proof-tier-defended';
    case 'self_check':
      return 'proof-tier-self-check';
    case 'self_assessed':
    default:
      return 'proof-tier-self-assessed';
  }
}

export function levelTone(level: Level): TagTone {
  switch (level) {
    case 2:
      return 'sage';
    case 1:
      return 'sky';
    case 0:
    default:
      return 'stone';
  }
}

export function blockStatusTone(status: BlockStatus): TagTone {
  switch (status) {
    case 'passed':
      return 'sage';
    case 'in_progress':
      return 'sky';
    case 'deferred':
      return 'amber';
    case 'todo':
    default:
      return 'stone';
  }
}

export function moduleStatusTone(status: ModuleStatus): TagTone {
  switch (status) {
    case 'ready':
      return 'sage';
    case 'generating':
      return 'sky';
    case 'failed':
      return 'rose';
    case 'outline':
    default:
      return 'stone';
  }
}

export function gapTypeTone(gapType: GapType): TagTone {
  switch (gapType) {
    case 'met':
      return 'sage';
    case 'studyable':
      return 'sky';
    case 'unproven_claim':
      return 'amber';
    case 'gate':
      return 'rose';
    default:
      return 'stone';
  }
}

export function proposalImpactTone(impact: ProposalImpact): TagTone {
  switch (impact) {
    case 'hard':
      return 'rose';
    case 'replaces':
      return 'amber';
    case 'integrates':
      return 'sky';
    case 'fyi':
    default:
      return 'stone';
  }
}

export function sourceTierTone(tier: WatchTier): TagTone {
  return tier === 'official' ? 'sky' : 'stone';
}

export function applicationStatusTone(status: ApplicationStatus): TagTone {
  switch (status) {
    case 'offer':
      return 'sage';
    case 'screen':
    case 'interview':
      return 'sky';
    case 'applied':
      return 'amber';
    case 'rejected':
    case 'withdrawn':
      return 'rose';
    case 'saved':
    default:
      return 'stone';
  }
}
