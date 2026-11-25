import { useCallback, useEffect, useRef, useState } from 'react';
import { getErrorMessage, getState, getWatchBrief, runWatch } from './api/client';
import type { AppState, WeeklyBrief } from './api/types';
import { BriefDrawer } from './components/BriefDrawer';
import { JobProgress } from './components/JobProgress';
import { JobsView } from './views/JobsView';
import { OnboardingView } from './views/OnboardingView';
import { PlanView } from './views/PlanView';
import { ProofView } from './views/ProofView';
import { SetupView } from './views/SetupView';
import { SourcesView } from './views/SourcesView';
import { TodayView } from './views/TodayView';

type TabId = 'today' | 'plan' | 'proof' | 'jobs';
type ScreenOverride = 'none' | 'setup' | 'onboarding' | 'sources';

const TABS: { id: TabId; label: string }[] = [
  { id: 'today', label: 'Today' },
  { id: 'plan', label: 'Plan' },
  { id: 'proof', label: 'Proof' },
  { id: 'jobs', label: 'Jobs' },
];

export default function App() {
  const [appState, setAppState] = useState<AppState | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<TabId>('today');
  const [override, setOverride] = useState<ScreenOverride>('none');

  // Weekly brief drawer state
  const [briefOpen, setBriefOpen] = useState(false);
  const [brief, setBrief] = useState<WeeklyBrief | null>(null);
  const [briefLoading, setBriefLoading] = useState(false);
  const [briefError, setBriefError] = useState<string | null>(null);
  const watchTriggeredRef = useRef(false);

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

  const refreshBrief = useCallback(async () => {
    setBriefLoading(true);
    setBriefError(null);
    try {
      const latest = await getWatchBrief();
      setBrief(latest);
    } catch (err) {
      setBriefError(getErrorMessage(err));
    } finally {
      setBriefLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshState();
  }, [refreshState]);

  const hasPlan = Boolean(appState && appState.plan_version !== null && appState.plan_version > 0);

  // On app load, call POST /api/watch/run once (no force; 7-day cadence applies) and load latest brief
  useEffect(() => {
    if (!appState?.setup_done || !hasPlan || watchTriggeredRef.current) return;
    watchTriggeredRef.current = true;
    void runWatch(false).catch(() => {
      // Quietly ignore if watch route is unavailable or skipped
    });
    void refreshBrief();
  }, [appState?.setup_done, hasPlan, refreshBrief]);

  const handleSetupComplete = useCallback(() => {
    setOverride('none');
    void refreshState();
  }, [refreshState]);

  const handleOnboardingComplete = useCallback(() => {
    setOverride('none');
    setTab('today');
    void refreshState();
  }, [refreshState]);

  const handleOpenBrief = () => {
    setBriefOpen(true);
    void refreshBrief();
  };

  const showingSetup = override === 'setup' || (appState !== null && !appState.setup_done);
  const showingOnboarding =
    !showingSetup &&
    (override === 'onboarding' || (appState !== null && !appState.has_profile));
  const showingSources = !showingSetup && !showingOnboarding && override === 'sources';

  const activeJob =
    appState?.active_job &&
    (appState.active_job.status === 'queued' ||
      appState.active_job.status === 'running' ||
      appState.active_job.status === 'paused')
      ? appState.active_job
      : null;

  const openBriefItemsCount = (brief?.items ?? []).filter((it) => it.status === 'open').length;

  return (
    <div className="min-h-screen bg-canvas text-ink">
      <header className="border-b border-line bg-canvas/95">
        <div className="mx-auto flex max-w-2xl flex-wrap items-center justify-between gap-2.5 px-4 py-3.5">
          <div className="flex flex-wrap items-center gap-3">
            <span className="font-serif text-xl font-medium tracking-tight text-ink">
              Sidequest
            </span>

            {appState?.setup_done && appState.has_profile && !showingSetup && !showingOnboarding && (
              <nav aria-label="Primary" className="flex items-center gap-0.5" role="tablist">
                {TABS.map((item) => {
                  const active = !showingSources && tab === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      onClick={() => {
                        setOverride('none');
                        setTab(item.id);
                      }}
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

          <div className="flex flex-wrap items-center gap-2">
            {appState?.setup_done &&
              hasPlan &&
              !showingSetup &&
              !showingOnboarding && (
                <button
                  type="button"
                  onClick={handleOpenBrief}
                  className="inline-flex items-center gap-1.5 rounded-full border border-line bg-surface px-2.5 py-1 text-xs font-medium text-ink-muted hover:border-line-strong hover:text-ink"
                >
                  {openBriefItemsCount > 0 && (
                    <span
                      aria-hidden="true"
                      className="h-1.5 w-1.5 rounded-full bg-[#1f5e3b]"
                    />
                  )}
                  <span>
                    {openBriefItemsCount > 0 || brief ? 'Weekly brief ready' : 'Weekly brief'}
                  </span>
                </button>
              )}

            {appState?.setup_done && (
              <button
                type="button"
                onClick={() => setOverride(showingSetup ? 'none' : 'setup')}
                aria-label="Provider and settings"
                className="rounded-md border border-line bg-surface px-2.5 py-1 text-xs font-medium text-ink-muted hover:border-line-strong hover:text-ink"
              >
                {appState.provider?.name
                  ? appState.provider.name.replace('_', ' ')
                  : 'Provider'}
              </button>
            )}
          </div>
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
                onOpenSources={
                  appState?.setup_done && hasPlan ? () => setOverride('sources') : undefined
                }
              />
            ) : showingOnboarding ? (
              <OnboardingView
                initialStep={appState?.has_profile && !hasPlan ? 2 : 1}
                onComplete={handleOnboardingComplete}
                onSwitchProvider={() => setOverride('setup')}
              />
            ) : showingSources ? (
              <SourcesView
                onBack={() => setOverride('none')}
                onSwitchProvider={() => setOverride('setup')}
              />
            ) : tab === 'today' ? (
              <TodayView
                activeJob={activeJob}
                planVersion={hasPlan ? appState?.plan_version ?? null : null}
                onOpenUpdates={handleOpenBrief}
                onSwitchProvider={() => setOverride('setup')}
              />
            ) : tab === 'plan' ? (
              <PlanView
                planVersion={appState?.plan_version ?? null}
                onSwitchProvider={() => setOverride('setup')}
              />
            ) : tab === 'proof' ? (
              <ProofView onSwitchProvider={() => setOverride('setup')} />
            ) : (
              <JobsView
                planVersion={appState?.plan_version ?? null}
                onOpenUpdates={handleOpenBrief}
                onSwitchProvider={() => setOverride('setup')}
              />
            )}
          </>
        )}
      </main>

      <BriefDrawer
        open={briefOpen}
        brief={brief}
        loading={briefLoading}
        error={briefError}
        onClose={() => setBriefOpen(false)}
        onRefresh={refreshBrief}
        onPlanChanged={() => void refreshState()}
        onOpenSources={() => setOverride('sources')}
        onSwitchProvider={() => {
          setBriefOpen(false);
          setOverride('setup');
        }}
      />
    </div>
  );
}
