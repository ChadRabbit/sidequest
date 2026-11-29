import { useState } from 'react';
import { navigate } from '../lib/router';
import type { ProviderConfig } from '../api/types';
import { ProviderRolesPanel } from '../components/ProviderRolesPanel';
import { BrowserAccessPanel } from '../components/BrowserAccessPanel';
import { SetupView } from './SetupView';
import { SourcesView } from './SourcesView';

interface SettingsViewProps {
  section: string;
  currentProvider: ProviderConfig | null;
  canLeave: boolean;
  onProviderSaved: () => void;
}

type ThemeMode = 'system' | 'light' | 'dark';

function getInitialTheme(): ThemeMode {
  try {
    const saved = localStorage.getItem('sidequest-theme');
    if (saved === 'light' || saved === 'dark') return saved;
  } catch {
    // Graceful fallback
  }
  return 'system';
}

function applyTheme(mode: ThemeMode) {
  try {
    if (mode === 'system') {
      localStorage.removeItem('sidequest-theme');
      document.documentElement.removeAttribute('data-theme');
    } else {
      localStorage.setItem('sidequest-theme', mode);
      document.documentElement.setAttribute('data-theme', mode);
    }
  } catch {
    // Graceful fallback
  }
}

export function SettingsView({
  section,
  currentProvider,
  canLeave,
  onProviderSaved,
}: SettingsViewProps) {
  const activeSection: 'provider' | 'sources' =
    section === 'sources' ? 'sources' : 'provider';

  const [theme, setTheme] = useState<ThemeMode>(getInitialTheme);

  const handleThemeChange = (mode: ThemeMode) => {
    setTheme(mode);
    applyTheme(mode);
  };

  return (
    <section aria-labelledby="settings-heading" className="mx-auto max-w-[680px] space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <h1 id="settings-heading" className="font-serif text-[24px] leading-tight font-medium text-ink">
            {canLeave ? 'Settings' : 'Welcome to Sidequest'}
          </h1>
          {!canLeave && (
            <p className="text-[14px] text-ink-muted">
              First, pick the AI that will do the work. It runs on your machine and your own account.
            </p>
          )}
        </div>

        <div className="flex items-center gap-3">
          <div
            role="group"
            aria-label="Theme selection"
            className="flex items-center rounded-[8px] border border-line bg-raised p-0.5"
          >
            {(['system', 'light', 'dark'] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => handleThemeChange(mode)}
                className={`rounded-[6px] px-2.5 py-1 text-[12px] font-medium transition-colors ${
                  theme === mode
                    ? 'bg-surface text-ink font-semibold'
                    : 'text-ink-muted hover:text-ink'
                }`}
              >
                {mode === 'system' ? 'System' : mode === 'light' ? 'Light' : 'Dark'}
              </button>
            ))}
          </div>

          {canLeave && (
            <button
              type="button"
              onClick={() => navigate('today')}
              className="rounded-[8px] border border-line bg-surface px-3.5 py-1.5 text-[13px] font-medium text-ink hover:bg-raised transition-colors"
            >
              Back to Today
            </button>
          )}
        </div>
      </header>

      <div
        role="tablist"
        aria-label="Settings sections"
        className="flex items-center gap-6 border-b border-line"
      >
        <button
          type="button"
          role="tab"
          aria-selected={activeSection === 'provider'}
          onClick={() => navigate('settings', 'provider')}
          className={`pb-2.5 text-[14px] font-medium transition-colors ${
            activeSection === 'provider'
              ? 'border-b-2 border-accent text-ink'
              : 'border-b-2 border-transparent text-ink-muted hover:text-ink'
          }`}
        >
          AI provider
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={activeSection === 'sources'}
          onClick={() => navigate('settings', 'sources')}
          className={`pb-2.5 text-[14px] font-medium transition-colors ${
            activeSection === 'sources'
              ? 'border-b-2 border-accent text-ink'
              : 'border-b-2 border-transparent text-ink-muted hover:text-ink'
          }`}
        >
          Field watch sources
        </button>
      </div>

      {activeSection === 'sources' ? (
        <SourcesView
          onSwitchProvider={() => navigate('settings', 'provider')}
        />
      ) : (
        <div className="space-y-6">
          <SetupView
            currentProvider={currentProvider}
            canLeave={canLeave}
            onSaved={onProviderSaved}
            onCancel={canLeave ? () => navigate('today') : undefined}
          />
          <ProviderRolesPanel currentProvider={currentProvider} />
          {canLeave && <BrowserAccessPanel />}
        </div>
      )}
    </section>
  );
}
