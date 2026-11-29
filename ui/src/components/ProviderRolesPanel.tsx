import { useCallback, useEffect, useState } from 'react';
import {
  getErrorMessage,
  getOllamaModels,
  getProviderRoles,
  getProviders,
  saveProviderRoles,
} from '../api/client';
import type { ProbeResult, ProviderConfig, ProviderName, ProviderRoles } from '../api/types';
import { Banner } from './Banner';

const DEFAULT_OLLAMA_URL = 'http://127.0.0.1:11434/v1';
const CLAUDE_MODELS = ['haiku', 'sonnet', 'opus'];

const FALLBACK_LABEL: Record<ProviderName, string> = {
  claude_cli: 'Claude Code',
  gemini_cli: 'Gemini CLI',
  codex_cli: 'Codex CLI',
  agy: 'Antigravity',
  anthropic: 'Anthropic API',
  openai_compat: 'Ollama / OpenAI-compatible',
};

type RoleKey = keyof ProviderRoles;

interface RoleDraft {
  choice: ProviderName | '';
  model: string;
  baseUrl: string;
  apiKeyEnv: string;
}

const ROWS: { key: RoleKey; title: string }[] = [
  { key: 'research', title: 'Finding and reading resources' },
  { key: 'assess', title: 'Writing assignments and grading' },
];

function isReady(probe: ProbeResult): boolean {
  if (probe.status) return probe.status === 'ready';
  return probe.installed && probe.isolation_ok;
}

function needsModel(name: ProviderName | ''): boolean {
  return name === 'claude_cli' || name === 'openai_compat';
}

function mainBaseUrl(main: ProviderConfig | null): string {
  return main?.name === 'openai_compat' && main.base_url ? main.base_url : DEFAULT_OLLAMA_URL;
}

function draftFrom(cfg: ProviderConfig | null, main: ProviderConfig | null): RoleDraft {
  if (!cfg) {
    return { choice: '', model: '', baseUrl: mainBaseUrl(main), apiKeyEnv: '' };
  }
  return {
    choice: cfg.name,
    model: cfg.model,
    baseUrl: cfg.base_url || mainBaseUrl(main),
    apiKeyEnv: cfg.api_key_env,
  };
}

function toConfig(d: RoleDraft): ProviderConfig | null {
  if (!d.choice) return null;
  if (d.choice === 'openai_compat') {
    return {
      name: d.choice,
      model: d.model.trim(),
      base_url: d.baseUrl.trim() || DEFAULT_OLLAMA_URL,
      api_key_env: d.apiKeyEnv.trim() || 'OPENAI_API_KEY',
    };
  }
  return {
    name: d.choice,
    model: d.model.trim(),
    base_url: '',
    api_key_env: d.choice === 'anthropic' ? 'ANTHROPIC_API_KEY' : '',
  };
}

interface ProviderRolesPanelProps {
  currentProvider: ProviderConfig | null;
}

