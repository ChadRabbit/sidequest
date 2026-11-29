import React, { useCallback, useEffect, useState } from 'react';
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
import { Logo, ProofStamp, TrailPattern } from '../components/brand';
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

const MODEL_CHOICES: Partial<Record<ProviderName, { value: string; label: string }[]>> = {
  claude_cli: [
    { value: 'haiku', label: 'Haiku (fast, lowest usage)' },
    { value: 'sonnet', label: 'Sonnet (balanced)' },
    { value: 'opus', label: 'Opus (deepest)' },
  ],
  agy: [
    { value: 'gemini-3.8-flash-high', label: 'Gemini Flash (fast)' },
    { value: 'gemini-4-hydrogen-high', label: 'Gemini Hydrogen (builder)' },
    { value: 'gemini-4-neon-high', label: 'Gemini Neon (deepest)' },
  ],
  gemini_cli: [
    { value: 'gemini-2.5-flash', label: 'Gemini 2.5 Flash (fast)' },
    { value: 'gemini-2.5-pro', label: 'Gemini 2.5 Pro (deeper)' },
  ],
  codex_cli: [
    { value: 'o4-mini', label: 'o4-mini (fast)' },
    { value: 'gpt-5', label: 'GPT-5 (deeper)' },
  ],
  anthropic: [
    { value: 'claude-haiku-5-5', label: 'Claude Haiku 5.5 (fast)' },
    { value: 'claude-sonnet-5-5', label: 'Claude Sonnet 5.5 (balanced)' },
    { value: 'claude-opus-5-5', label: 'Claude Opus 5.5 (deeper)' },
  ],
};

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
  const [showAdvancedOllama, setShowAdvancedOllama] = useState(false);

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
    setCustomModelMode(false);
    setApiKeyInput('');
    setApiKeyEnv('');
    setBaseUrl(DEFAULT_OLLAMA_URL);
    setCustomModelMode(false);
    setShowAdvancedOllama(false);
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

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSave) return;
    setSaveError(null);

    if (selected === 'openai_compat' && !baseUrl.trim()) {
      setSaveError('Enter a base URL (for example http://127.0.0.1:11434/v1).');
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

  const showModelDropdown =
    selected === 'openai_compat' &&
    ollamaReachable &&
    ollamaModels.length > 0 &&
    !customModelMode &&
    (!model || ollamaModels.includes(model));

  const renderProviderRow = (probe: ProbeResult) => {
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
        className={`card-paper p-3 transition-colors ${
          isSelected
            ? 'border-2 border-border-strong bg-surface'
            : 'border border-border bg-surface hover:border-border-strong'
        }`}
      >
        <div className="flex items-start gap-2.5">
          <input
            id={radioId}
            type="radio"
            name="provider"
            value={probe.name}
            checked={isSelected}
            onChange={() => handleSelectProvider(probe.name)}
            className="mt-1 h-4 w-4 shrink-0 accent-[var(--color-accent)]"
          />
          <div className="min-w-0 flex-1">
            <label
              htmlFor={radioId}
              className="flex cursor-pointer flex-wrap items-center gap-1.5"
            >
              <span className="font-medium text-[15px] text-ink">{label}</span>
              <Tag tone={badge.tone}>{badge.label}</Tag>
              {currentProvider?.name === probe.name && <Tag tone="stone">Active</Tag>}
            </label>
            <p className="text-[13px] text-ink-muted mt-0.5 leading-snug">{hint}</p>

            {/* Inline key / URL / model inputs rendered ONLY inside selected row */}
            {isSelected && (
              <div className="mt-2.5 pt-2.5 border-t border-border space-y-2.5">
                {isApiKeyProvider && (
                  <div className="space-y-1">
                    <label
                      htmlFor="provider-api-key"
                      className="block text-[12px] font-medium text-ink"
                    >
                      API key{' '}
                      <span className="font-normal text-ink-muted">
                        {selected === 'openai_compat'
                          ? '(optional for local Ollama)'
                          : '(stored locally on this machine)'}
                      </span>
                    </label>
                    <div className="flex items-center gap-2">
                      <input
                        id="provider-api-key"
                        type="password"
                        value={apiKeyInput}
                        onChange={(e) => setApiKeyInput(e.target.value)}
                        placeholder="Paste API key"
                        autoComplete="off"
                        className="min-w-0 flex-1 rounded-[var(--radius-sm)] border border-border bg-surface px-2.5 py-1.5 text-[13px] text-ink placeholder:text-ink-muted focus:border-accent focus:outline-none"
                      />
                      <button
                        type="button"
                        onClick={() => void handleSaveKey()}
                        disabled={savingKey || !apiKeyInput.trim()}
                        className="btn-secondary !min-h-[32px] !py-0 !px-2.5 !text-[12px] shrink-0"
                      >
                        {savingKey ? 'Saving...' : 'Save key'}
                      </button>
                    </div>
                    {keyNotice && (
                      <p className="text-[12px] text-success mt-1">{keyNotice}</p>
                    )}
                  </div>
                )}

                <div>
                  <div className="flex items-center justify-between gap-2">
                    <label
                      htmlFor="provider-model"
                      className="block text-[12px] font-medium text-ink"
                    >
                      Model{' '}
                      <span className="font-normal text-ink-muted">
                        {selected === 'openai_compat' ? '(recommended)' : '(optional)'}
                      </span>
                    </label>
                    {selected === 'openai_compat' && ollamaReachable && ollamaModels.length > 0 && (
                      <button
                        type="button"
                        onClick={() => setCustomModelMode((prev) => !prev)}
                        className="text-[11px] text-ink-muted underline hover:text-ink"
                      >
                        {showModelDropdown ? 'Custom name' : 'Pick from Ollama'}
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
                      className="mt-1 w-full rounded-[var(--radius-sm)] border border-border bg-surface px-2.5 py-1.5 text-[13px] text-ink focus:border-accent focus:outline-none"
                    >
                      <option value="">Select an Ollama model...</option>
                      {ollamaModels.map((m) => (
                        <option key={m} value={m}>
                          {m}
                        </option>
                      ))}
                      <option value="__custom__">Other (enter model name)...</option>
                    </select>
                  ) : (MODEL_CHOICES[selected]?.length ?? 0) > 0 && !customModelMode ? (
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
                      className="mt-1 w-full rounded-[var(--radius-sm)] border border-border bg-surface px-2.5 py-1.5 text-[13px] text-ink focus:border-accent focus:outline-none"
                    >
                      <option value="">Default (recommended)</option>
                      {(MODEL_CHOICES[selected] ?? []).map((m) => (
                        <option key={m.value} value={m.value}>
                          {m.label}
                        </option>
                      ))}
                      {model && !(MODEL_CHOICES[selected] ?? []).some((m) => m.value === model) && (
                        <option value={model}>{model}</option>
                      )}
                      <option value="__custom__">Other (enter model name)...</option>
                    </select>
                  ) : (
                    <input
                      id="provider-model"
                      type="text"
                      value={model}
                      onChange={(e) => setModel(e.target.value)}
                      placeholder={meta.modelPlaceholder}
                      className="mt-1 w-full rounded-[var(--radius-sm)] border border-border bg-surface px-2.5 py-1.5 text-[13px] text-ink placeholder:text-ink-muted focus:border-accent focus:outline-none"
                    />
                  )}

                  {selected === 'openai_compat' && loadingModels && (
                    <p className="mt-1 text-[11px] text-ink-muted">
                      Checking local Ollama models...
                    </p>
                  )}
                </div>

                {selected === 'openai_compat' && (
                  <div>
                    <button
                      type="button"
                      onClick={() => setShowAdvancedOllama((prev) => !prev)}
                      className="text-[11px] text-ink-muted underline hover:text-ink flex items-center gap-1"
                    >
                      {showAdvancedOllama ? 'Hide advanced URL' : 'Advanced (base URL)'}
                    </button>
                    {showAdvancedOllama && (
                      <div className="mt-1.5 space-y-1.5 rounded-[var(--radius-sm)] bg-surface-muted p-2 border border-border">
                        <div>
                          <label
                            htmlFor="provider-base-url"
                            className="block text-[11px] font-medium text-ink"
                          >
                            Base URL
                          </label>
                          <input
                            id="provider-base-url"
                            type="url"
                            value={baseUrl}
                            onChange={(e) => setBaseUrl(e.target.value)}
                            placeholder={DEFAULT_OLLAMA_URL}
                            className="mt-0.5 w-full rounded-[var(--radius-sm)] border border-border bg-surface px-2 py-1 text-[12px] text-ink placeholder:text-ink-muted focus:border-accent focus:outline-none"
                          />
                        </div>
                        <div>
                          <label
                            htmlFor="provider-key-env"
                            className="block text-[11px] font-medium text-ink"
                          >
                            API key env var name
                          </label>
                          <input
                            id="provider-key-env"
                            type="text"
                            value={apiKeyEnv}
                            onChange={(e) => setApiKeyEnv(e.target.value)}
                            placeholder="Optional, e.g. OPENAI_API_KEY"
                            className="mt-0.5 w-full rounded-[var(--radius-sm)] border border-border bg-surface px-2 py-1 text-[12px] text-ink placeholder:text-ink-muted focus:border-accent focus:outline-none"
                          />
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {(probe.detail || probe.version) && (
                  <div className="text-[11px] text-ink-muted pt-1">
                    {probe.version && <span>Version: {probe.version}{probe.detail ? ' · ' : ''}</span>}
                    {probe.detail && <span className="break-words">{probe.detail}</span>}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    );
  };

  // Provider Form Content (used in both full-screen setup and in-settings view)
  const providerForm = (
    <form onSubmit={(e) => void handleSubmit(e)} className="w-full">
      <div className="flex items-baseline justify-between gap-3 mb-1">
        <h2 id="setup-provider-heading" className="type-h2 text-ink">
          Pick your AI provider
        </h2>
        <button
          type="button"
          onClick={() => void loadProbes(false, true)}
          disabled={loading}
          className="text-[12px] text-ink-muted hover:text-ink font-medium underline underline-offset-2 disabled:opacity-40"
        >
          {loading ? 'Checking...' : 'Re-check'}
        </button>
      </div>
      <p className="text-[15px] text-ink-muted mb-4 leading-normal">
        Choose a local or API model to build and grade your trail.
      </p>

      {loadError && (
        <div className="mb-3">
          <Banner
            tone="error"
            action={
              <button
                type="button"
                onClick={() => void loadProbes(false, true)}
                className="btn-secondary !min-h-[28px] !py-0 !px-2 !text-[12px]"
              >
                Retry
              </button>
            }
          >
            {loadError}
          </Banner>
        </div>
      )}

      {loading && probes.length === 0 ? (
        <div className="card-paper p-4 text-[14px] text-ink-muted text-center">
          Checking available AI providers on your machine...
        </div>
      ) : (
        <div className="space-y-2" role="radiogroup" aria-labelledby="setup-provider-heading">
          {primaryProbes.map(renderProviderRow)}
          {otherProbes.length > 0 && (
            <details
              open={primaryProbes.length === 0 || otherProbes.some((p) => p.name === selected)}
              className="rounded-[var(--radius-md)] border border-border bg-surface-muted p-2.5"
            >
              <summary className="cursor-pointer text-[13px] font-medium text-ink select-none">
                Other options ({otherProbes.length})
              </summary>
              <div className="mt-2 space-y-2">
                {otherProbes.map(renderProviderRow)}
              </div>
            </details>
          )}
        </div>
      )}

      {saveError && (
        <div className="mt-3">
          <Banner tone="error">{saveError}</Banner>
        </div>
      )}

      {!canSave && selectedProbe && (
        <div className="mt-3">
          <Banner tone="warning">
            {selectedProbe.hint?.trim() ||
              'Finish setting up this provider and click Re-check before connecting.'}
          </Banner>
        </div>
      )}

      <div className={`mt-5 flex flex-col gap-2 ${canLeave ? 'sm:flex-row sm:items-center sm:justify-end' : ''}`}>
        {canLeave && onCancel && (
          <button
            type="button"
            onClick={onCancel}
            className="btn-secondary w-full sm:w-auto"
          >
            Cancel
          </button>
        )}
        <button
          type="submit"
          disabled={saving || !canSave}
          className={`btn-primary ${canLeave ? 'w-full sm:w-auto' : 'w-full'}`}
        >
          {saving ? 'Connecting...' : canLeave ? 'Save provider' : 'Connect and start trail'}
        </button>
      </div>

      <details className="mt-4 text-[12px] text-ink-muted">
        <summary className="cursor-pointer hover:text-ink select-none">
          How Sidequest keeps your data local
        </summary>
        <p className="mt-1.5 leading-relaxed bg-surface-muted p-2.5 rounded-[var(--radius-sm)] border border-border">
          Your resume, target postings, and skill proofs stay strictly on this machine.
          Local CLI and Ollama calls execute in isolated sandboxes with zero external uploads.
        </p>
      </details>
    </form>
  );

  // When canLeave === true (in SettingsView flow)
  if (canLeave) {
    return (
      <section aria-labelledby="setup-provider-heading" className="max-w-[680px]">
        {providerForm}
      </section>
    );
  }

  // When canLeave === false (Welcome & Setup screen)
  return (
    <section
      aria-label="Welcome to Sidequest"
      className="fixed inset-0 z-30 overflow-y-auto bg-ground flex flex-col lg:grid lg:grid-cols-[1.12fr_1fr] min-h-screen"
    >
      {/* Left stage (Desktop) / Top hero band (Mobile) */}
      <div className="bg-field-pine text-on-pine relative overflow-hidden px-5 pt-6 pb-7 lg:p-10 flex flex-col justify-between shrink-0">
        {/* Background contour pattern anchored bottom-right, clear of headline bounding box */}
        <div className="absolute -bottom-4 -right-4 pointer-events-none select-none opacity-40 lg:opacity-60">
          <TrailPattern
            variant="contours"
            tone="pine"
            className="w-[180px] h-[130px] sm:w-[380px] sm:h-[280px]"
          />
        </div>

        {/* Top: Logo */}
        <div className="relative z-10">
          <Logo size={28} withWordmark tone="on-dark" className="lg:hidden" />
          <Logo size={36} withWordmark tone="on-dark" className="hidden lg:inline-flex" />
        </div>

        {/* Middle: Hero Headline + Subcopy */}
        <div className="relative z-10 max-w-[520px] my-5 lg:my-auto">
          <h1 className="type-hero text-on-pine">
            Stay current. Prove what you know.
          </h1>
          <p className="type-lead text-on-pine-muted mt-3 sm:mt-5 max-w-[44ch]">
            Share your background and what your field asks for. Sidequest maps 20-minute weekly trails, grades applied answers, and stamps the skills you can defend.
          </p>
        </div>

        {/* Bottom strip: Horizontal passport preview bar */}
        <div className="relative z-10 pt-4 border-t border-[#1E5446]/60">
          <div className="flex items-center gap-2 sm:gap-3 flex-wrap">
            <ProofStamp tier="self-check" size="sm" />
            <span className="w-3 sm:w-4 h-[2px] bg-[#2B6A5A]" aria-hidden="true" />
            <ProofStamp tier="defended" size="sm" />
            <span className="w-3 sm:w-4 h-[2px] bg-[#2B6A5A]" aria-hidden="true" />
            <ProofStamp
              tier="artifact-backed"
              size="sm"
              className="!border-[#2B6A5A] !bg-[#1A4D40]"
            />
          </div>
          <p className="text-[13px] sm:text-[14px] text-on-pine-muted mt-2.5 sm:mt-3">
            Runs 100% locally on your machine
          </p>
        </div>
      </div>

      {/* Right panel: Provider Selection */}
      <div className="bg-ground px-5 py-6 lg:p-10 flex flex-col justify-start lg:justify-center">
        <div className="max-w-[460px] w-full mx-auto">
          {providerForm}
        </div>
      </div>
    </section>
  );
}
