import { useCallback, useEffect, useRef, useState } from 'react';
import {
  getErrorMessage,
  getHome,
  getState,
  getWatchBrief,
  runWatch,
} from './api/client';
import type {
  AppState,
  HomeSummary,
  Job,
  ProviderConfig,
  ProviderName,
  WeeklyBrief,
} from './api/types';
import { Banner } from './components/Banner';
import { BriefDrawer } from './components/BriefDrawer';
import { JobProgress } from './components/JobProgress';
import { navigate, useRoute } from './lib/router';
import { JobsView } from './views/JobsView';
import { SkillTestView } from './views/SkillTest';
import { OnboardingView } from './views/OnboardingView';
import { PlanView } from './views/PlanView';
import { SettingsView } from './views/SettingsView';
import { TodayView } from './views/TodayView';

type TabRoute = 'today' | 'plan' | 'jobs' | 'test';
type VisibleScreen = 'setup' | 'onboarding' | 'today' | 'plan' | 'jobs' | 'test' | 'settings';

const TABS: { id: TabRoute; label: string }[] = [
  { id: 'today', label: 'Today' },
  { id: 'plan', label: 'Plan' },
  { id: 'jobs', label: 'Jobs' },
  { id: 'test', label: 'Skill test' },
];

const FRIENDLY_PROVIDER_NAMES: Record<ProviderName, string> = {
  claude_cli: 'Claude Code',
  gemini_cli: 'Gemini CLI',
  codex_cli: 'Codex CLI',
  agy: 'Antigravity',
  anthropic: 'Anthropic API',
  openai_compat: 'Ollama / OpenAI',
};

function friendlyProviderFallback(provider: ProviderConfig | null | undefined): string {
  if (!provider) return 'Choose provider';
  if (provider.name === 'openai_compat' && provider.model.trim()) {
    return `Ollama · ${provider.model.trim()}`;
  }
  return FRIENDLY_PROVIDER_NAMES[provider.name] ?? 'Provider';
}

function isJobOwnedByScreen(job: Job, screen: VisibleScreen): boolean {
  if (screen === 'onboarding') {
    return job.kind === 'onboard' || job.kind === 'plan';
  }
  if (screen === 'today') {
    return job.kind === 'grade';
  }
  return false;
}