/** Optional per-job AI choice, shown collapsed under the main provider cards. */
export function ProviderRolesPanel({ currentProvider }: ProviderRolesPanelProps) {
  const [probes, setProbes] = useState<ProbeResult[]>([]);
  const [probeError, setProbeError] = useState<string | null>(null);
  const [saved, setSavedRoles] = useState<ProviderRoles | null>(null);
  const [rolesError, setRolesError] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<Record<RoleKey, RoleDraft> | null>(null);
  const [loading, setLoading] = useState(true);
  const [ollamaModels, setOllamaModels] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [showSaved, setShowSaved] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    const [probeRes, rolesRes] = await Promise.allSettled([getProviders(), getProviderRoles()]);
    if (probeRes.status === 'fulfilled') {
      setProbes(probeRes.value);
      setProbeError(null);
    } else {
      setProbeError(getErrorMessage(probeRes.reason));
    }
    if (rolesRes.status === 'fulfilled') {
      setSavedRoles(rolesRes.value);
      setDrafts({
        research: draftFrom(rolesRes.value.research, currentProvider),
        assess: draftFrom(rolesRes.value.assess, currentProvider),
      });
      setRolesError(null);
    } else {
      setRolesError(getErrorMessage(rolesRes.reason));
    }
    setLoading(false);
  }, [currentProvider]);

  // Loads without blocking the rest of the Settings view.
  useEffect(() => {
    void load();
  }, [load]);

  const readyNames = new Set(probes.filter(isReady).map((p) => p.name));
  const readyProbes = probes.filter(isReady);

  // Ollama model suggestions, fetched only when a row uses the Ollama provider.
  const ollamaBase =
    drafts?.research.choice === 'openai_compat'
      ? drafts.research.baseUrl.trim()
      : drafts?.assess.choice === 'openai_compat'
        ? drafts.assess.baseUrl.trim()
        : '';

  useEffect(() => {
    if (!ollamaBase) {
      setOllamaModels([]);
      return;
    }
    let cancelled = false;
    getOllamaModels(ollamaBase)
      .then((res) => {
        if (!cancelled) setOllamaModels(res.models);
      })
      .catch(() => {
        if (!cancelled) setOllamaModels([]);
      });
    return () => {
      cancelled = true;
    };
  }, [ollamaBase]);

  const updateRole = (key: RoleKey, patch: Partial<RoleDraft>) => {
    setDrafts((prev) => (prev ? { ...prev, [key]: { ...prev[key], ...patch } } : prev));
    setShowSaved(false);
    setSaveError(null);
  };

  const chooseProvider = (key: RoleKey, choice: ProviderName | '') => {
    setDrafts((prev) => {
      if (!prev) return prev;
      const current = prev[key];
      return {
        ...prev,
        [key]: { ...current, choice, model: choice === current.choice ? current.model : '' },
      };
    });
    setShowSaved(false);
    setSaveError(null);
  };

  const rowProblem = (key: RoleKey): string | null => {
    if (!drafts) return null;
    const d = drafts[key];
    if (!d.choice) return null;
    const originalName = saved?.[key]?.name;
    if (!readyNames.has(d.choice) && d.choice !== originalName) {
      return 'Set this AI up first, then pick it here.';
    }
    if (d.choice === 'openai_compat' && !d.model.trim()) {
      return 'Enter the Ollama model name, for example qwen2.5:14b.';
    }
    return null;
  };

  const canSave =
    drafts !== null && !saving && rowProblem('research') === null && rowProblem('assess') === null;

  const handleSave = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!drafts || !canSave) return;
    const payload: ProviderRoles = {
      research: toConfig(drafts.research),
      assess: toConfig(drafts.assess),
    };
    setSaving(true);
    setSaveError(null);
    setShowSaved(false);
    try {
      await saveProviderRoles(payload);
      setSavedRoles(payload);
      setShowSaved(true);
    } catch (err) {
      setSaveError(getErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const renderRow = (row: (typeof ROWS)[number]) => {
    if (!drafts) return null;
    const d = drafts[row.key];
    const selectId = `role-${row.key}`;
    const modelId = `role-${row.key}-model`;
    const listId = `role-${row.key}-model-options`;
    const problem = rowProblem(row.key);
    const modelOptions =
      d.choice === 'openai_compat' ? ollamaModels : d.choice === 'claude_cli' ? CLAUDE_MODELS : [];
    const hasUnreadyChoice = d.choice !== '' && !readyNames.has(d.choice);

    return (
      <div key={row.key} className="space-y-1.5">
        <label htmlFor={selectId} className="block text-[14px] font-medium text-ink">
          {row.title}
        </label>
        <select
          id={selectId}
          value={d.choice}
          onChange={(e) => chooseProvider(row.key, e.target.value as ProviderName | '')}
          className="w-full rounded-[8px] border border-line bg-surface px-3 py-2 text-[14px] text-ink focus:border-accent focus:outline-none"
        >
          <option value="">Same as above</option>
          {readyProbes.map((p) => (
            <option key={p.name} value={p.name}>
              {p.label?.trim() || FALLBACK_LABEL[p.name]}
            </option>
          ))}
          {hasUnreadyChoice && d.choice !== '' && (
            <option value={d.choice}>{`${FALLBACK_LABEL[d.choice]} (not ready)`}</option>
          )}
        </select>

        {needsModel(d.choice) && (
          <div>
            <label htmlFor={modelId} className="block text-[12px] font-medium text-ink">
              Model{' '}
              <span className="font-normal text-ink-muted">
                {d.choice === 'openai_compat' ? '(required)' : '(optional)'}
              </span>
            </label>
            <input
              id={modelId}
              type="text"
              list={listId}
              value={d.model}
              onChange={(e) => updateRole(row.key, { model: e.target.value })}
              placeholder={d.choice === 'openai_compat' ? 'e.g. qwen2.5:14b' : 'e.g. sonnet'}
              className="mt-1 w-full rounded-[8px] border border-line bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
            />
            <datalist id={listId}>
              {modelOptions.map((m) => (
                <option key={m} value={m} />
              ))}
            </datalist>
          </div>
        )}

        {problem && <p className="text-[12px] text-ink-muted">{problem}</p>}
      </div>
    );
  };

  const retry = () => void load();

  return (
    <div className="space-y-3">
      {probeError && (
        <Banner
          tone="error"
          action={
            <button
              type="button"
              onClick={retry}
              className="rounded-[8px] border border-danger bg-surface px-2.5 py-1 text-[12px] font-medium text-danger hover:bg-danger-soft"
            >
              Retry
            </button>
          }
        >
          Could not check which AI tools are ready. {probeError}
        </Banner>
      )}
      {rolesError && (
        <Banner
          tone="error"
          action={
            <button
              type="button"
              onClick={retry}
              className="rounded-[8px] border border-danger bg-surface px-2.5 py-1 text-[12px] font-medium text-danger hover:bg-danger-soft"
            >
              Retry
            </button>
          }
        >
          Could not load your per-job AI choices. {rolesError}
        </Banner>
      )}

      <details className="rounded-[12px] border border-line bg-raised p-4 text-[14px]">
        <summary className="cursor-pointer font-medium text-ink">
          Use a different AI for some jobs (optional)
        </summary>

        <form onSubmit={handleSave} className="mt-3 space-y-4">
          <p className="text-[13px] leading-relaxed text-ink-secondary">
            Quick research can use a cheaper model; assignments and grading usually deserve a
            stronger one. Leave on &apos;Same as above&apos; to use one AI for everything.
          </p>

          {drafts ? (
            ROWS.map(renderRow)
          ) : (
            <p className="text-[13px] text-ink-muted">
              {loading ? 'Loading your AI choices...' : 'Your AI choices are not loaded yet.'}
            </p>
          )}

          {saveError && <Banner tone="error">{saveError}</Banner>}
          {showSaved && <Banner tone="success">Saved. New jobs will use these AI choices.</Banner>}

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={!canSave}
              className="rounded-[8px] bg-accent px-4 py-2 text-[14px] font-medium text-on-accent hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40 transition-opacity"
            >
              {saving ? 'Saving...' : 'Save'}
            </button>
          </div>
        </form>
      </details>
    </div>
  );
}
