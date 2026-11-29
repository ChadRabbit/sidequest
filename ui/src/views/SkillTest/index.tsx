import { useCallback, useState } from 'react';
import type { SkillTest } from '../../api/skillTest';
import { Lobby } from './Lobby';
import { Report } from './Report';
import { Runner } from './Runner';

export interface SkillTestViewProps {
  planVersion: number | null;
  onSwitchProvider: () => void;
  initialSkillId?: string;
}

type ScreenState =
  | { kind: 'lobby'; preselectSkillId?: string }
  | { kind: 'runner'; test: SkillTest }
  | { kind: 'report'; test: SkillTest };

export function SkillTestView({
  planVersion,
  onSwitchProvider,
  initialSkillId,
}: SkillTestViewProps) {
  const [screen, setScreen] = useState<ScreenState>(() => ({
    kind: 'lobby',
    preselectSkillId: initialSkillId,
  }));

  const handleOpenRunner = useCallback((test: SkillTest) => {
    if (test.status === 'completed' && test.report) {
      setScreen({ kind: 'report', test });
    } else {
      setScreen({ kind: 'runner', test });
    }
  }, []);

  const handleOpenReport = useCallback((test: SkillTest) => {
    setScreen({ kind: 'report', test });
  }, []);

  const handleBackToLobby = useCallback(() => {
    setScreen({ kind: 'lobby' });
  }, []);

  const handleRetake = useCallback((skillId: string) => {
    setScreen({ kind: 'lobby', preselectSkillId: skillId });
  }, []);

  if (screen.kind === 'runner') {
    return (
      <Runner
        initialTest={screen.test}
        onSaveAndExit={handleBackToLobby}
        onAbandoned={handleBackToLobby}
        onCompleted={handleOpenReport}
        onSwitchProvider={onSwitchProvider}
      />
    );
  }

  if (screen.kind === 'report') {
    return (
      <Report
        test={screen.test}
        onBackToLobby={handleBackToLobby}
        onRetake={handleRetake}
      />
    );
  }

  return (
    <Lobby
      planVersion={planVersion}
      initialSkillId={screen.preselectSkillId}
      onSwitchProvider={onSwitchProvider}
      onOpenRunner={handleOpenRunner}
      onOpenReport={handleOpenReport}
    />
  );
}
