import { useCallback, useEffect, useState } from 'react';
import { getErrorMessage, getProviders, selectProvider } from '../api/client';
import type { ProbeResult, ProviderConfig, ProviderName } from '../api/types';
import { Tag } from '../components/Tag';

interface SetupViewProps {
  currentProvider: ProviderConfig | null;
  canCancel?: boolean;
  onComplete: () => void;
  onCancel?: () => void;
  onOpenSources?: () => void;
}

const ALL_PROVIDER_NAMES: ProviderName[] = [
  'claude_cli',
  'gemini_cli',
  'codex_cli',
  'agy',
  'anthropic',
  'openai_compat',
];

const HTTP_PROVIDERS = new Set<ProviderName>(['anthropic', 'openai_compat']);

interface ProviderMeta {
  label: string;
  summary: string;
  installHint: string;
  modelPlaceholder: string;
  defaultApiKeyEnv?: string;
  tosNote: string;
}

const PROVIDER_META: Record<ProviderName, ProviderMeta> = {
  claude_cli: {
    label: 'Claude Code',
    summary: 'Uses your local Claude Code CLI installation and subscription.',
    installHint: 'Install: npm install -g @anthropic-ai/claude-code, then run `claude` once to sign in.',
    modelPlaceholder: 'Optional, e.g. claude-sonnet-4-5',
    tosNote:
      'Runs official non-interactive CLI flags only, with tools disabled. Check your subscription automation terms for heavy batches.',
  },
  gemini_cli: {
    label: 'Gemini CLI',
    summary: 'Free with a Google account. Uses your local Gemini CLI installation.',
    installHint: 'Install: npm install -g @google/gemini-cli, then run `gemini` once to sign in with Google.',
    modelPlaceholder: 'Optional, e.g. gemini-2.5-pro',
    tosNote:
      'Runs official non-interactive CLI flags only, in plan/read-only mode with tools disabled.',
  },
  codex_cli: {
    label: 'Codex CLI',
    summary: 'Uses your local OpenAI Codex CLI installation and subscription.',
    installHint: 'Install: npm install -g @openai/codex, then run `codex` once to sign in.',
    modelPlaceholder: 'Optional, e.g. o4-mini or gpt-5',
    tosNote:
      'Runs `codex exec` in read-only sandbox mode with no local file writes or external tools.',
  },
  agy: {
    label: 'Antigravity',
    summary: 'Uses your local Antigravity (agy) CLI in isolated plan and sandbox mode.',
    installHint: 'Install Antigravity CLI (`agy`) and ensure it is on your PATH.',
    modelPlaceholder: 'Optional',
    tosNote:
      'Runs `agy` with `--mode plan --sandbox --disable-slash-commands` and passes prompts over stdin.',
  },
  anthropic: {
    label: 'Anthropic API key',
    summary: 'Calls the Anthropic Messages API directly over HTTP with your own key.',
    installHint: 'No CLI install needed. Export ANTHROPIC_API_KEY in your shell or SIDEQUEST_HOME/.env.',
    modelPlaceholder: 'Optional, defaults to claude-sonnet-5-5',
    defaultApiKeyEnv: 'ANTHROPIC_API_KEY',
    tosNote:
      'Direct HTTP calls have no tools. Your API key is read only from the environment variable name below and is never saved to disk.',
  },
  openai_compat: {
    label: 'OpenAI-compatible API / Ollama',
    summary: 'Connects to OpenAI, OpenRouter, Ollama, or LM Studio over HTTP.',
    installHint: 'For free local models, install Ollama (ollama.com) and run `ollama pull llama3.1:8b`, or set OPENAI_API_KEY.',
    modelPlaceholder: 'e.g. gpt-4o-mini or llama3.1:8b',
    defaultApiKeyEnv: 'OPENAI_API_KEY',
    tosNote:
      'Direct HTTP calls have no tools. API keys are read only from the environment variable name below and are never stored on disk.',
  },
};

function mergeAllProbes(apiProbes: ProbeResult[]): ProbeResult[] {
  const byName = new Map(apiProbes.map((p) => [p.name, p]));
  return ALL_PROVIDER_NAMES.map((name) => {
    const existing = byName.get(name);
    if (existing) return existing;
    const isHttp = HTTP_PROVIDERS.has(name);
    return {
      name,
      installed: isHttp,
      version: '',
      isolation_ok: isHttp,
      detail: isHttp ? '' : 'Not detected on PATH',
    };
  });
}

