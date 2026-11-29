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
import { Logo } from './components/brand/Logo';
import { BriefDrawer } from './components/BriefDrawer';
import { JobProgress } from './components/JobProgress';
import { navigate, useRoute } from './lib/router';
import { onThemeChange } from './lib/theme';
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

function NavIcon({ id }: { id: TabRoute }) {
  if (id === 'today') {
    return (
      <svg className="h-4 w-4 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
        <circle cx="8" cy="8" r="5.75" stroke="currentColor" strokeWidth="1.5" />
        <path d="M8 4.8L10.3 8L8 11.2L5.7 8L8 4.8Z" fill="currentColor" />
      </svg>
    );
  }
  if (id === 'plan') {
    return (
      <svg className="h-4 w-4 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
        <path
          d="M3.5 12.5H9.5A2.25 2.25 0 0 0 9.5 8H6.5A2.25 2.25 0 0 1 6.5 3.5H12.5"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
        />
        <circle cx="3.5" cy="12.5" r="1.5" fill="currentColor" />
        <path d="M12.5 1.8L14.2 3.5L12.5 5.2L10.8 3.5L12.5 1.8Z" fill="currentColor" />
      </svg>
    );
  }
  if (id === 'jobs') {
    return (
      <svg className="h-4 w-4 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
        <rect x="2.25" y="4.5" width="11.5" height="9" rx="1.75" stroke="currentColor" strokeWidth="1.5" />
        <path d="M5.75 4.5V3.25C5.75 2.56 6.31 2 7 2H9C9.69 2 10.25 2.56 10.25 3.25V4.5" stroke="currentColor" strokeWidth="1.5" />
        <line x1="2.5" y1="8.25" x2="13.5" y2="8.25" stroke="currentColor" strokeWidth="1.4" />
      </svg>
    );
  }
  return (
    <svg className="h-4 w-4 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <path
        d="M8 2L13 4.2V8.4C13 11.1 10.9 13.1 8 14C5.1 13.1 3 11.1 3 8.4V4.2L8 2Z"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <path
        d="M5.8 8.1L7.3 9.6L10.4 6.5"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function computeIsDarkTheme(): boolean {
  if (typeof document === 'undefined') return false;
  const attr = document.documentElement.getAttribute('data-theme');
  if (attr === 'dark') return true;
  if (attr === 'light') return false;
  return (
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-color-scheme: dark)').matches
  );
}

function useIsDarkTheme(): boolean {
  const [isDark, setIsDark] = useState<boolean>(computeIsDarkTheme);

  useEffect(() => {
    const sync = () => setIsDark(computeIsDarkTheme());
    sync();

    const unsubTheme = onThemeChange(sync);
    const mq =
      typeof window !== 'undefined' && typeof window.matchMedia === 'function'
        ? window.matchMedia('(prefers-color-scheme: dark)')
        : null;
    mq?.addEventListener('change', sync);

    const observer = new MutationObserver(sync);
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme'],
    });

    return () => {
      unsubTheme();
      mq?.removeEventListener('change', sync);
      observer.disconnect();
    };
  }, []);

  return isDark;
}

