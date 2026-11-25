import { useCallback, useEffect, useState } from 'react';
import { actOnProposal, getErrorMessage, runWatch } from '../api/client';
import type { Proposal, ProposalAction, Signal, WeeklyBrief } from '../api/types';
import { formatShortDate } from '../utils/url';
import { JobProgress } from './JobProgress';
import { Tag } from './Tag';
import { proposalImpactTone, sourceTierTone } from './tagTones';

interface BriefDrawerProps {
  open: boolean;
  brief: WeeklyBrief | null;
  loading: boolean;
  error: string | null;
  onClose: () => void;
  onRefresh: () => Promise<void>;
  onPlanChanged: () => void;
  onOpenSources: () => void;
  onSwitchProvider: () => void;
}

const IMPACT_LABELS: Record<Proposal['impact'], string> = {
  hard: 'Action needed',
  replaces: 'Replacement',
  integrates: '15m update',
  fyi: 'FYI',
};

function resolveProposalSignalMeta(
  proposal: Proposal,
  brief: WeeklyBrief | null,
): { tier: 'official' | 'community'; count: number } {
  const signal: Signal | undefined =
    proposal.signal ??
    brief?.signals?.[proposal.signal_id] ??
    brief?.radar.find((s) => s.id === proposal.signal_id);

  const tier = proposal.tier ?? signal?.tier ?? (proposal.impact === 'hard' ? 'official' : 'community');
  const count = proposal.independent_sources ?? signal?.independent_sources ?? 1;
  return { tier, count };
}

