import { useCallback, useEffect, useState } from 'react';
import {
  getErrorMessage,
  getOllamaModels,
  getProviders,
  saveProviderKey,
  selectProvider,
} from '../api/client';
import type {
  ProbeResult,
  ProbeStatus,
  ProviderConfig,
  ProviderName,
} from '../api/types';
import { Banner } from '../components/Banner';
import { Tag } from '../components/Tag';
import type { TagTone } from '../components/tagTones';

interface SetupViewProps {
  currentProvider: ProviderConfig | null;
  canLeave: boolean;
  onSaved: () => void;
  onCancel?: () => void;
}

const ALL_PROVIDER_NAMES: ProviderName[] = [
  'claude_cli',
  'gemini_cli',
  'codex_cli',
  'agy',
  'anthropic',
  'openai_compat',
];

const API_KEY_PROVIDERS = new Set<ProviderName>(['anthropic', 'openai_compat']);
const DEFAULT_OLLAMA_URL = 'http://127.0.0.1:11434/v1';

interface ProviderFallbackMeta {
  label: string;
  hint: string;
  modelPlaceholder: string;
  defaultApiKeyEnv?: string;
}

const PROVIDER_META: Record<ProviderName, ProviderFallbackMeta> = {
  claude_cli: {
    label: 'Claude Code',
    hint: 'Uses your local Claude Code subscription.',
    modelPlaceholder: 'Optional, e.g. haiku or sonnet',
  },
  gemini_cli: {
    label: 'Gemini CLI',
    hint: 'Free with a Google account using the local Gemini CLI.',
    modelPlaceholder: 'Optional, e.g. gemini-2.5-pro',
  },
  codex_cli: {
    label: 'Codex CLI',
    hint: 'Uses your local OpenAI Codex CLI subscription.',
    modelPlaceholder: 'Optional, e.g. o4-mini or gpt-5',
  },
  agy: {
    label: 'Antigravity',
    hint: 'Uses your local Antigravity CLI.',
    modelPlaceholder: 'Optional',
  },
  anthropic: {
    label: 'Anthropic API',
    hint: 'Uses your own Anthropic API key over HTTPS.',
    modelPlaceholder: 'Optional, defaults to claude-sonnet-5-5',
    defaultApiKeyEnv: 'ANTHROPIC_API_KEY',
  },
  openai_compat: {
    label: 'Ollama / OpenAI-compatible',
    hint: 'Free local models via Ollama, or OpenAI/OpenRouter with an API key.',
    modelPlaceholder: 'e.g. qwen2.5:14b or gpt-4o-mini',
    defaultApiKeyEnv: 'OPENAI_API_KEY',
  },
};

const STATUS_BADGE: Record<ProbeStatus, { label: string; tone: TagTone }> = {
  ready: { label: 'Ready', tone: 'sage' },
  needs_setup: { label: 'Needs setup', tone: 'amber' },
  not_installed: { label: 'Not installed', tone: 'stone' },
  blocked: { label: 'Blocked for safety', tone: 'rose' },
};

function resolveProbeStatus(probe: ProbeResult): ProbeStatus {
  if (probe.status) return probe.status;
  if (!probe.installed) return 'not_installed';
  return probe.isolation_ok ? 'ready' : 'blocked';
}

function isProbeSaveReady(probe: ProbeResult | undefined): boolean {
  if (!probe) return false;
  if (probe.status) return probe.status === 'ready';
  return probe.isolation_ok;
}

function mergeAllProbes(apiProbes: ProbeResult[]): ProbeResult[] {
  const byName = new Map(apiProbes.map((p) => [p.name, p]));
  return ALL_PROVIDER_NAMES.map((name) => {
    const existing = byName.get(name);
    if (existing) return existing;
    const isApi = API_KEY_PROVIDERS.has(name);
    return {
      name,
      installed: isApi,
      version: '',
      isolation_ok: isApi,
      status: isApi ? 'needs_setup' : 'not_installed',
      label: PROVIDER_META[name].label,
      hint: PROVIDER_META[name].hint,
      detail: isApi ? '' : 'Not detected on PATH',
    };
  });
}