export default function App() {
  const { route, section } = useRoute();
  const isDark = useIsDarkTheme();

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
    <div className={`min-h-screen bg-ground text-ink ${showTabs ? 'lg:pl-[232px]' : ''}`}>
      {/* Desktop Left Rail (>= 1024px) */}
      {showTabs && (
        <aside
          aria-label="Workspace navigation"
          className="hidden lg:fixed lg:inset-y-0 lg:left-0 lg:z-30 lg:flex lg:w-[232px] lg:flex-col lg:justify-between lg:border-r lg:border-border lg:bg-surface lg:p-4"
        >
          <div className="flex flex-col gap-6">
            <div className="px-1 pt-1">
              <button
                type="button"
                onClick={() => navigate('today')}
                className="cursor-pointer rounded-[var(--radius-sm)] text-left"
                aria-label="Go to Today"
              >
                <Logo size={28} withWordmark tone="auto" />
              </button>
              <p className="mt-1.5 text-[12px] text-ink-muted">
                Local learning passport
              </p>
            </div>

            <nav
              aria-label="Primary"
              role="tablist"
              className="flex flex-col gap-1"
            >
              {TABS.map((item) => {
                const active = visibleScreen === item.id;
                const activeClass = isDark
                  ? 'rounded-r-[var(--radius-md)] rounded-l-none border-l-[3px] border-l-accent bg-surface-muted font-semibold text-ink'
                  : 'rounded-[var(--radius-md)] bg-field-pine font-semibold text-on-pine';
                return (
                  <button
                    key={item.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => navigate(item.id)}
                    className={`flex h-11 cursor-pointer items-center gap-2.5 px-3 text-left text-[15px] font-medium transition-colors duration-[180ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
                      active
                        ? activeClass
                        : 'rounded-[var(--radius-md)] text-ink-muted hover:bg-surface-muted hover:text-ink'
                    }`}
                  >
                    <NavIcon id={item.id} />
                    <span>{item.label}</span>
                  </button>
                );
              })}
            </nav>
          </div>

          <div className="flex flex-col gap-1 border-t border-border pt-3">
            {showUpdatesButton && (
              <button
                type="button"
                onClick={handleOpenUpdates}
                className={`flex h-11 cursor-pointer items-center justify-between gap-2 rounded-[var(--radius-md)] px-3 text-left text-[14px] font-medium transition-colors duration-[180ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
                  openUpdatesCount > 0
                    ? 'text-ink hover:bg-surface-muted'
                    : 'text-ink-muted hover:bg-surface-muted hover:text-ink'
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <svg className="h-4 w-4 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                    <path
                      d="M8 2.25C5.93 2.25 4.25 3.93 4.25 6V9.25L3 11H13L11.75 9.25V6C11.75 3.93 10.07 2.25 8 2.25Z"
                      stroke="currentColor"
                      strokeWidth="1.4"
                      strokeLinejoin="round"
                    />
                    <path d="M6.5 12.25C6.8 13.05 7.35 13.5 8 13.5C8.65 13.5 9.2 13.05 9.5 12.25" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
                  </svg>
                  <span>Updates</span>
                </span>
                {openUpdatesCount > 0 && (
                  <span className="inline-flex items-center gap-1.5">
                    <span
                      aria-hidden="true"
                      className="h-2 w-2 shrink-0 rounded-full bg-accent"
                    />
                    <span className="num-ui text-[12px] text-ink">
                      {openUpdatesCount}
                    </span>
                  </span>
                )}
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
                className={`flex min-h-[44px] cursor-pointer flex-col items-start justify-center px-3 py-1.5 text-left transition-colors duration-[180ms] ease-[cubic-bezier(0.22,1,0.36,1)] ${
                  visibleScreen === 'settings'
                    ? isDark
                      ? 'rounded-r-[var(--radius-md)] rounded-l-none border-l-[3px] border-l-accent bg-surface-muted text-ink'
                      : 'rounded-[var(--radius-md)] bg-field-pine text-on-pine'
                    : 'rounded-[var(--radius-md)] text-ink-muted hover:bg-surface-muted hover:text-ink'
                }`}
              >
                <span className="text-[14px] font-medium leading-tight">Settings</span>
                <span
                  className={`mt-0.5 max-w-full truncate text-[12px] leading-tight ${
                    visibleScreen === 'settings'
                      ? isDark
                        ? 'text-ink-muted'
                        : 'text-on-pine-muted'
                      : 'text-ink-muted'
                  }`}
                >
                  {providerSubtext}
                </span>
              </button>
            )}
          </div>
        </aside>
      )}

      {/* Mobile Sticky Top Header (< 1024px) */}
      {showTabs && (
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-border bg-surface px-4 lg:hidden">
          <button
            type="button"
            onClick={() => navigate('today')}
            className="cursor-pointer text-left"
            aria-label="Go to Today"
          >
            <Logo size={24} withWordmark tone="auto" />
          </button>

          <div className="flex items-center gap-1">
            {showUpdatesButton && (
              <button
                type="button"
                onClick={handleOpenUpdates}
                aria-label={
                  openUpdatesCount > 0 ? `Updates (${openUpdatesCount} new)` : 'Updates'
                }
                className="relative flex min-h-[44px] min-w-[44px] cursor-pointer items-center justify-center rounded-[var(--radius-md)] text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink"
              >
                <svg className="h-5 w-5" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                  <path
                    d="M8 2.25C5.93 2.25 4.25 3.93 4.25 6V9.25L3 11H13L11.75 9.25V6C11.75 3.93 10.07 2.25 8 2.25Z"
                    stroke="currentColor"
                    strokeWidth="1.5"
                    strokeLinejoin="round"
                  />
                  <path d="M6.5 12.25C6.8 13.05 7.35 13.5 8 13.5C8.65 13.5 9.2 13.05 9.5 12.25" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
                </svg>
                {openUpdatesCount > 0 && (
                  <span
                    aria-hidden="true"
                    className="absolute top-2.5 right-2.5 h-2 w-2 rounded-full bg-accent"
                  />
                )}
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
                className={`flex min-h-[44px] min-w-[44px] cursor-pointer items-center justify-center rounded-[var(--radius-md)] transition-colors ${
                  visibleScreen === 'settings'
                    ? isDark
                      ? 'bg-surface-muted text-ink border border-accent'
                      : 'bg-field-pine text-on-pine'
                    : 'text-ink-muted hover:bg-surface-muted hover:text-ink'
                }`}
              >
                <svg className="h-5 w-5" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                  <circle cx="8" cy="8" r="2.25" stroke="currentColor" strokeWidth="1.5" />
                  <path
                    d="M8 1.75V3.1M8 12.9V14.25M1.75 8H3.1M12.9 8H14.25M3.58 3.58L4.54 4.54M11.46 11.46L12.42 12.42M12.42 3.58L11.46 4.54M4.54 11.46L3.58 12.42"
                    stroke="currentColor"
                    strokeWidth="1.4"
                    strokeLinecap="round"
                  />
                </svg>
              </button>
            )}
          </div>
        </header>
      )}

      <main className={showTabs ? 'min-w-0 pb-[72px] lg:pb-0' : 'min-w-0'}>
        {loading && !appState ? (
          <div className="mx-auto max-w-[1080px] px-5 py-8 lg:px-8">
            <div className="card-paper p-6 text-[15px] text-ink-muted">
              Connecting to Sidequest...
            </div>
          </div>
        ) : error && !appState ? (
          <div className="mx-auto max-w-[1080px] px-5 py-8 lg:px-8">
            <Banner
              tone="error"
              action={
                <button
                  type="button"
                  onClick={() => void refreshAll()}
                  className="btn-secondary min-h-[36px] border-danger px-3 text-[13px] text-danger"
                >
                  Retry
                </button>
              }
            >
              <p className="font-semibold">Could not load Sidequest</p>
              <p className="mt-1 text-[14px]">
                {/authentication required/i.test(error)
                  ? 'This tab is not signed in. Open Sidequest with the link printed in your terminal (or run `uv run sidequest` again).'
                  : error}
              </p>
            </Banner>
          </div>
        ) : (
          <>
            {showGlobalJobBanner && activeJob && (
              <div className="mx-auto max-w-[1080px] px-5 pt-5 lg:px-8">
                <JobProgress
                  jobId={activeJob.id}
                  compact
                  onDone={handleGlobalJobDone}
                  onRetried={handleGlobalJobRetried}
                  onSwitchProvider={() => navigate('settings', 'provider')}
                />
              </div>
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

      {/* Mobile Sticky Bottom Nav (< 1024px) */}
      {showTabs && (
        <nav
          aria-label="Primary"
          role="tablist"
          className="fixed inset-x-0 bottom-0 z-30 grid h-[60px] grid-cols-4 border-t border-border bg-surface lg:hidden"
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
                className={`flex cursor-pointer flex-col items-center justify-center gap-0.5 border-t-2 text-[12px] font-medium transition-colors ${
                  active
                    ? 'border-accent bg-surface-muted font-semibold text-ink'
                    : 'border-transparent text-ink-muted hover:text-ink'
                }`}
              >
                <NavIcon id={item.id} />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>
      )}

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