export function BriefDrawer({
  open,
  brief,
  loading,
  error,
  onClose,
  onRefresh,
  onPlanChanged,
  onOpenSources,
  onSwitchProvider,
}: BriefDrawerProps) {
  const [watchJobId, setWatchJobId] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [actingId, setActingId] = useState<string | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);
  const [statusNote, setStatusNote] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  const handleCheckNow = async () => {
    setLocalError(null);
    setStatusNote(null);
    setChecking(true);
    try {
      const job = await runWatch(true);
      setWatchJobId(job.id);
    } catch (err) {
      setLocalError(getErrorMessage(err));
    } finally {
      setChecking(false);
    }
  };

  const handleWatchDone = useCallback(async () => {
    setWatchJobId(null);
    await onRefresh();
    setStatusNote('Field watch finished checking your sources.');
  }, [onRefresh]);

  const handleProposalAction = async (proposal: Proposal, action: ProposalAction) => {
    setLocalError(null);
    setStatusNote(null);
    setActingId(proposal.id);
    try {
      await actOnProposal(proposal.id, action);
      await onRefresh();
      if (action === 'accept') {
        setStatusNote(`Accepted "${proposal.title}". Your plan is updating.`);
        onPlanChanged();
      } else if (action === 'snooze') {
        setStatusNote(`Snoozed "${proposal.title}" for 7 days.`);
      } else {
        setStatusNote(`Declined "${proposal.title}". Hidden for 90 days.`);
      }
    } catch (err) {
      setLocalError(getErrorMessage(err));
    } finally {
      setActingId(null);
    }
  };

  if (!open) return null;

  const items = brief?.items ?? [];
  const radar = brief?.radar ?? [];
  const emptyMessage =
    brief?.message?.trim() || 'Nothing changed this week that affects your plan.';

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-ink/30"
      role="dialog"
      aria-modal="true"
      aria-labelledby="brief-drawer-heading"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-full w-full max-w-md flex-col border-l border-line bg-canvas shadow-lg">
        <header className="flex flex-wrap items-start justify-between gap-2 border-b border-line bg-surface px-4 py-3.5">
          <div>
            <h2 id="brief-drawer-heading" className="text-xl font-medium text-ink">
              Weekly brief
            </h2>
            <p className="text-xs text-ink-faint">
              {brief?.week_start
                ? `Week of ${formatShortDate(brief.week_start)}`
                : 'Field updates affecting your plan'}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close weekly brief"
            className="rounded-md border border-line bg-canvas px-2.5 py-1 text-xs font-medium text-ink-muted hover:bg-subtle hover:text-ink"
          >
            Close
          </button>
        </header>

        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-canvas px-4 py-2.5">
          <button
            type="button"
            onClick={() => void handleCheckNow()}
            disabled={checking || Boolean(watchJobId)}
            className="rounded-md border border-ink bg-ink px-3 py-1.5 text-xs font-medium text-canvas hover:opacity-90 disabled:opacity-45"
          >
            {checking ? 'Starting...' : 'Check now'}
          </button>
          <button
            type="button"
            onClick={() => {
              onClose();
              onOpenSources();
            }}
            className="rounded-md border border-line-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-subtle"
          >
            Manage sources
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-4 py-4">
          {watchJobId && (
            <JobProgress
              jobId={watchJobId}
              title="Checking field watch sources"
              onDone={() => void handleWatchDone()}
              onSwitchProvider={onSwitchProvider}
            />
          )}

          {(error || localError) && (
            <div
              role="alert"
              className="rounded-md border border-[#f2ccc9] bg-[#fbeae9] p-3 text-xs text-[#991b1b]"
            >
              {localError || error}
            </div>
          )}

          {statusNote && (
            <div
              role="status"
              className="rounded-md border border-[#cce4d6] bg-[#e7f3ec] p-3 text-xs text-[#1f5e3b]"
            >
              {statusNote}
            </div>
          )}

          {loading && !brief ? (
            <div className="rounded-lg border border-line bg-surface p-4 text-sm text-ink-muted">
              Loading your weekly brief...
            </div>
          ) : items.length === 0 ? (
            <div className="rounded-lg border border-line bg-surface p-4">
              <Tag tone="sage">All clear</Tag>
              <p className="mt-2 text-sm leading-relaxed text-ink">{emptyMessage}</p>
              <p className="mt-1 text-xs text-ink-faint">
                Stay on your current plan. Sidequest checks pinned official sources and any
                community sources you enable once a week.
              </p>
            </div>
          ) : (
            <ul className="space-y-3" aria-label="Brief proposals">
              {items.slice(0, 3).map((proposal) => {
                const { tier, count } = resolveProposalSignalMeta(proposal, brief);
                const busy = actingId === proposal.id;
                const tierLabel =
                  tier === 'official' ? 'Official' : `Community n=${count}`;

                return (
                  <li
                    key={proposal.id}
                    className="space-y-2.5 rounded-lg border border-line bg-surface p-4"
                  >
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Tag tone={sourceTierTone(tier)}>{tierLabel}</Tag>
                      <Tag tone={proposalImpactTone(proposal.impact)}>
                        {IMPACT_LABELS[proposal.impact]}
                      </Tag>
                      {proposal.status !== 'open' && (
                        <Tag tone="stone">{proposal.status}</Tag>
                      )}
                    </div>

                    <h3 className="text-base font-medium leading-snug text-ink">
                      {proposal.title}
                    </h3>

                    <p className="text-sm text-ink-muted">{proposal.plan_effect}</p>

                    {proposal.available_from && (
                      <p className="text-xs text-ink-faint">
                        Applies from {formatShortDate(proposal.available_from)}
                      </p>
                    )}

                    {proposal.status === 'open' && (
                      <div className="flex flex-wrap gap-2 pt-1">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleProposalAction(proposal, 'accept')}
                          className="rounded-md border border-ink bg-ink px-3 py-1 text-xs font-medium text-canvas hover:opacity-90 disabled:opacity-45"
                        >
                          Accept
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleProposalAction(proposal, 'snooze')}
                          className="rounded-md border border-line-strong bg-surface px-3 py-1 text-xs font-medium text-ink hover:bg-subtle disabled:opacity-45"
                        >
                          Snooze
                        </button>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleProposalAction(proposal, 'decline')}
                          className="rounded-md border border-line bg-canvas px-3 py-1 text-xs font-medium text-ink-muted hover:bg-subtle hover:text-ink disabled:opacity-45"
                        >
                          Decline
                        </button>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}

          {/* Collapsed Radar list */}
          <details className="rounded-lg border border-line bg-surface p-3.5">
            <summary className="cursor-pointer text-sm font-medium text-ink">
              Radar ({radar.length})
            </summary>
            <p className="mt-1.5 text-xs text-ink-faint">
              Early community chatter below the threshold to change your plan.
            </p>
            {radar.length === 0 ? (
              <p className="mt-2.5 text-xs text-ink-muted">No radar items this week.</p>
            ) : (
              <ul className="mt-3 space-y-2.5">
                {radar.map((sig) => (
                  <li
                    key={sig.id}
                    className="space-y-1 rounded-md border border-line bg-canvas/70 p-2.5 text-xs"
                  >
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Tag tone={sourceTierTone(sig.tier)}>
                        {sig.tier === 'official'
                          ? 'Official'
                          : `Community n=${sig.independent_sources}`}
                      </Tag>
                      <Tag tone="stone">{sig.event.replace('_', ' ')}</Tag>
                      {sig.platforms.length > 0 && (
                        <span className="text-ink-faint">{sig.platforms.join(', ')}</span>
                      )}
                    </div>
                    <p className="text-sm text-ink">
                      {sig.summary || `${sig.target_kind}: ${sig.target_id}`}
                    </p>
                    {(sig.agree > 0 || sig.disagree > 0) && (
                      <p className="text-[11px] text-ink-faint">
                        {sig.agree} agree · {sig.disagree} disagree
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </details>
        </div>
      </div>
    </div>
  );
}