export default function App() {
  const { route, section } = useRoute();

  const [appState, setAppState] = useState<AppState | null>(null);
  const [home, setHome] = useState<HomeSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Updates drawer state
  const [updatesOpen, setUpdatesOpen] = useState(false);
  const [brief, setBrief] = useState<WeeklyBrief | null>(null);
  const [briefLoading, setBriefLoading] = useState(false);
  const [briefError, setBriefError] = useState<string | null>(null);

  const watchTriggeredRef = useRef(false);
  const prevActiveJobIdRef = useRef<string | null>(null);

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

  const refreshHome = useCallback(async () => {
    try {
      const summary = await getHome();
      setHome(summary);
    } catch {
      // Header subtext and updates count degrade gracefully if /api/home fails.
    }
  }, []);

  const refreshAll = useCallback(async () => {
    await Promise.all([refreshState(), refreshHome()]);
  }, [refreshState, refreshHome]);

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
    void refreshAll();
  }, [refreshAll]);

  const setupDone = Boolean(appState?.setup_done);
  const hasProfile = Boolean(appState?.has_profile);
  const hasPlan = Boolean(
    appState && appState.plan_version !== null && appState.plan_version > 0,
  );
  const needsOnboarding = setupDone && (!hasProfile || !hasPlan);

  // Poll getHome() when plan_version changes.
  useEffect(() => {
    if (!setupDone) return;
    void refreshHome();
  }, [setupDone, appState?.plan_version, refreshHome]);

  // Automatic field watch run on load (7-day cadence enforced server-side).
  // Never makes the Updates button loud unless open_updates > 0.
  useEffect(() => {
    if (!setupDone || !hasPlan || watchTriggeredRef.current) return;
    watchTriggeredRef.current = true;
    void runWatch(false).catch(() => {
      // Quietly ignore if watch route is unavailable or skipped.
    });
  }, [setupDone, hasPlan]);

  const activeJob =
    appState?.active_job &&
    (appState.active_job.status === 'queued' ||
      appState.active_job.status === 'running' ||
      appState.active_job.status === 'paused')
      ? appState.active_job
      : null;

  // When any active job finishes (whether owned by a view or global), poll getState & getHome.
  useEffect(() => {
    const prevId = prevActiveJobIdRef.current;
    const curId = activeJob?.id ?? null;
    prevActiveJobIdRef.current = curId;
    if (prevId && prevId !== curId) {
      void refreshHome();
    }
  }, [activeJob?.id, refreshHome]);

  useEffect(() => {
    if (!activeJob) return;
    const timer = window.setInterval(() => {
      void refreshState();
    }, 4000);
    return () => window.clearInterval(timer);
  }, [activeJob, refreshState]);

  const handleProviderSaved = useCallback(() => {
    if (!hasPlan) {
      navigate('start');
    } else {
      navigate('today');
    }
    void refreshAll();
  }, [hasPlan, refreshAll]);

  const handleOnboardingComplete = useCallback(() => {
    navigate('today');
    void refreshAll();
  }, [refreshAll]);

  const handleOpenUpdates = useCallback(() => {
    setUpdatesOpen(true);
    void refreshBrief();
    void refreshHome();
  }, [refreshBrief, refreshHome]);

  const handleGlobalJobDone = useCallback(
    (job: Job) => {
      void refreshAll();
      if (job.kind === 'watch' || job.kind === 'add_posting') {
        void refreshBrief();
      }
    },
    [refreshAll, refreshBrief],
  );

  const handleGlobalJobRetried = useCallback((newJob: Job) => {
    setAppState((prev) => (prev ? { ...prev, active_job: newJob } : prev));
  }, []);

  let visibleScreen: VisibleScreen = 'today';
  if (appState !== null && !setupDone) {
    visibleScreen = 'setup';
  } else if (route === 'settings') {
    visibleScreen = 'settings';
  } else if (needsOnboarding || route === 'start') {
    visibleScreen = 'onboarding';
  } else if (route === 'plan') {
    visibleScreen = 'plan';
  } else if (route === 'jobs') {
    visibleScreen = 'jobs';
  } else if (route === 'test') {
    visibleScreen = 'test';
  } else {
    visibleScreen = 'today';
  }

  const showTabs = setupDone && hasProfile && hasPlan && visibleScreen !== 'onboarding';
  const showUpdatesButton = setupDone && hasPlan;
  const openUpdatesCount = home?.open_updates ?? 0;
  const providerSubtext =
    home?.provider_label?.trim() || friendlyProviderFallback(appState?.provider);

  const showGlobalJobBanner =
    activeJob !== null &&
    activeJob.kind !== 'watch' &&
    visibleScreen !== 'setup' &&
    visibleScreen !== 'settings' &&
    !isJobOwnedByScreen(activeJob, visibleScreen);

  return (
    <div className={`min-h-screen bg-ground text-ink ${showTabs ? 'lg:pl-[220px]' : ''}`}>
      <header
        className={`sticky top-0 z-30 min-h-14 border-b border-line bg-ground lg:min-h-0 ${
          showTabs
            ? 'lg:fixed lg:inset-y-0 lg:left-0 lg:h-auto lg:w-[220px] lg:border-b-0 lg:border-r lg:border-line'
            : ''
        }`}
      >
        <div
          className={`flex h-full flex-wrap items-center justify-between gap-x-3 gap-y-1 px-4 py-2 lg:flex-nowrap lg:py-0 ${
            showTabs
              ? 'lg:flex-col lg:items-stretch lg:justify-between lg:px-4 lg:py-6'
              : 'mx-auto max-w-[1040px] lg:px-8'
          }`}
        >
          <div className="flex min-w-0 items-center gap-3 lg:flex-col lg:items-stretch lg:gap-6">
            {setupDone && hasPlan ? (
              <button
                type="button"
                onClick={() => navigate('today')}
                className="shrink-0 text-left font-serif text-[22px] font-medium tracking-tight text-ink lg:px-2"
              >
                Sidequest
              </button>
            ) : (
              <span className="shrink-0 font-serif text-[22px] font-medium tracking-tight text-ink lg:px-2">
                Sidequest
              </span>
            )}

            {showTabs && (
              <nav
                aria-label="Primary"
                role="tablist"
                className="flex items-center gap-1 lg:flex-col lg:items-stretch lg:gap-1"
              >
                {TABS.map((item) => {
                  const active = visibleScreen === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      onClick={() => navigate(item.id)}
                      className={`px-3 py-1.5 text-left text-[14px] transition-colors duration-[140ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
                        active
                          ? 'rule-active rounded-r-[8px] bg-surface text-ink font-medium'
                          : 'rounded-[8px] border-l-2 border-transparent text-ink-muted hover:bg-raised hover:text-ink'
                      }`}
                    >
                      {item.label}
                    </button>
                  );
                })}
              </nav>
            )}
          </div>

          {showTabs && (
            <div className="flex shrink-0 items-center gap-1.5 sm:gap-2 lg:flex-col lg:items-stretch lg:gap-1 lg:border-t lg:border-line lg:pt-4">
              {showUpdatesButton && (
                <button
                  type="button"
                  onClick={handleOpenUpdates}
                  className={`inline-flex items-center gap-2 rounded-[8px] px-3 py-1.5 text-left text-[13px] font-medium transition-colors duration-[140ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
                    openUpdatesCount > 0
                      ? 'text-ink hover:bg-raised'
                      : 'text-ink-muted hover:bg-raised hover:text-ink'
                  }`}
                >
                  {openUpdatesCount > 0 && (
                    <span
                      aria-hidden="true"
                      className="h-1.5 w-1.5 shrink-0 rounded-full bg-accent"
                    />
                  )}
                  <span className="tabular whitespace-nowrap">
                    {openUpdatesCount > 0
                      ? `${openUpdatesCount} ${openUpdatesCount === 1 ? 'update' : 'updates'}`
                      : 'Updates'}
                  </span>
                </button>
              )}

              {setupDone && (
                <button
                  type="button"
                  onClick={() =>
                    visibleScreen === 'settings' && hasPlan
                      ? navigate('today')
                      : navigate('settings', 'provider')
                  }
                  aria-label={`Settings (${providerSubtext})`}
                  className={`flex flex-col items-start px-3 py-1.5 text-left transition-colors duration-[140ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
                    visibleScreen === 'settings'
                      ? 'rule-active rounded-r-[8px] bg-surface text-ink font-medium'
                      : 'rounded-[8px] border-l-2 border-transparent text-ink-muted hover:bg-raised hover:text-ink'
                  }`}
                >
                  <span className="text-[13px] font-medium leading-tight">Settings</span>
                  <span className="hidden max-w-[140px] truncate text-[11px] leading-tight text-ink-muted sm:block lg:max-w-full">
                    {providerSubtext}
                  </span>
                </button>
              )}
            </div>
          )}
        </div>
      </header>

      <main className="mx-auto max-w-[1040px] space-y-8 px-6 py-8 lg:px-8">
        {loading && !appState ? (
          <div className="rounded-[12px] border border-line bg-surface p-6 text-[14px] text-ink-muted">
            Connecting to Sidequest...
          </div>
        ) : error && !appState ? (
          <Banner
            tone="error"
            action={
              <button
                type="button"
                onClick={() => void refreshAll()}
                className="rounded-[8px] border border-danger bg-surface px-3 py-1.5 text-[12px] font-medium text-danger hover:bg-danger-soft"
              >
                Retry
              </button>
            }
          >
            <p className="font-medium text-danger">Could not load Sidequest</p>
            <p className="mt-1 text-[13px] text-ink-secondary">
              {/authentication required/i.test(error)
                ? 'This tab is not signed in. Open Sidequest with the link printed in your terminal (or run `uv run sidequest` again).'
                : error}
            </p>
          </Banner>
        ) : (
          <>
            {showGlobalJobBanner && activeJob && (
              <JobProgress
                jobId={activeJob.id}
                compact
                onDone={handleGlobalJobDone}
                onRetried={handleGlobalJobRetried}
                onSwitchProvider={() => navigate('settings', 'provider')}
              />
            )}

            {visibleScreen === 'setup' ? (
              <SettingsView
                section="provider"
                currentProvider={null}
                canLeave={false}
                onProviderSaved={handleProviderSaved}
              />
            ) : visibleScreen === 'settings' ? (
              <SettingsView
                section={section || 'provider'}
                currentProvider={appState?.provider ?? null}
                canLeave={hasPlan}
                onProviderSaved={handleProviderSaved}
              />
            ) : visibleScreen === 'onboarding' ? (
              <OnboardingView
                initialStep={hasProfile && !hasPlan ? 2 : 1}
                activeJob={activeJob}
                onComplete={handleOnboardingComplete}
                onSwitchProvider={() => navigate('settings', 'provider')}
              />
            ) : visibleScreen === 'plan' ? (
              <PlanView
                planVersion={appState?.plan_version ?? null}
                onSwitchProvider={() => navigate('settings', 'provider')}
              />
            ) : visibleScreen === 'test' ? (
              <SkillTestView
                planVersion={appState?.plan_version ?? null}
                initialSkillId={section || undefined}
                onSwitchProvider={() => navigate('settings', 'provider')}
              />
            ) : visibleScreen === 'jobs' ? (
              <JobsView
                planVersion={appState?.plan_version ?? null}
                onOpenUpdates={handleOpenUpdates}
                onSwitchProvider={() => navigate('settings', 'provider')}
              />
            ) : (
              <TodayView
                activeJob={activeJob}
                planVersion={appState?.plan_version ?? null}
                onOpenUpdates={handleOpenUpdates}
                onSwitchProvider={() => navigate('settings', 'provider')}
              />
            )}
          </>
        )}
      </main>

      <BriefDrawer
        open={updatesOpen}
        brief={brief}
        nextBoundary={home?.week?.next_boundary ?? null}
        loading={briefLoading}
        error={briefError}
        onClose={() => setUpdatesOpen(false)}
        onRefresh={refreshBrief}
        onPlanChanged={() => void refreshAll()}
        onOpenSources={() => navigate('settings', 'sources')}
        onSwitchProvider={() => {
          setUpdatesOpen(false);
          navigate('settings', 'provider');
        }}
      />
    </div>
  );
}
