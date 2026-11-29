import { useCallback, useEffect, useState } from 'react';
import {
  addWatchSource,
  deleteWatchSource,
  getErrorMessage,
  getWatchSetup,
  getWatchSources,
  isJobEnvelope,
  suggestWatchSources,
  toggleWatchSource,
} from '../api/client';
import type { SourceKind, WatchSetupStatus, WatchSource, WatchTier } from '../api/types';
import { Banner } from '../components/Banner';
import { JobProgress } from './../components/JobProgress';
import { Tag } from '../components/Tag';
import { sourceTierTone } from '../components/tagTones';
import { formatDay } from '../lib/labels';
import { safeExternalUrl } from '../utils/url';

interface SourcesViewProps {
  onBack?: () => void;
  onSwitchProvider?: () => void;
}

interface SourceKindOption {
  kind: SourceKind;
  tier: WatchTier;
  label: string;
  placeholder: string;
  help: string;
}

const SOURCE_KIND_OPTIONS: SourceKindOption[] = [
  {
    kind: 'rss',
    tier: 'community',
    label: 'RSS / Atom feed',
    placeholder: 'https://example.com/feed.xml',
    help: 'Any public blog, newsletter, or release RSS/Atom feed.',
  },
  {
    kind: 'vendor_rss',
    tier: 'official',
    label: 'Official vendor changelog RSS',
    placeholder: 'https://docs.vendor.com/changelog.xml',
    help: 'Official vendor or exam-board changelog feed.',
  },
  {
    kind: 'reddit',
    tier: 'community',
    label: 'Subreddit',
    placeholder: 'dataengineering',
    help: 'Subreddit name without r/. Requires the optional Reddit setup below.',
  },
  {
    kind: 'telegram_public',
    tier: 'community',
    label: 'Public Telegram channel',
    placeholder: 'channel_username',
    help: 'Public channel username (without @). Needs no login.',
  },
  {
    kind: 'telegram_login',
    tier: 'community',
    label: 'Joined Telegram channel (login)',
    placeholder: 'channel_username_or_id',
    help: 'A channel you joined in Telegram. Requires the optional login session below.',
  },
  {
    kind: 'hn',
    tier: 'community',
    label: 'Hacker News query',
    placeholder: 'PostgreSQL OR dbt',
    help: 'Searches HN stories with at least 20 points.',
  },
  {
    kind: 'youtube',
    tier: 'community',
    label: 'YouTube channel',
    placeholder: 'https://youtube.com/@handle or UC... channel ID',
    help: 'Accepts a channel URL, @handle, or UC... channel ID (titles and descriptions only).',
  },
  {
    kind: 'github_releases',
    tier: 'official',
    label: 'GitHub releases',
    placeholder: 'owner/repo',
    help: 'Tracks the official releases feed for a repository.',
  },
  {
    kind: 'registry',
    tier: 'official',
    label: 'Package registry (PyPI / npm)',
    placeholder: 'pypi:pydantic or npm:react',
    help: 'Checks latest versions and deprecation notices.',
  },
];

const KIND_LABELS: Record<SourceKind, string> = {
  page_diff: 'Page check',
  github_releases: 'GitHub releases',
  registry: 'Registry',
  vendor_rss: 'Vendor RSS',
  saved_posting: 'Saved posting',
  hn: 'Hacker News',
  reddit: 'Reddit',
  telegram_public: 'Telegram public',
  telegram_login: 'Telegram login',
  rss: 'RSS',
  youtube: 'YouTube',
};

