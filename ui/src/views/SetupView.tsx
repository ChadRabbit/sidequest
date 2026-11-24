import { useCallback, useEffect, useState } from 'react';
import { getErrorMessage, getProviders, selectProvider } from '../api/client';
import type { ProbeResult, ProviderConfig, ProviderName } from '../api/types';
import { Tag } from '../components/Tag';

interface SetupViewProps {
  currentProvider: ProviderConfig | null;
  canCancel?: boolean;
  onComplete: () => void;
  onCancel?: () => void;
}

const PROVIDER_META: Record<
  ProviderName,
  { label: string; summary: string; modelPlaceholder: string; tosNote: string }
> = {
  claude_cli: {
    label: 'Claude CLI',
    summary: 'Uses your local Claude Code CLI installation and subscription.',
    modelPlaceholder: 'Optional, e.g. claude-sonnet-4-5',
    tosNote:
      'Runs official non-interactive CLI flags only. Check your subscription automation terms if you run heavy batches.',
  },
  gemini_cli: {
    label: 'Gemini CLI',
    summary: 'Uses your local Gemini CLI installation (works with a Google account).',
    modelPlaceholder: 'Optional, e.g. gemini-2.5-pro',
    tosNote:
      'Runs official non-interactive CLI flags only, in plan/read-only mode with tools disabled.',
  },
  openai_compat: {
    label: 'OpenAI-compatible API / Ollama',
    summary: 'Connects to OpenAI, OpenRouter, Ollama, or LM Studio over HTTP.',
    modelPlaceholder: 'e.g. gpt-4o-mini or llama3.1:8b',
    tosNote:
      'API keys are read only from the environment variable name you enter below and are never stored on disk.',
  },
};

