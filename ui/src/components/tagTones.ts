import type { BlockStatus, Level, ModuleStatus, ProofStatus } from '../api/types';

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