export function SetupView({
  currentProvider,
  canCancel = false,
  onComplete,
  onCancel,
  onOpenSources,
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
      const merged = mergeAllProbes(results);
      setProbes(merged);
      if (!currentProvider) {
        const ready = merged.find(
          (p) => !HTTP_PROVIDERS.has(p.name) && p.installed && p.isolation_ok,
        );
        if (ready) {
          setSelected(ready.name);
        } else {
          setSelected('openai_compat');
        }
      }
    } catch (err) {
      setLoadError(getErrorMessage(err));
      setProbes(mergeAllProbes([]));
    } finally {
      setLoading(false);
    }
  }, [currentProvider]);

  useEffect(() => {
    void loadProbes();
  }, [loadProbes]);

  const handleSelectProvider = (name: ProviderName) => {
    setSelected(name);
    if (name === 'anthropic' && !apiKeyEnv.trim()) {
      setApiKeyEnv('ANTHROPIC_API_KEY');
    }
  };

  const selectedProbe = probes.find((p) => p.name === selected);
  const isSelectedHttp = HTTP_PROVIDERS.has(selected);
  const selectedCliBlocked =
    !isSelectedHttp &&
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
      api_key_env:
        selected === 'openai_compat'
          ? apiKeyEnv.trim()
          : selected === 'anthropic'
            ? apiKeyEnv.trim() || 'ANTHROPIC_API_KEY'
            : '',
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

  const displayProbes = probes.length > 0 ? probes : mergeAllProbes([]);

  return (
    <section aria-labelledby="setup-heading" className="space-y-6">
      <header className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h1 id="setup-heading" className="text-2xl font-medium text-ink">
            Choose your AI provider
          </h1>
          <div className="flex flex-wrap items-center gap-2">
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
          <legend className="text-sm font-medium text-ink">Available providers</legend>

          {loading && probes.length === 0 ? (
            <div className="rounded-lg border border-line bg-surface p-5 text-sm text-ink-muted">
              Checking installed CLIs and isolation status...
            </div>
          ) : (
            <div className="space-y-3" role="radiogroup" aria-label="AI provider">
              {displayProbes.map((probe) => {
                const meta = PROVIDER_META[probe.name];
                const isSelected = selected === probe.name;
                const isHttp = HTTP_PROVIDERS.has(probe.name);
                const disabled = !isHttp && (!probe.installed || !probe.isolation_ok);

                return (
                  <label
                    key={probe.name}
                    className={`block cursor-pointer rounded-lg border p-4 transition-colors ${
                      isSelected
                        ? 'border-ink bg-surface'
                        : 'border-line bg-surface/70 hover:border-line-strong'
                    } ${disabled ? 'opacity-75' : ''}`}
                  >
                    <div className="flex items-start gap-3">
                      <input
                        type="radio"
                        name="provider"
                        value={probe.name}
                        checked={isSelected}
                        onChange={() => handleSelectProvider(probe.name)}
                        className="mt-1 h-4 w-4 accent-ink"
                      />
                      <div className="min-w-0 flex-1 space-y-1.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium text-ink">{meta.label}</span>
                          {probe.version && (
                            <span className="text-xs text-ink-faint">v{probe.version}</span>
                          )}
                          {isHttp ? (
                            <Tag tone="sky">HTTP API</Tag>
                          ) : (
                            <Tag tone={probe.installed ? 'sage' : 'stone'}>
                              {probe.installed ? 'Installed' : 'Not installed'}
                            </Tag>
                          )}
                          <Tag tone={probe.isolation_ok || isHttp ? 'sage' : 'amber'}>
                            {probe.isolation_ok || isHttp
                              ? 'Isolation passed'
                              : 'Isolation not verified'}
                          </Tag>
                        </div>

                        <p className="text-sm text-ink-muted">{meta.summary}</p>

                        <p className="text-xs text-ink-faint">{meta.installHint}</p>

                        {probe.detail && (
                          <p className="text-xs text-ink-muted">Status: {probe.detail}</p>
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
              Model{' '}
              <span className="font-normal text-ink-faint">
                {selected === 'openai_compat' ? '(recommended)' : '(optional)'}
              </span>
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
          )}

          {isSelectedHttp && (
            <div>
              <label htmlFor="provider-key-env" className="block text-sm font-medium text-ink">
                API key environment variable name{' '}
                <span className="font-normal text-ink-faint">
                  {selected === 'openai_compat' ? '(optional for Ollama)' : '(default ANTHROPIC_API_KEY)'}
                </span>
              </label>
              <input
                id="provider-key-env"
                type="text"
                value={apiKeyEnv}
                onChange={(e) => setApiKeyEnv(e.target.value)}
                placeholder={PROVIDER_META[selected].defaultApiKeyEnv ?? 'API_KEY'}
                className="mt-1.5 w-full rounded-md border border-line-strong bg-canvas px-3 py-2 text-sm text-ink placeholder:text-ink-faint"
              />
              <p className="mt-1 text-xs text-ink-faint">
                Enter the variable name only, never the secret key itself.
              </p>
            </div>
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

        <div className="flex flex-wrap items-center justify-between gap-3">
          {canCancel && onOpenSources ? (
            <button
              type="button"
              onClick={onOpenSources}
              className="rounded-md border border-line-strong bg-surface px-3.5 py-2 text-xs font-medium text-ink hover:bg-subtle"
            >
              Field watch sources →
            </button>
          ) : (
            <span />
          )}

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