function normalizeSourceTarget(kind: SourceKind, rawTarget: string): string {
  const trimmed = rawTarget.trim();
  if (!trimmed) return '';

  if (kind === 'reddit') {
    return trimmed.replace(/^\/?r\//i, '').replace(/\/+$/, '');
  }

  if (kind === 'telegram_public') {
    const cleaned = trimmed.replace(/^https?:\/\/(t\.me|telegram\.me)\/(s\/)?/i, '');
    return cleaned.replace(/^@/, '').split(/[/?#]/)[0] ?? '';
  }

  if (kind !== 'youtube') {
    return trimmed;
  }

  // Normalise YouTube URLs / @handles where possible client-side.
  if (trimmed.startsWith('@')) {
    return `@${trimmed.slice(1).split(/[/?#]/)[0]}`;
  }

  const candidateUrl = /^(www\.|m\.)?youtube\.com\//i.test(trimmed)
    ? `https://${trimmed}`
    : trimmed;

  try {
    const u = new URL(candidateUrl);
    const host = u.hostname.toLowerCase();
    if (host === 'youtube.com' || host === 'www.youtube.com' || host === 'm.youtube.com') {
      if (u.pathname.startsWith('/feeds/videos.xml')) {
        const channelId = u.searchParams.get('channel_id')?.trim();
        if (channelId) return channelId;
      }
      const channelMatch = u.pathname.match(/^\/channel\/([^/?#]+)/);
      if (channelMatch?.[1]) {
        return channelMatch[1];
      }
      const handleMatch = u.pathname.match(/^\/(@[^/?#]+)/);
      if (handleMatch?.[1]) {
        return handleMatch[1];
      }
      return `${u.origin}${u.pathname.replace(/\/+$/, '')}`;
    }
  } catch {
    // Plain channel ID or handle string; return trimmed.
  }

  return trimmed;
}

export function SourcesView({ onBack, onSwitchProvider }: SourcesViewProps) {
  const [sources, setSources] = useState<WatchSource[]>([]);
  const [setup, setSetup] = useState<WatchSetupStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [togglingId, setTogglingId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [suggesting, setSuggesting] = useState(false);
  const [suggestJobId, setSuggestJobId] = useState<string | null>(null);

  // Add source form (collapsed by default)
  const [kind, setKind] = useState<SourceKind>('rss');
  const [target, setTarget] = useState('');
  const [label, setLabel] = useState('');
  const [adding, setAdding] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [srcList, setupStatus] = await Promise.all([
        getWatchSources(),
        getWatchSetup().catch(() => null),
      ]);
      setSources(srcList);
      setSetup(setupStatus);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleToggle = async (source: WatchSource) => {
    setError(null);
    setNotice(null);
    setTogglingId(source.id);
    const nextEnabled = !source.enabled;
    setSources((prev) =>
      prev.map((s) => (s.id === source.id ? { ...s, enabled: nextEnabled } : s)),
    );
    try {
      const updated = await toggleWatchSource(source.id, nextEnabled);
      setSources((prev) => prev.map((s) => (s.id === source.id ? updated : s)));
    } catch (err) {
      setSources((prev) =>
        prev.map((s) => (s.id === source.id ? { ...s, enabled: source.enabled } : s)),
      );
      setError(getErrorMessage(err));
    } finally {
      setTogglingId(null);
    }
  };

  const handleDelete = async (source: WatchSource) => {
    setError(null);
    setNotice(null);
    setDeletingId(source.id);
    try {
      await deleteWatchSource(source.id);
      setSources((prev) => prev.filter((s) => s.id !== source.id));
      setNotice(`Removed "${source.label || source.target}".`);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setDeletingId(null);
    }
  };

  const handleSuggest = async () => {
    setError(null);
    setNotice(null);
    setSuggesting(true);
    try {
      const res = await suggestWatchSources();
      if (isJobEnvelope(res)) {
        setSuggestJobId(res.id);
      } else {
        setSources(res);
        setNotice('Suggested sources updated. Review and turn on the ones you want.');
      }
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setSuggesting(false);
    }
  };

  const handleSuggestDone = useCallback(async () => {
    setSuggestJobId(null);
    await loadAll();
    setNotice('Suggested sources ready. Community sources stay off until you turn them on.');
  }, [loadAll]);

  const selectedOption =
    SOURCE_KIND_OPTIONS.find((opt) => opt.kind === kind) ?? SOURCE_KIND_OPTIONS[0];

  const handleAddSource = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanedTarget = normalizeSourceTarget(selectedOption.kind, target);
    if (!cleanedTarget) {
      setError('Enter a URL, subreddit, channel, package, or query to watch.');
      return;
    }
    setError(null);
    setNotice(null);
    setAdding(true);
    try {
      const created = await addWatchSource({
        kind: selectedOption.kind,
        tier: selectedOption.tier,
        target: cleanedTarget,
        label: label.trim() || undefined,
        enabled: true,
      });
      setSources((prev) => {
        const idx = prev.findIndex((s) => s.id === created.id);
        if (idx >= 0) {
          return prev.map((s) => (s.id === created.id ? created : s));
        }
        return [...prev, created];
      });
      setTarget('');
      setLabel('');
      setNotice(`Added "${created.label || created.target}".`);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setAdding(false);
    }
  };

  const officialSources = sources.filter((s) => s.tier === 'official');
  const communitySources = sources.filter((s) => s.tier === 'community');
  const redditAppsUrl = safeExternalUrl('https://www.reddit.com/prefs/apps');

  const renderSourceGroup = (title: string, description: string, list: WatchSource[]) => (
    <div className="space-y-3 rounded-[12px] border border-line bg-surface p-5">
      <div>
        <h3 className="font-serif text-[18px] font-medium text-ink">
          {title} ({list.length})
        </h3>
        <p className="text-[12px] text-ink-muted">{description}</p>
      </div>

      {list.length === 0 ? (
        <p className="text-[13px] text-ink-muted">None added yet.</p>
      ) : (
        <ul className="divide-y divide-line">
          {list.map((src) => (
            <li
              key={src.id}
              className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-1 last:pb-0"
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[14px] font-medium text-ink">
                    {src.label || src.target}
                  </span>
                  <Tag tone={sourceTierTone(src.tier)}>{KIND_LABELS[src.kind]}</Tag>
                  {src.proposed_by === 'system' && <Tag tone="stone">Suggested</Tag>}
                </div>
                <p className="break-all text-[12px] text-ink-secondary">{src.target}</p>
                {src.last_checked && (
                  <p className="text-[11px] text-ink-faint">
                    Last checked {formatDay(src.last_checked)}
                  </p>
                )}
              </div>

              <div className="flex shrink-0 items-center gap-2">
                {src.proposed_by === 'user' && (
                  <button
                    type="button"
                    disabled={deletingId === src.id}
                    onClick={() => void handleDelete(src)}
                    aria-label={`Remove ${src.label || src.target}`}
                    className="rounded-[8px] border border-line bg-surface px-2.5 py-1 text-[12px] font-medium text-ink-muted hover:bg-raised hover:text-ink disabled:opacity-40 transition-colors"
                  >
                    {deletingId === src.id ? 'Removing...' : 'Remove'}
                  </button>
                )}
                <button
                  type="button"
                  role="switch"
                  aria-checked={src.enabled}
                  aria-label={`${src.enabled ? 'Disable' : 'Enable'} ${src.label || src.target}`}
                  disabled={togglingId === src.id}
                  onClick={() => void handleToggle(src)}
                  className={`rounded-[8px] px-3 py-1 text-[12px] font-medium transition-colors disabled:opacity-40 ${
                    src.enabled
                      ? 'bg-accent text-on-accent'
                      : 'border border-line bg-surface text-ink-muted hover:bg-raised hover:text-ink'
                  }`}
                >
                  {src.enabled ? 'On' : 'Off'}
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );

  return (
    <section aria-labelledby="sources-heading" className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h2 id="sources-heading" className="font-serif text-[20px] font-medium text-ink">
            Field watch sources
          </h2>
          <p className="text-[14px] text-ink-muted">
            Official sources can propose plan updates. Community sources only inform and stay off
            until you turn them on.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void handleSuggest()}
            disabled={suggesting || Boolean(suggestJobId)}
            className="rounded-[8px] bg-accent px-4 py-2 text-[13px] font-medium text-on-accent hover:opacity-90 disabled:opacity-40 transition-opacity"
          >
            {suggesting ? 'Suggesting...' : 'Suggest sources for my plan'}
          </button>
          {onBack && (
            <button
              type="button"
              onClick={onBack}
              className="rounded-[8px] border border-line bg-surface px-3.5 py-2 text-[13px] font-medium text-ink hover:bg-raised transition-colors"
            >
              Back
            </button>
          )}
        </div>
      </header>

      {suggestJobId && (
        <JobProgress
          jobId={suggestJobId}
          title="Finding relevant official and community sources"
          compact
          onDone={() => void handleSuggestDone()}
          onSwitchProvider={onSwitchProvider}
        />
      )}

      {error && (
        <Banner
          tone="error"
          action={
            <button
              type="button"
              onClick={() => void loadAll()}
              className="rounded-[8px] border border-danger bg-surface px-2.5 py-1 text-[12px] font-medium text-danger hover:bg-danger-soft"
            >
              Retry
            </button>
          }
        >
          {error}
        </Banner>
      )}

      {notice && <Banner tone="success">{notice}</Banner>}

      {loading && sources.length === 0 ? (
        <div className="rounded-[12px] border border-line bg-surface p-5 text-[14px] text-ink-muted">
          Loading watch sources...
        </div>
      ) : (
        <div className="space-y-4">
          {renderSourceGroup(
            'Official',
            'Pinned exam guides, docs, GitHub releases, package registries, and saved postings.',
            officialSources,
          )}
          {renderSourceGroup(
            'Community',
            'Hacker News, RSS feeds, YouTube channels, plus opt-in Reddit and Telegram connectors.',
            communitySources,
          )}
        </div>
      )}

      <details className="rounded-[12px] border border-line bg-surface p-4">
        <summary className="cursor-pointer text-[15px] font-medium text-ink">
          Add a source
        </summary>
        <form onSubmit={(e) => void handleAddSource(e)} className="mt-3 space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="source-kind" className="block text-[12px] font-medium text-ink-muted">
                Source type
              </label>
              <select
                id="source-kind"
                value={kind}
                onChange={(e) => setKind(e.target.value as SourceKind)}
                className="mt-1 w-full rounded-[8px] border border-line bg-surface px-3 py-2 text-[14px] text-ink focus:border-accent focus:outline-none"
              >
                {SOURCE_KIND_OPTIONS.map((opt) => (
                  <option key={opt.kind} value={opt.kind}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="source-label" className="block text-[12px] font-medium text-ink-muted">
                Label <span className="font-normal text-ink-faint">(optional)</span>
              </label>
              <input
                id="source-label"
                type="text"
                value={label}
                onChange={(e) => setLabel(e.target.value)}
                placeholder="e.g. Data Engineering subreddit"
                className="mt-1 w-full rounded-[8px] border border-line bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label htmlFor="source-target" className="block text-[12px] font-medium text-ink-muted">
              Target
            </label>
            <input
              id="source-target"
              type="text"
              required
              value={target}
              onChange={(e) => setTarget(e.target.value)}
              placeholder={selectedOption.placeholder}
              className="mt-1 w-full rounded-[8px] border border-line bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
            />
            <p className="mt-1 text-[12px] text-ink-muted">{selectedOption.help}</p>
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={adding}
              className="rounded-[8px] bg-accent px-4 py-2 text-[13px] font-medium text-on-accent hover:opacity-90 disabled:opacity-40 transition-opacity"
            >
              {adding ? 'Adding...' : 'Add source'}
            </button>
          </div>
        </form>
      </details>

      <details className="rounded-[12px] border border-line bg-surface p-4">
        <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2 text-[15px] font-medium text-ink">
          <span>Connect Reddit (optional)</span>
          <Tag tone={setup?.reddit_configured ? 'sage' : 'stone'}>
            {setup?.reddit_configured ? 'Configured' : 'Not configured'}
          </Tag>
        </summary>
        <div className="mt-3 space-y-3">
          <ol className="list-decimal space-y-1.5 pl-4 text-[13px] leading-relaxed text-ink-secondary">
            <li>
              Visit{' '}
              {redditAppsUrl ? (
                <a
                  href={redditAppsUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-medium text-ink underline decoration-line underline-offset-2"
                >
                  reddit.com/prefs/apps ↗
                </a>
              ) : (
                'reddit.com/prefs/apps'
              )}{' '}
              and create a free <strong>script</strong> app (any name, redirect URI{' '}
              <code className="rounded-[4px] bg-raised px-1 py-0.5 text-[12px]">http://127.0.0.1:4321</code>).
            </li>
            <li>
              Add these environment variables to{' '}
              <code className="rounded-[4px] bg-raised px-1 py-0.5 text-[12px]">SIDEQUEST_HOME/.env</code>{' '}
              (default <code className="rounded-[4px] bg-raised px-1 py-0.5 text-[12px]">~/.sidequest/.env</code>)
              and restart Sidequest:
            </li>
          </ol>

          <pre className="overflow-x-auto rounded-[8px] border border-line bg-raised p-3 text-[12px] text-ink">
            {`REDDIT_CLIENT_ID=your_client_id
REDDIT_CLIENT_SECRET=your_client_secret
REDDIT_USERNAME=your_reddit_username
REDDIT_PASSWORD=your_reddit_password
REDDIT_USER_AGENT=sidequest/2.5 (by /u/your_reddit_username)`}
          </pre>

          <p className="rounded-[8px] border border-line bg-raised p-3 text-[12px] leading-relaxed text-ink-secondary">
            <span className="font-medium text-ink">Code-only rule:</span> Reddit posts are
            processed by local code only (link matching and keyword rules) and are{' '}
            <strong>never sent to any AI model</strong>.
          </p>
        </div>
      </details>

      <details className="rounded-[12px] border border-line bg-surface p-4">
        <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2 text-[15px] font-medium text-ink">
          <span>Connect Telegram (optional, advanced)</span>
          <div className="flex flex-wrap gap-1.5">
            <Tag tone="sage">Public channels ready</Tag>
            {setup && (
              <Tag tone={setup.telegram_session_present ? 'sage' : 'stone'}>
                {setup.telegram_session_present
                  ? 'Login session present'
                  : setup.telegram_login_available
                    ? 'Login available'
                    : 'Login not installed'}
              </Tag>
            )}
          </div>
        </summary>
        <div className="mt-3 space-y-3">
          <div className="space-y-2 text-[13px] leading-relaxed text-ink-secondary">
            <p>
              <strong className="font-medium text-ink">Public channels:</strong> need nothing extra.
              Add the channel username above and Sidequest reads the public web preview when robots
              allows.
            </p>
            <p>
              <strong className="font-medium text-ink">Joined channels:</strong> set{' '}
              <code className="rounded-[4px] bg-raised px-1 py-0.5 text-[12px]">TELEGRAM_API_ID</code> and{' '}
              <code className="rounded-[4px] bg-raised px-1 py-0.5 text-[12px]">TELEGRAM_API_HASH</code>,
              then run the read-only login helper once in your terminal:
            </p>
          </div>

          <pre className="overflow-x-auto rounded-[8px] border border-line bg-raised p-3 text-[12px] text-ink">
            uv run python -m sidequest.watch.telegram_login
          </pre>

          <Banner tone="warning">
            <span className="font-medium">Account risk note:</span> Reading joined channels via a
            personal Telegram session carries account and terms-of-service risk. Sidequest never
            sends messages, polls at most once every 6 hours, and saves the session locally with{' '}
            <code>0600</code> permissions — only enable joined-channel login if you are comfortable
            with that risk.
          </Banner>
        </div>
      </details>
    </section>
  );
}