export function SetupView({
  currentProvider,
  canCancel = false,
  onComplete,
  onCancel,
}: SetupViewProps) {
  const [probes, setProbes] = useState<ProbeResult[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [selected, setSelected] = useState<ProviderName>(
    currentProvider?.name ?? 'openai_compat',
  );
  const [model, setModel] = useState(currentProvider?.model ?? '');
  const [baseUrl, setBaseUrl] = useState(
    currentProvider?.base_url || 'http://127.0.0.1:11434/v1',
  );
  const [apiKeyEnv, setApiKeyEnv] = useState(currentProvider?.api_key_env ?? '');

  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const loadProbes = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const results = await getProviders();
      setProbes(results);
      if (!currentProvider) {
        const ready = results.find((p) => p.installed && p.isolation_ok);
        if (ready) {
          setSelected(ready.name);
        } else if (results.length > 0) {
          const fallback =
            results.find((p) => p.name === 'openai_compat') ?? results[0];
          setSelected(fallback.name);
        }
      }
    } catch (err) {
      setLoadError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [currentProvider]);

  useEffect(() => {
    void loadProbes();
  }, [loadProbes]);

  const selectedProbe = probes.find((p) => p.name === selected);
  const selectedCliBlocked =
    selected !== 'openai_compat' &&
    selectedProbe !== undefined &&
    (!selectedProbe.installed || !selectedProbe.isolation_ok);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaveError(null);

    if (selected === 'openai_compat' && !baseUrl.trim()) {
      setSaveError('Enter a base URL (for example http://127.0.0.1:11434/v1 for Ollama).');
      return;
    }

    const config: ProviderConfig = {
      name: selected,
      model: model.trim(),
      base_url: selected === 'openai_compat' ? baseUrl.trim() : '',
      api_key_env: selected === 'openai_compat' ? apiKeyEnv.trim() : '',
    };

    setSaving(true);
    try {
      await selectProvider(config);
      onComplete();
    } catch (err) {
      setSaveError(getErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <section aria-labelledby="setup-heading" className="space-y-6">
      <header className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h1 id="setup-heading" className="text-2xl font-medium text-ink">
            Choose your AI provider
          </h1>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void loadProbes()}
              disabled={loading}
              className="rounded-md border border-line-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-subtle disabled:opacity-50"
            >
              {loading ? 'Checking...' : 'Re-check'}
            </button>
            {canCancel && onCancel && (
              <button
                type="button"
                onClick={onCancel}
                className="rounded-md border border-line px-3 py-1.5 text-xs font-medium text-ink-muted hover:bg-subtle hover:text-ink"
              >
                Back
              </button>
            )}
          </div>
        </div>
        <p className="text-sm leading-relaxed text-ink-muted">
          Sidequest runs locally on your machine using your own AI subscription, API key, or local
          Ollama. Nothing is sent anywhere except the provider you choose below.
        </p>
      </header>

      <div className="rounded-lg border border-line bg-subtle/70 p-3.5 text-xs leading-relaxed text-ink-muted">
        <span className="font-medium text-ink">What “Isolation passed” means:</span> Before
        sending untrusted job postings or web pages to a CLI provider, Sidequest tests it in an
        empty temporary folder with all tools turned off so it cannot read your local files or run
        commands.
      </div>

      {loadError && (
        <div
          role="alert"
          className="rounded-lg border border-[#f2ccc9] bg-[#fbeae9] p-3.5 text-sm text-[#991b1b]"
        >
          {loadError}
        </div>
      )}

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-6">
        <fieldset className="space-y-3">
          <legend className="text-sm font-medium text-ink">Detected providers</legend>

          {loading && probes.length === 0 ? (
            <div className="rounded-lg border border-line bg-surface p-5 text-sm text-ink-muted">
              Checking installed CLIs and isolation status...
            </div>
          ) : (
            <div className="space-y-3" role="radiogroup" aria-label="AI provider">
              {(probes.length > 0
                ? probes
                : (['claude_cli', 'gemini_cli', 'openai_compat'] as ProviderName[]).map(
                    (name): ProbeResult => ({
                      name,
                      installed: name === 'openai_compat',
                      version: '',
                      isolation_ok: name === 'openai_compat',
                      detail: '',
                    }),
                  )
              ).map((probe) => {
                const meta = PROVIDER_META[probe.name];
                const isSelected = selected === probe.name;
                const isCli = probe.name !== 'openai_compat';
                const disabled = isCli && (!probe.installed || !probe.isolation_ok);

                return (
                  <label
                    key={probe.name}
                    className={`block cursor-pointer rounded-lg border p-4 transition-colors ${
                      isSelected
                        ? 'border-ink bg-surface'
                        : 'border-line bg-surface/70 hover:border-line-strong'
                    } ${disabled ? 'opacity-70' : ''}`}
                  >
                    <div className="flex items-start gap-3">
                      <input
                        type="radio"
                        name="provider"
                        value={probe.name}
                        checked={isSelected}
                        onChange={() => setSelected(probe.name)}
                        className="mt-1 h-4 w-4 accent-ink"
                      />
                      <div className="min-w-0 flex-1 space-y-1.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium text-ink">{meta.label}</span>
                          {probe.version && (
                            <span className="text-xs text-ink-faint">v{probe.version}</span>
                          )}
                          <Tag tone={probe.installed ? 'sage' : 'stone'}>
                            {probe.installed ? 'Installed' : 'Not installed'}
                          </Tag>
                          <Tag tone={probe.isolation_ok ? 'sage' : 'amber'}>
                            {probe.isolation_ok ? 'Isolation passed' : 'Isolation not verified'}
                          </Tag>
                        </div>

                        <p className="text-sm text-ink-muted">{meta.summary}</p>

                        {probe.detail && (
                          <p className="text-xs text-ink-faint">{probe.detail}</p>
                        )}

                        {disabled && (
                          <p className="text-xs text-[#854d0e]">
                            {!probe.installed
                              ? 'Install this CLI first, then click Re-check.'
                              : 'This CLI failed the isolation canary and cannot be used with untrusted job postings.'}
                          </p>
                        )}
                      </div>
                    </div>
                  </label>
                );
              })}
            </div>
          )}
        </fieldset>

        <div className="space-y-4 rounded-lg border border-line bg-surface p-4">
          <h2 className="text-base font-medium text-ink">Provider settings</h2>

          <div>
            <label htmlFor="provider-model" className="block text-sm font-medium text-ink">
              Model <span className="font-normal text-ink-faint">(optional)</span>
            </label>
            <input
              id="provider-model"
              type="text"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              placeholder={PROVIDER_META[selected].modelPlaceholder}
              className="mt-1.5 w-full rounded-md border border-line-strong bg-canvas px-3 py-2 text-sm text-ink placeholder:text-ink-faint"
            />
          </div>

          {selected === 'openai_compat' && (
            <>
              <div>
                <label htmlFor="provider-base-url" className="block text-sm font-medium text-ink">
                  Base URL
                </label>
                <input
                  id="provider-base-url"
                  type="url"
                  required
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  placeholder="http://127.0.0.1:11434/v1"
                  className="mt-1.5 w-full rounded-md border border-line-strong bg-canvas px-3 py-2 text-sm text-ink placeholder:text-ink-faint"
                />
                <p className="mt-1 text-xs text-ink-faint">
                  Examples: <code>http://127.0.0.1:11434/v1</code> (Ollama) or{' '}
                  <code>https://api.openai.com/v1</code>
                </p>
              </div>

              <div>
                <label htmlFor="provider-key-env" className="block text-sm font-medium text-ink">
                  API key environment variable name{' '}
                  <span className="font-normal text-ink-faint">(optional for Ollama)</span>
                </label>
                <input
                  id="provider-key-env"
                  type="text"
                  value={apiKeyEnv}
                  onChange={(e) => setApiKeyEnv(e.target.value)}
                  placeholder="OPENAI_API_KEY"
                  className="mt-1.5 w-full rounded-md border border-line-strong bg-canvas px-3 py-2 text-sm text-ink placeholder:text-ink-faint"
                />
                <p className="mt-1 text-xs text-ink-faint">
                  Enter the variable name only, never the secret key itself.
                </p>
              </div>
            </>
          )}

          <p className="text-xs leading-relaxed text-ink-faint">
            {PROVIDER_META[selected].tosNote}
          </p>
        </div>

        {saveError && (
          <div
            role="alert"
            className="rounded-lg border border-[#f2ccc9] bg-[#fbeae9] p-3.5 text-sm text-[#991b1b]"
          >
            {saveError}
          </div>
        )}

        <div className="flex items-center justify-end gap-3">
          <button
            type="submit"
            disabled={saving || selectedCliBlocked}
            className="rounded-md border border-ink bg-ink px-4 py-2 text-sm font-medium text-canvas hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
          >
            {saving ? 'Saving...' : 'Save provider and continue'}
          </button>
        </div>
      </form>
    </section>
  );
}