function sortByReadiness(probes: ProbeResult[]): {
  primary: ProbeResult[];
  other: ProbeResult[];
} {
  const ready: ProbeResult[] = [];
  const needsSetup: ProbeResult[] = [];
  const other: ProbeResult[] = [];

  for (const probe of probes) {
    const status = resolveProbeStatus(probe);
    if (status === 'ready') ready.push(probe);
    else if (status === 'needs_setup') needsSetup.push(probe);
    else other.push(probe);
  }

  return { primary: [...ready, ...needsSetup], other };
}

export function SetupView({
  currentProvider,
  canLeave,
  onSaved,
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
    currentProvider?.base_url || DEFAULT_OLLAMA_URL,
  );
  const [apiKeyEnv, setApiKeyEnv] = useState(currentProvider?.api_key_env ?? '');
  const [apiKeyInput, setApiKeyInput] = useState('');
  const [savingKey, setSavingKey] = useState(false);
  const [keyNotice, setKeyNotice] = useState<string | null>(null);

  // Ollama model discovery
  const [ollamaModels, setOllamaModels] = useState<string[]>([]);
  const [ollamaReachable, setOllamaReachable] = useState(false);
  const [loadingModels, setLoadingModels] = useState(false);
  const [customModelMode, setCustomModelMode] = useState(false);

  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const loadProbes = useCallback(async (pickDefaultIfMissing = false, refresh = false) => {
    setLoading(true);
    setLoadError(null);
    try {
      const results = await getProviders(refresh);
      const merged = mergeAllProbes(results);
      setProbes(merged);
      if (pickDefaultIfMissing && !currentProvider) {
        const firstReady = merged.find((p) => resolveProbeStatus(p) === 'ready');
        if (firstReady) {
          setSelected(firstReady.name);
        } else {
          const firstNeedsSetup = merged.find(
            (p) => resolveProbeStatus(p) === 'needs_setup',
          );
          if (firstNeedsSetup) setSelected(firstNeedsSetup.name);
        }
      }
    } catch (err) {
      setLoadError(getErrorMessage(err));
      setProbes((prev) => (prev.length > 0 ? prev : mergeAllProbes([])));
    } finally {
      setLoading(false);
    }
  }, [currentProvider]);

  useEffect(() => {
    void loadProbes(true);
  }, [loadProbes]);

  const fetchOllamaModels = useCallback(async (url: string) => {
    const trimmed = url.trim() || DEFAULT_OLLAMA_URL;
    setLoadingModels(true);
    try {
      const res = await getOllamaModels(trimmed);
      setOllamaModels(res.models);
      setOllamaReachable(res.reachable);
    } catch {
      setOllamaModels([]);
      setOllamaReachable(false);
    } finally {
      setLoadingModels(false);
    }
  }, []);

  useEffect(() => {
    if (selected !== 'openai_compat') return;
    void fetchOllamaModels(baseUrl);
  }, [selected, baseUrl, fetchOllamaModels]);

  const handleSelectProvider = (name: ProviderName) => {
    if (name === selected) return;
    setSelected(name);
    setModel('');
    setApiKeyInput('');
    setApiKeyEnv('');
    setBaseUrl(DEFAULT_OLLAMA_URL);
    setCustomModelMode(false);
    setKeyNotice(null);
    setSaveError(null);
  };

  const handleSaveKey = async () => {
    if (selected !== 'anthropic' && selected !== 'openai_compat') return;
    const trimmed = apiKeyInput.trim();
    if (!trimmed) {
      setSaveError('Paste your API key first.');
      return;
    }
    setSaveError(null);
    setKeyNotice(null);
    setSavingKey(true);
    try {
      const res = await saveProviderKey(selected, trimmed);
      setApiKeyInput('');
      if (res.env_name) {
        setApiKeyEnv(res.env_name);
      }
      setKeyNotice('API key saved locally on this machine. Re-checking provider...');
      await loadProbes(false, true);
    } catch (err) {
      setSaveError(getErrorMessage(err));
    } finally {
      setSavingKey(false);
    }
  };

  const displayProbes = probes.length > 0 ? probes : mergeAllProbes([]);
  const { primary: primaryProbes, other: otherProbes } = sortByReadiness(displayProbes);
  const selectedProbe = displayProbes.find((p) => p.name === selected);
  const canSave = isProbeSaveReady(selectedProbe);
  const isApiKeyProvider = API_KEY_PROVIDERS.has(selected);
  const selectedIsOther = otherProbes.some((p) => p.name === selected);

  const isDirty =
    !canLeave ||
    !currentProvider ||
    selected !== currentProvider.name ||
    model.trim() !== (currentProvider.model ?? '').trim() ||
    (selected === 'openai_compat' && baseUrl.trim() !== (currentProvider.base_url ?? '').trim()) ||
    (selected === 'openai_compat' && apiKeyEnv.trim() !== (currentProvider.api_key_env ?? '').trim());

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSave) return;
    setSaveError(null);

    if (selected === 'openai_compat' && !baseUrl.trim()) {
      setSaveError('Enter a base URL under Advanced (for example http://127.0.0.1:11434/v1).');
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
      onSaved();
    } catch (err) {
      setSaveError(getErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const renderProviderCard = (probe: ProbeResult) => {
    const meta = PROVIDER_META[probe.name] || {
      label: probe.name,
      hint: '',
      modelPlaceholder: '',
    };
    const status = resolveProbeStatus(probe);
    const badge = STATUS_BADGE[status];
    const isSelected = selected === probe.name;
    const label = probe.label?.trim() || meta.label;
    const hint = probe.hint?.trim() || meta.hint;
    const radioId = `provider-choice-${probe.name}`;

    return (
      <div
        key={probe.name}
        className={`rounded-[8px] border p-4 transition-colors ${
          isSelected
            ? 'border-line border-l-2 border-l-accent bg-surface'
            : 'border-line bg-surface hover:border-line-strong hover:bg-raised/40'
        }`}
      >
        <div className="flex items-start gap-3">
          <input
            id={radioId}
            type="radio"
            name="provider"
            value={probe.name}
            checked={isSelected}
            onChange={() => handleSelectProvider(probe.name)}
            className="mt-1 h-4 w-4 shrink-0 accent-accent"
          />
          <div className="min-w-0 flex-1 space-y-1.5">
            <label
              htmlFor={radioId}
              className="flex cursor-pointer flex-wrap items-center gap-2"
            >
              <span className="font-medium text-[15px] text-ink">{label}</span>
              <Tag tone={badge.tone}>{badge.label}</Tag>
              {currentProvider?.name === probe.name && <Tag tone="stone">Active</Tag>}
            </label>

            <p className="text-[13px] text-ink-secondary">{hint}</p>

            {(probe.detail || probe.version) && (
              <details className="pt-0.5 text-[12px] text-ink-muted">
                <summary className="cursor-pointer select-none hover:text-ink">
                  Technical details
                </summary>
                <div className="mt-1.5 space-y-0.5 rounded-[8px] bg-raised px-3 py-2 text-ink-muted">
                  {probe.version && <p>Version: {probe.version}</p>}
                  {probe.detail && <p className="break-words">{probe.detail}</p>}
                </div>
              </details>
            )}
          </div>
        </div>
      </div>
    );
  };

  const showModelDropdown =
    selected === 'openai_compat' &&
    ollamaReachable &&
    ollamaModels.length > 0 &&
    !customModelMode &&
    (!model || ollamaModels.includes(model));

  return (
    <section aria-labelledby="setup-heading" className="space-y-5">
      <header className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="setup-heading" className="font-serif text-[20px] font-medium text-ink">
            AI provider
          </h2>
          <button
            type="button"
            onClick={() => void loadProbes(false, true)}
            disabled={loading}
            className="rounded-[8px] border border-line bg-surface px-3 py-1.5 text-[12px] font-medium text-ink hover:bg-raised disabled:opacity-40 transition-colors"
          >
            {loading ? 'Checking...' : 'Re-check'}
          </button>
        </div>
        <p className="text-[14px] leading-relaxed text-ink-secondary">
          Sidequest runs on your machine using your own AI subscription, local Ollama, or API key.
        </p>
      </header>

      <details className="rounded-[8px] bg-raised p-3.5 text-[12px] text-ink-secondary">
        <summary className="cursor-pointer font-medium text-ink">
          How Sidequest keeps your files private
        </summary>
        <p className="mt-2 leading-relaxed">
          Your resume, job postings, and notes stay on this computer. When using a local CLI tool,
          Sidequest starts it inside an empty temporary folder with file and command tools turned
          off so untrusted job postings cannot read your files. Direct HTTP APIs and local Ollama
          have no tools enabled.
        </p>
      </details>

      {loadError && (
        <Banner
          tone="error"
          action={
            <button
              type="button"
              onClick={() => void loadProbes(false, true)}
              className="rounded-[8px] border border-danger bg-surface px-2.5 py-1 text-[12px] font-medium text-danger hover:bg-danger-soft"
            >
              Retry
            </button>
          }
        >
          {loadError}
        </Banner>
      )}

      <form onSubmit={(e) => void handleSubmit(e)} className="space-y-5">
        <fieldset className="space-y-3">
          <legend className="text-[14px] font-medium text-ink">Choose a provider</legend>

          {loading && probes.length === 0 ? (
            <div className="rounded-[12px] border border-line bg-surface p-4 text-[14px] text-ink-muted">
              Checking available AI providers...
            </div>
          ) : (
            <>
              {primaryProbes.length > 0 && (
                <div className="space-y-2.5" role="radiogroup" aria-label="Available AI providers">
                  {primaryProbes.map(renderProviderCard)}
                </div>
              )}

              {otherProbes.length > 0 && (
                <details
                  open={primaryProbes.length === 0 || selectedIsOther}
                  className="rounded-[8px] border border-line bg-surface p-3.5"
                >
                  <summary className="cursor-pointer text-[13px] font-medium text-ink">
                    Other options ({otherProbes.length})
                  </summary>
                  <div className="mt-3 space-y-2.5" role="radiogroup" aria-label="Other AI providers">
                    {otherProbes.map(renderProviderCard)}
                  </div>
                </details>
              )}
            </>
          )}
        </fieldset>

        {probes.length > 0 && (
        <div className="space-y-4 rounded-[12px] border border-line bg-surface p-5">
          <h3 className="font-serif text-[18px] font-medium text-ink">
            {selectedProbe?.label?.trim() || PROVIDER_META[selected]?.label || selected} settings
          </h3>

          {isApiKeyProvider && (
            <div className="space-y-2">
              <label htmlFor="provider-api-key" className="block text-[13px] font-medium text-ink">
                API key{' '}
                <span className="font-normal text-ink-muted">
                  {selected === 'openai_compat'
                    ? '(optional for local Ollama)'
                    : '(stored only on this machine)'}
                </span>
              </label>
              <div className="flex flex-wrap gap-2">
                <input
                  id="provider-api-key"
                  type="password"
                  value={apiKeyInput}
                  onChange={(e) => setApiKeyInput(e.target.value)}
                  placeholder="Paste your API key"
                  autoComplete="off"
                  className="min-w-0 flex-1 rounded-[8px] border border-line bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => void handleSaveKey()}
                  disabled={savingKey || !apiKeyInput.trim()}
                  className="rounded-[8px] border border-line bg-surface px-3.5 py-2 text-[13px] font-medium text-ink hover:bg-raised disabled:opacity-40 transition-colors"
                >
                  {savingKey ? 'Saving key...' : 'Save key'}
                </button>
              </div>
              {keyNotice && <Banner tone="success">{keyNotice}</Banner>}
            </div>
          )}

          <div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <label htmlFor="provider-model" className="block text-[13px] font-medium text-ink">
                Model{' '}
                <span className="font-normal text-ink-muted">
                  {selected === 'openai_compat' ? '(recommended)' : '(optional)'}
                </span>
              </label>
              {selected === 'openai_compat' && ollamaReachable && ollamaModels.length > 0 && (
                <button
                  type="button"
                  onClick={() => setCustomModelMode((prev) => !prev)}
                  className="text-[12px] text-ink-muted underline underline-offset-2 hover:text-ink"
                >
                  {showModelDropdown ? 'Type model name instead' : 'Pick from Ollama list'}
                </button>
              )}
            </div>

            {showModelDropdown ? (
              <select
                id="provider-model"
                value={model}
                onChange={(e) => {
                  const val = e.target.value;
                  if (val === '__custom__') {
                    setCustomModelMode(true);
                    setModel('');
                  } else {
                    setModel(val);
                  }
                }}
                className="mt-1.5 w-full rounded-[8px] border border-line bg-surface px-3 py-2 text-[14px] text-ink focus:border-accent focus:outline-none"
              >
                <option value="">Select an Ollama model...</option>
                {ollamaModels.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
                <option value="__custom__">Other (enter model name)...</option>
              </select>
            ) : (
              <input
                id="provider-model"
                type="text"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder={PROVIDER_META[selected].modelPlaceholder}
                className="mt-1.5 w-full rounded-[8px] border border-line bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
              />
            )}

            {selected === 'openai_compat' && loadingModels && (
              <p className="mt-1 text-[12px] text-ink-faint">Checking local Ollama models...</p>
            )}
          </div>

          {selected === 'openai_compat' && (
            <details className="rounded-[8px] bg-raised p-3 text-[12px]">
              <summary className="cursor-pointer font-medium text-ink">Advanced</summary>
              <div className="mt-3 space-y-3">
                <div>
                  <label htmlFor="provider-base-url" className="block font-medium text-ink">
                    Base URL
                  </label>
                  <input
                    id="provider-base-url"
                    type="url"
                    value={baseUrl}
                    onChange={(e) => setBaseUrl(e.target.value)}
                    placeholder={DEFAULT_OLLAMA_URL}
                    className="mt-1 w-full rounded-[8px] border border-line bg-surface px-3 py-1.5 text-[13px] text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
                  />
                  <p className="mt-1 text-ink-muted">
                    Default for Ollama: <code>{DEFAULT_OLLAMA_URL}</code>
                  </p>
                </div>

                <div>
                  <label htmlFor="provider-key-env" className="block font-medium text-ink">
                    API key environment variable name
                  </label>
                  <input
                    id="provider-key-env"
                    type="text"
                    value={apiKeyEnv}
                    onChange={(e) => setApiKeyEnv(e.target.value)}
                    placeholder="Optional, e.g. OPENAI_API_KEY"
                    className="mt-1 w-full rounded-[8px] border border-line bg-surface px-3 py-1.5 text-[13px] text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
                  />
                </div>
              </div>
            </details>
          )}
        </div>
        )}

        {saveError && <Banner tone="error">{saveError}</Banner>}

        {!canSave && selectedProbe && (
          <Banner tone="warning">
            {selectedProbe.hint?.trim() ||
              'Finish setting up this provider and click Re-check before saving.'}
          </Banner>
        )}

        <div className="flex flex-wrap items-center justify-end gap-2.5">
          {canLeave && onCancel && (
            <button
              type="button"
              onClick={onCancel}
              className="rounded-[8px] border border-line bg-surface px-4 py-2 text-[14px] font-medium text-ink hover:bg-raised transition-colors"
            >
              Cancel
            </button>
          )}
          <button
            type="submit"
            disabled={saving || !canSave}
            className={`rounded-[8px] px-4 py-2 text-[14px] font-medium transition-colors ${
              isDirty
                ? 'bg-accent text-on-accent hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40'
                : 'border border-line bg-surface text-ink-muted hover:bg-raised hover:text-ink disabled:opacity-40'
            }`}
          >
            {saving ? 'Saving...' : canLeave ? 'Save provider' : 'Save and continue'}
          </button>
        </div>
      </form>
    </section>
  );
}
