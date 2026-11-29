import { useCallback, useEffect, useState } from 'react';
import { actOnProposal, getErrorMessage, getHome, runWatch } from '../api/client';
import type { Proposal, ProposalAction, ProposalStatus, Signal, WeeklyBrief } from '../api/types';
import { formatDay, IMPACT_LABEL } from '../lib/labels';
import { navigate } from '../lib/router';
import { Banner } from './Banner';
import { JobProgress } from './JobProgress';
import { Tag } from './Tag';
import { proposalImpactTone, sourceTierTone } from './tagTones';

interface BriefDrawerProps {
  open: boolean;
  brief: WeeklyBrief | null;
  nextBoundary?: string | null;
  loading: boolean;
  error: string | null;
  onClose: () => void;
  onRefresh: () => Promise<void>;
  onPlanChanged: () => void;
  onOpenSources?: () => void;
  onSwitchProvider: () => void;
}

const DECIDED_STATUS_LABEL: Record<Exclude<ProposalStatus, 'open'>, string> = {
  accepted: 'Queued / applied',
  declined: 'Dismissed',
  snoozed: 'Snoozed',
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

function acceptLabel(proposal: Proposal, startLabel: string): string {
  if (proposal.impact === 'hard') return 'Fix now';
  if (proposal.impact === 'fyi') return 'Got it';
  return startLabel ? `Add from ${startLabel}` : 'Add next week';
}

function formatChatterSentence(sig: Signal): string {
  const count = Math.max(1, sig.independent_sources);
  const placeWord = count === 1 ? 'place' : 'places';
  const platforms = sig.platforms.length > 0 ? ` (${sig.platforms.join(', ')})` : '';
  return `Mentioned in ${count} community ${placeWord}${platforms}.`;
}

export function BriefDrawer({
  open,
  brief,
  nextBoundary,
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
  const [fetchedBoundary, setFetchedBoundary] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  useEffect(() => {
    if (!open || nextBoundary) return;
    let cancelled = false;
    void getHome()
      .then((home) => {
        if (!cancelled) {
          setFetchedBoundary(home.week?.next_boundary ?? null);
        }
      })
      .catch(() => {
        // Optional fallback; boundary line degrades gracefully.
      });
    return () => {
      cancelled = true;
    };
  }, [open, nextBoundary]);

  const effectiveBoundary = nextBoundary || fetchedBoundary || '';
  const boundaryLabel = effectiveBoundary ? formatDay(effectiveBoundary) : 'next Monday';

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
    onPlanChanged();
    setStatusNote('Finished checking your sources.');
  }, [onRefresh, onPlanChanged]);

  const handleProposalAction = async (proposal: Proposal, action: ProposalAction) => {
    setLocalError(null);
    setStatusNote(null);
    setActingId(proposal.id);
    try {
      await actOnProposal(proposal.id, action);
      await onRefresh();
      onPlanChanged();
      const startIso = proposal.available_from || effectiveBoundary;
      const startLabel = startIso ? formatDay(startIso) : boundaryLabel;

      if (action === 'accept') {
        if (proposal.impact === 'hard') {
          setStatusNote(`Applied "${proposal.title}".`);
        } else if (proposal.impact === 'fyi') {
          setStatusNote(`Noted "${proposal.title}".`);
        } else {
          setStatusNote(`Queued. Starts ${startLabel}; this week stays as it is.`);
        }
      } else if (action === 'snooze') {
        setStatusNote(`Set aside "${proposal.title}". We will check again next week.`);
      } else {
        setStatusNote(`Dismissed "${proposal.title}". Hidden for 90 days.`);
      }
    } catch (err) {
      setLocalError(getErrorMessage(err));
    } finally {
      setActingId(null);
    }
  };

  const handleManageSources = () => {
    onClose();
    if (onOpenSources) {
      onOpenSources();
    } else {
      navigate('settings', 'sources');
    }
  };

  if (!open) return null;

  const items = brief?.items ?? [];
  const openProposals = items.filter((p) => p.status === 'open');
  const decidedProposals = items.filter((p) => p.status !== 'open');
  const radar = brief?.radar ?? [];
  const emptyMessage =
    brief?.message?.trim() || 'Nothing changed this week that affects your plan.';

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-[#121614]/45"
      role="dialog"
      aria-modal="true"
      aria-labelledby="updates-drawer-heading"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="anim-drawer-enter flex h-full w-full max-w-[420px] flex-col border-l-2 border-border-strong bg-surface">
        {/* Compact Ochre Sun header */}
        <header className="flex items-center justify-between gap-3 bg-field-ochre px-5 py-4 text-on-ochre">
          <div>
            <h2 id="updates-drawer-heading" className="type-h3">
              Trail updates
            </h2>
            <p className="text-[13px] text-on-ochre-muted">
              {brief?.week_start
                ? `Week of ${formatDay(brief.week_start)}`
                : 'Weekly field updates'}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close updates"
            className="min-h-[36px] cursor-pointer rounded-[var(--radius-sm)] border border-[#161A18] bg-[#FFFDF9] px-3 text-[13px] font-medium text-[#161A18] transition-colors hover:bg-[#F6F2E9]"
          >
            Close
          </button>
        </header>

        <div className="border-b border-border bg-surface-muted px-5 py-3.5 text-[13px] leading-relaxed text-ink">
          <p>
            Your current week never changes. Updates you accept start on{' '}
            <span className="font-semibold">{boundaryLabel}</span>; at most one swap and one small
            addition per week.
          </p>
          <p className="mt-1 text-[12px] text-ink-muted">
            Urgent fixes (such as a dead link or closed posting) are the only exception and say so.
          </p>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-surface px-5 py-3">
          <button
            type="button"
            onClick={() => void handleCheckNow()}
            disabled={checking || Boolean(watchJobId)}
            className="btn-primary min-h-[38px] px-4 text-[13px]"
          >
            {checking ? 'Starting...' : 'Check now'}
          </button>
          <button
            type="button"
            onClick={handleManageSources}
            className="btn-secondary min-h-[38px] px-3.5 text-[13px]"
          >
            Manage sources
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-5">
          {watchJobId && (
            <JobProgress
              jobId={watchJobId}
              title="Checking field watch sources"
              compact
              onDone={() => void handleWatchDone()}
              onSwitchProvider={onSwitchProvider}
            />
          )}

          {(error || localError) && (
            <Banner
              tone="error"
              action={
                !localError && (
                  <button
                    type="button"
                    onClick={() => void onRefresh()}
                    className="btn-secondary min-h-[32px] border-danger px-2.5 text-[12px] text-danger"
                  >
                    Retry
                  </button>
                )
              }
            >
              {localError || error}
            </Banner>
          )}

          {statusNote && <Banner tone="success">{statusNote}</Banner>}

          {loading && !brief ? (
            <div className="card-paper p-4 text-[14px] text-ink-muted">
              Loading updates...
            </div>
          ) : openProposals.length === 0 ? (
            <div className="card-paper space-y-2.5 p-5">
              <Tag tone="sage">All clear</Tag>
              <p className="text-[14px] leading-relaxed text-ink">{emptyMessage}</p>
            </div>
          ) : (
            <ul className="divide-y divide-border rounded-[var(--radius-lg)] border border-border bg-surface" aria-label="Open updates">
              {openProposals.map((proposal) => {
                const { tier, count } = resolveProposalSignalMeta(proposal, brief);
                const busy = actingId === proposal.id;
                const tierLabel =
                  tier === 'official'
                    ? 'Official'
                    : `Community (${count} ${count === 1 ? 'source' : 'sources'})`;
                const startIso = proposal.available_from || effectiveBoundary;
                const startLabel = startIso ? formatDay(startIso) : '';

                return (
                  <li
                    key={proposal.id}
                    className="space-y-2.5 border-l-4 border-l-accent p-4 first:rounded-tl-[var(--radius-lg)] last:rounded-bl-[var(--radius-lg)]"
                  >
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Tag tone={sourceTierTone(tier)}>{tierLabel}</Tag>
                      <Tag tone={proposalImpactTone(proposal.impact)}>
                        {IMPACT_LABEL[proposal.impact]}
                      </Tag>
                    </div>

                    <h3 className="text-[15px] font-semibold leading-snug text-ink">
                      {proposal.title}
                    </h3>

                    <p className="text-[13px] leading-relaxed text-ink-muted">{proposal.plan_effect}</p>

                    <div className="flex flex-wrap gap-2 pt-1">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleProposalAction(proposal, 'accept')}
                        className="btn-primary min-h-[34px] px-3 text-[12px]"
                      >
                        {acceptLabel(proposal, startLabel)}
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleProposalAction(proposal, 'snooze')}
                        className="btn-secondary min-h-[34px] px-3 text-[12px]"
                      >
                        Not now
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleProposalAction(proposal, 'decline')}
                        className="min-h-[34px] cursor-pointer rounded-[var(--radius-sm)] border border-border bg-surface px-3 text-[12px] font-medium text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink disabled:opacity-40"
                      >
                        No thanks
                      </button>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}

          {decidedProposals.length > 0 && (
            <details className="card-paper p-4">
              <summary className="cursor-pointer text-[14px] font-medium text-ink-muted hover:text-ink">
                Decided (<span className="num-ui">{decidedProposals.length}</span>)
              </summary>
              <ul className="mt-3 space-y-2.5">
                {decidedProposals.map((proposal) => {
                  const statusWord =
                    proposal.status === 'open'
                      ? 'Open'
                      : DECIDED_STATUS_LABEL[proposal.status];
                  return (
                    <li
                      key={proposal.id}
                      className="space-y-1 rounded-[var(--radius-md)] bg-surface-muted p-3 text-[13px] text-ink-muted"
                    >
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Tag tone="stone">{statusWord}</Tag>
                        <Tag tone={proposalImpactTone(proposal.impact)}>
                          {IMPACT_LABEL[proposal.impact]}
                        </Tag>
                      </div>
                      <p className="text-[14px] font-medium text-ink">{proposal.title}</p>
                      <p className="text-ink-muted">{proposal.plan_effect}</p>
                    </li>
                  );
                })}
              </ul>
            </details>
          )}

          <details className="card-paper p-4">
            <summary className="cursor-pointer text-[14px] font-medium text-ink-muted hover:text-ink">
              Community chatter (not verified) (<span className="num-ui">{radar.length}</span>)
            </summary>
            <p className="mt-1.5 text-[12px] text-ink-muted">
              Early discussions from community sources. Not enough to change your plan.
            </p>
            {radar.length === 0 ? (
              <p className="mt-2.5 text-[13px] text-ink-muted">No community chatter this week.</p>
            ) : (
              <ul className="mt-3 space-y-2.5">
                {radar.map((sig) => (
                  <li
                    key={sig.id}
                    className="space-y-1 rounded-[var(--radius-md)] bg-surface-muted p-3 text-[13px] text-ink-muted"
                  >
                    <p className="text-[14px] text-ink">
                      {sig.summary || formatChatterSentence(sig)}
                    </p>
                    {sig.summary && (
                      <p className="text-[12px] text-ink-muted">{formatChatterSentence(sig)}</p>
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
