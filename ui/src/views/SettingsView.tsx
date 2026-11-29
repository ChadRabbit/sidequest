import type { ProviderConfig } from '../api/types';
import { TrailPattern } from '../components/brand/TrailPattern';
import { BrowserAccessPanel } from '../components/BrowserAccessPanel';
import { ProviderRolesPanel } from '../components/ProviderRolesPanel';
import { ThemeSwitch } from '../components/ThemeSwitch';
import { navigate } from '../lib/router';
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
  if (!canLeave) {
    return (
      <SetupView
        currentProvider={currentProvider}
        canLeave={false}
        onSaved={onProviderSaved}
      />
    );
  }

  const activeSection: 'provider' | 'sources' =
    section === 'sources' ? 'sources' : 'provider';

  return (
    <section aria-labelledby="settings-heading" className="min-h-screen bg-ground text-ink">
      {/* Compact Forest Pine title band */}
      <header className="relative overflow-hidden bg-field-pine px-5 py-6 text-on-pine lg:px-8">
        <TrailPattern
          variant="contours"
          tone="pine"
          className="pointer-events-none absolute right-0 bottom-0 h-[180px] w-[260px] opacity-80"
        />
        <div className="relative z-10 mx-auto flex max-w-[760px] flex-wrap items-center justify-between gap-4">
          <div className="space-y-1">
            <h1 id="settings-heading" className="type-h1 text-on-pine">
              Settings
            </h1>
            <p className="text-[14px] text-on-pine-muted">
              Appearance, local AI provider, and field watch sources.
            </p>
          </div>

          <button
            type="button"
            onClick={() => navigate('today')}
            className="min-h-[40px] cursor-pointer rounded-[var(--radius-md)] border border-[#BBD3C9] bg-transparent px-4 text-[14px] font-medium text-on-pine transition-colors hover:bg-field-pine-line"
          >
            Back to Today
          </button>
        </div>
      </header>

      <div className="mx-auto max-w-[760px] space-y-6 px-5 py-7 lg:px-8">
        {/* Appearance card with ThemeSwitch */}
        <div className="card-paper flex flex-wrap items-center justify-between gap-4 p-5">
          <div className="space-y-0.5">
            <h2 className="type-h3 text-ink">Appearance</h2>
            <p className="text-[14px] text-ink-muted">
              Choose system, light paper, or dark ink.
            </p>
          </div>
          <ThemeSwitch />
        </div>

        {/* Section Tabs */}
        <div
          role="tablist"
          aria-label="Settings sections"
          className="flex items-center gap-6 border-b border-border"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeSection === 'provider'}
            onClick={() => navigate('settings', 'provider')}
            className={`cursor-pointer border-b-2 pb-3 text-[15px] font-medium transition-colors ${
              activeSection === 'provider'
                ? 'border-accent text-ink'
                : 'border-transparent text-ink-muted hover:text-ink'
            }`}
          >
            AI provider
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeSection === 'sources'}
            onClick={() => navigate('settings', 'sources')}
            className={`cursor-pointer border-b-2 pb-3 text-[15px] font-medium transition-colors ${
              activeSection === 'sources'
                ? 'border-accent text-ink'
                : 'border-transparent text-ink-muted hover:text-ink'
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
          <div className="space-y-6 [&>section]:max-w-none">
            <SetupView
              currentProvider={currentProvider}
              canLeave={canLeave}
              onSaved={onProviderSaved}
              onCancel={() => navigate('today')}
            />
            <ProviderRolesPanel currentProvider={currentProvider} />
            <BrowserAccessPanel />
          </div>
        )}
      </div>
    </section>
  );
}
