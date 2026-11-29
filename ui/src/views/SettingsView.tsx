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

export function SettingsView({
  section,
  currentProvider,
  canLeave,
  onProviderSaved,
}: SettingsViewProps) {
  const activeSection: 'provider' | 'sources' =
    section === 'sources' ? 'sources' : 'provider';

  return (
    <section aria-labelledby="settings-heading" className="mx-auto max-w-3xl space-y-6">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-2">
          <h1 id="settings-heading" className="font-serif text-2xl font-medium text-ink">
            {canLeave ? 'Settings' : 'Welcome to Sidequest'}
          </h1>
          {!canLeave && (
            <p className="text-sm text-ink-muted">First, pick the AI that will do the work. It runs on your machine and your own account.</p>
          )}
          <div
            role="tablist"
            aria-label="Settings sections"
            className="inline-flex rounded-lg border border-line bg-subtle/70 p-0.5"
          >
            <button
              type="button"
              role="tab"
              aria-selected={activeSection === 'provider'}
              onClick={() => navigate('settings', 'provider')}
              className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                activeSection === 'provider'
                  ? 'bg-surface text-ink shadow-xs'
                  : 'text-ink-muted hover:text-ink'
              }`}
            >
              AI provider
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeSection === 'sources'}
              onClick={() => navigate('settings', 'sources')}
              className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                activeSection === 'sources'
                  ? 'bg-surface text-ink shadow-xs'
                  : 'text-ink-muted hover:text-ink'
              }`}
            >
              Field watch sources
            </button>
          </div>
        </div>

        {canLeave && (
          <button
            type="button"
            onClick={() => navigate('today')}
            className="rounded-md border border-line-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-subtle"
          >
            Back to Today
          </button>
        )}
      </header>

      {activeSection === 'sources' ? (
        <SourcesView
          onSwitchProvider={() => navigate('settings', 'provider')}
        />
      ) : (
        <>
          <SetupView
            currentProvider={currentProvider}
            canLeave={canLeave}
            onSaved={onProviderSaved}
            onCancel={canLeave ? () => navigate('today') : undefined}
          />
          <ProviderRolesPanel currentProvider={currentProvider} />
          {canLeave && <BrowserAccessPanel />}
        </>
      )}
    </section>
  );
}
