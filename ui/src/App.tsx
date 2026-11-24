import { useCallback, useEffect, useState } from 'react';
import { getErrorMessage, getState } from './api/client';
import type { AppState } from './api/types';
import { JobProgress } from './components/JobProgress';
import { OnboardingView } from './views/OnboardingView';
import { PlanView } from './views/PlanView';
import { ProofView } from './views/ProofView';
import { SetupView } from './views/SetupView';
import { TodayView } from './views/TodayView';

type TabId = 'today' | 'plan' | 'proof';
type ScreenOverride = 'none' | 'setup' | 'onboarding';

const TABS: { id: TabId; label: string }[] = [
  { id: 'today', label: 'Today' },
  { id: 'plan', label: 'Plan' },
  { id: 'proof', label: 'Proof' },
];

export default function App() {
  const [appState, setAppState] = useState<AppState | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<TabId>('today');
  const [override, setOverride] = useState<ScreenOverride>('none');

  const refreshState = useCallback(async () => {
    setError(null);
    try {
      const next = await getState();
      setAppState(next);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshState();
  }, [refreshState]);

  const handleSetupComplete = useCallback(() => {
    setOverride('none');
    void refreshState();
  }, [refreshState]);

  const handleOnboardingComplete = useCallback(() => {
    setOverride('none');
    setTab('today');
    void refreshState();
  }, [refreshState]);

  const showingSetup = override === 'setup' || (appState !== null && !appState.setup_done);
  const showingOnboarding =
    !showingSetup &&
    (override === 'onboarding' || (appState !== null && !appState.has_profile));

  const hasPlan = Boolean(appState && appState.plan_version !== null && appState.plan_version > 0);
  const activeJob =
    appState?.active_job &&
    (appState.active_job.status === 'queued' ||
      appState.active_job.status === 'running' ||
      appState.active_job.status === 'paused')
      ? appState.active_job
      : null;

  return (
    <div className="min-h-screen bg-canvas text-ink">
      <header className="border-b border-line bg-canvas/95">
        <div className="mx-auto flex max-w-2xl flex-wrap items-center justify-between gap-3 px-4 py-3.5">
          <div className="flex items-center gap-4">
            <span className="font-serif text-xl font-medium tracking-tight text-ink">
              Sidequest
            </span>

            {appState?.setup_done && appState.has_profile && !showingSetup && !showingOnboarding && (
              <nav aria-label="Primary" className="flex items-center gap-1" role="tablist">
                {TABS.map((item) => {
                  const active = tab === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      onClick={() => setTab(item.id)}
                      className={`rounded-md px-2.5 py-1 text-sm font-medium transition-colors ${
                        active
                          ? 'bg-subtle text-ink'
                          : 'text-ink-muted hover:bg-subtle/60 hover:text-ink'
                      }`}
                    >
                      {item.label}
                    </button>
                  );
                })}
              </nav>
            )}
          </div>

          {appState?.setup_done && (
            <button
              type="button"
              onClick={() => setOverride(showingSetup ? 'none' : 'setup')}
              aria-label="Provider settings"
              className="rounded-md border border-line bg-surface px-2.5 py-1 text-xs font-medium text-ink-muted hover:border-line-strong hover:text-ink"
            >
              {appState.provider?.name
                ? appState.provider.name.replace('_', ' ')
                : 'Provider'}
            </button>
          )}
        </div>
      </header>

      <main className="mx-auto max-w-2xl space-y-6 px-4 py-7">
        {loading && !appState ? (
          <div className="rounded-lg border border-line bg-surface p-6 text-sm text-ink-muted">
            Connecting to Sidequest...
          </div>
        ) : error && !appState ? (
          <div
            role="alert"
            className="space-y-3 rounded-lg border border-[#f2ccc9] bg-[#fbeae9] p-5 text-sm text-[#991b1b]"
          >
            <p className="font-medium">Could not load Sidequest</p>
            <p>{error}</p>
            <button
              type="button"
              onClick={() => void refreshState()}
              className="rounded-md border border-[#991b1b] bg-surface px-3 py-1.5 text-xs font-medium text-[#991b1b] hover:bg-canvas"
            >
              Retry
            </button>
          </div>
        ) : (
          <>
            {activeJob && !showingSetup && !showingOnboarding && (
              <JobProgress
                jobId={activeJob.id}
                onDone={() => void refreshState()}
                onSwitchProvider={() => setOverride('setup')}
              />
            )}

            {showingSetup ? (
              <SetupView
                currentProvider={appState?.provider ?? null}
                canCancel={Boolean(appState?.setup_done)}
                onComplete={handleSetupComplete}
                onCancel={() => setOverride('none')}
              />
            ) : showingOnboarding ? (
              <OnboardingView
                initialStep={appState?.has_profile && !hasPlan ? 2 : 1}
                onComplete={handleOnboardingComplete}
                onSwitchProvider={() => setOverride('setup')}
              />
            ) : tab === 'today' ? (
              <TodayView
                hasPlan={hasPlan}
                onStartOnboarding={() => setOverride('onboarding')}
                onGoToPlan={() => setTab('plan')}
                onSwitchProvider={() => setOverride('setup')}
              />
            ) : tab === 'plan' ? (
              <PlanView
                onStartOnboarding={() => setOverride('onboarding')}
                onSwitchProvider={() => setOverride('setup')}
              />
            ) : (
              <ProofView />
            )}
          </>
        )}
      </main>
    </div>
  );
}
