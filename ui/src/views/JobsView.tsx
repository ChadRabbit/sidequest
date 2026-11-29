import { useCallback, useEffect, useState } from 'react';
import {
  addPosting,
  createApplication,
  dismissAdvisory,
  extractPositioningKitFromJob,
  generatePositioningKit,
  getAdvisories,
  getErrorMessage,
  getPositioningKit,
  getTargets,
  updateApplication,
} from '../api/client';
import {
  APPLICATION_STATUS_LABELS,
  type Advisory,
  type ApplicationStatus,
  type Job,
  type PositioningKit,
  type TargetJob,
} from '../api/types';
import { Banner } from '../components/Banner';
import { TrailPattern } from '../components/brand/TrailPattern';
import { FitMeter } from '../components/FitMeter';
import { JobProgress } from '../components/JobProgress';
import { MarketNote } from '../components/MarketNote';
import { Modal } from '../components/Modal';
import { ProofStamp, Tag } from '../components/Tag';
import { applicationStatusTone, gapTypeTone } from '../components/tagTones';
import { GAP_LABEL, formatDay } from '../lib/labels';
import { loadDraft, navigate, saveDraft } from '../lib/router';

interface JobsViewProps {
  planVersion?: number | null;
  onOpenUpdates?: () => void;
  onSwitchProvider: () => void;
}

const PIPELINE_STATUSES: ApplicationStatus[] = [
  'saved',
  'applied',
  'screen',
  'interview',
  'offer',
  'rejected',
  'withdrawn',
];

const ADVISORY_ACTION_LABELS: Record<Advisory['action'], string> = {
  swap_blocks_to_positioning: 'Positioning focus',
  add_interview_prep: 'Interview prep',
  review_targets: 'Review targets',
  none: 'Note',
};

interface TargetJobCardProps {
  defaultExpanded?: boolean;
  target: TargetJob;
  onRefresh: () => Promise<void>;
  onSwitchProvider: () => void;
}

function TargetJobCard({
  target,
  onRefresh,
  onSwitchProvider,
  defaultExpanded = false,
}: TargetJobCardProps) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [showApplicationForm, setShowApplicationForm] = useState(Boolean(target.application));

  // Application form state
  const [status, setStatus] = useState<ApplicationStatus>(
    target.application?.status ?? 'saved',
  );
  const [appliedOn, setAppliedOn] = useState(target.application?.applied_on ?? '');
  const [notes, setNotes] = useState(target.application?.notes ?? '');
  const [topics, setTopics] = useState<string[]>(target.application?.topics ?? []);
  const [topicInput, setTopicInput] = useState('');
  const [savingApp, setSavingApp] = useState(false);
  const [appMessage, setAppMessage] = useState<string | null>(null);

  // Positioning kit state
  const [kit, setKit] = useState<PositioningKit | null>(null);
  const [kitLoading, setKitLoading] = useState(false);
  const [kitLoaded, setKitLoaded] = useState(false);
  const [kitJobId, setKitJobId] = useState<string | null>(null);
  const [generatingKit, setGeneratingKit] = useState(false);
  const [copiedBullets, setCopiedBullets] = useState(false);
  const [cardError, setCardError] = useState<string | null>(null);

  useEffect(() => {
    setStatus(target.application?.status ?? 'saved');
    setAppliedOn(target.application?.applied_on ?? '');
    setNotes(target.application?.notes ?? '');
    setTopics(target.application?.topics ?? []);
    if (target.application) {
      setShowApplicationForm(true);
    }
  }, [target.application]);

  const loadKit = useCallback(async () => {
    setKitLoading(true);
    setCardError(null);
    try {
      const existing = await getPositioningKit(target.posting_id);
      setKit(existing);
      setKitLoaded(true);
    } catch (err) {
      setCardError(getErrorMessage(err));
    } finally {
      setKitLoading(false);
    }
  }, [target.posting_id]);

  useEffect(() => {
    if (expanded && !kitLoaded && !kitLoading && target.has_kit) {
      void loadKit();
    }
  }, [expanded, kitLoaded, kitLoading, target.has_kit, loadKit]);

  const handleGenerateKit = async () => {
    setCardError(null);
    setGeneratingKit(true);
    try {
      const job = await generatePositioningKit(target.posting_id);
      setKitJobId(job.id);
    } catch (err) {
      setCardError(getErrorMessage(err));
    } finally {
      setGeneratingKit(false);
    }
  };

  const handleKitJobDone = useCallback(
    async (job: Job) => {
      setKitJobId(null);
      const fromJob = extractPositioningKitFromJob(job);
      if (fromJob) {
        setKit(fromJob);
        setKitLoaded(true);
      } else {
        await loadKit();
      }
      await onRefresh();
    },
    [loadKit, onRefresh],
  );

  const handleCopyBullets = async () => {
    if (!kit || kit.resume_bullets.length === 0) return;
    try {
      await navigator.clipboard.writeText(kit.resume_bullets.map((b) => `- ${b}`).join('\n'));
      setCopiedBullets(true);
      window.setTimeout(() => setCopiedBullets(false), 1800);
    } catch {
      // Clipboard may be restricted in non-secure contexts
    }
  };

  const handleTrackOrSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setCardError(null);
    setAppMessage(null);
    setSavingApp(true);
    try {
      if (!target.application) {
        await createApplication({
          posting_id: target.posting_id,
          status,
          applied_on: appliedOn || null,
          notes: notes.trim(),
          topics,
        });
        setAppMessage('Application tracked in your pipeline.');
      } else {
        await updateApplication(target.application.id, {
          status,
          applied_on: appliedOn || null,
          notes: notes.trim(),
          topics,
        });
        setAppMessage('Application updated.');
      }
      await onRefresh();
    } catch (err) {
      setCardError(getErrorMessage(err));
    } finally {
      setSavingApp(false);
    }
  };

  const handleAddTopic = () => {
    const cleaned = topicInput.trim();
    if (!cleaned) return;
    if (!topics.some((t) => t.toLowerCase() === cleaned.toLowerCase())) {
      setTopics((prev) => [...prev, cleaned]);
    }
    setTopicInput('');
  };

  const handleRemoveTopic = (topic: string) => {
    setTopics((prev) => prev.filter((t) => t !== topic));
  };

  const decoded = target.decoded;
  const mustDefended = decoded?.must_defended ?? 0;
  const mustTotal = decoded?.must_total ?? 0;
  const fitPct = mustTotal > 0 ? Math.round((mustDefended / mustTotal) * 100) : 0;

  const wordsToUse = Array.from(
    new Set(
      (decoded?.items ?? [])
        .map((it) => it.mirror_phrase?.trim())
        .filter((phrase): phrase is string => Boolean(phrase && phrase.length > 0)),
    ),
  );

  const unprovenMustHaves = (decoded?.items ?? [])
    .filter(
      (it) =>
        it.requirement.kind === 'must' &&
        (it.gap_type !== 'met' || it.proof === 'self_assessed'),
    )
    .map((it) => it.requirement.name);

  return (
    <article className="card-paper overflow-hidden text-ink">
      {/* Bold FitMeter Field Header */}
      {mustTotal > 0 ? (
        <FitMeter
          fitPercent={fitPct}
          provenCount={mustDefended}
          totalMust={mustTotal}
          missingSkills={unprovenMustHaves}
        />
      ) : (
        <div className="flex min-h-[44px] items-center justify-between border-b border-border bg-surface-muted px-5 py-2 text-[13px] font-medium text-ink-muted">
          <span>
            {target.status === 'decoding'
              ? 'Decoding requirements…'
              : 'No must-have requirements parsed yet'}
          </span>
        </div>
      )}

      <div className="space-y-4 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="type-h3 text-ink">
                {target.title || 'Saved posting'}
                {target.company ? ` · ${target.company}` : ''}
              </h3>
              {target.application ? (
                <Tag tone={applicationStatusTone(target.application.status)}>
                  {APPLICATION_STATUS_LABELS[target.application.status]}
                </Tag>
              ) : null}
            </div>

            {decoded?.match_line && (
              <p className="text-[14px] text-ink-muted">{decoded.match_line}</p>
            )}
          </div>

          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="btn-secondary min-h-[36px] shrink-0 px-3 text-[13px]"
          >
            {expanded ? 'Hide details' : 'Show details'}
          </button>
        </div>

        {cardError && <Banner tone="error">{cardError}</Banner>}

        {/* Expandable content */}
        {expanded && (
          <div className="space-y-5 border-t border-border pt-4">
            {/* Section 1: What they ask for */}
            <section aria-label="What they ask for" className="space-y-3">
              <h4 className="type-h3 text-ink">What they ask for</h4>

              {decoded && decoded.items.length > 0 ? (
                <div className="space-y-3 rounded-[var(--radius-md)] border border-border bg-surface-muted p-4">
                  <ul className="divide-y divide-border">
                    {decoded.items.map((item, idx) => (
                      <li key={idx} className="space-y-2 py-3 first:pt-0 last:pb-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-[14px] font-semibold text-ink">
                            {item.requirement.name}
                          </span>
                          <Tag tone={item.requirement.kind === 'must' ? 'stone' : 'amber'}>
                            {item.requirement.kind === 'must' ? 'Must' : 'Nice'}
                          </Tag>
                          <Tag tone={gapTypeTone(item.gap_type)}>
                            {GAP_LABEL[item.gap_type]}
                          </Tag>
                          <ProofStamp status={item.proof} size="sm" />
                        </div>

                        {!item.requirement.quote && (
                          <p className="text-[12px] text-ink-muted">
                            Inferred from the role; not quoted in the posting.
                          </p>
                        )}

                        {item.requirement.quote && (
                          <p className="text-[13px] leading-relaxed text-ink">
                            “{item.requirement.quote}”{' '}
                            <span className="text-[12px] text-ink-muted">
                              {item.quote_verified ? '(verified quote)' : '(paraphrased)'}
                            </span>
                          </p>
                        )}

                        {item.gap_type === 'unproven_claim' &&
                          (!item.module_ids || item.module_ids.length === 0) && (
                            <div className="text-[13px]">
                              <button
                                type="button"
                                onClick={() => navigate('plan')}
                                className="cursor-pointer font-medium text-accent underline underline-offset-2 hover:text-accent-hover"
                              >
                                Prove it with a quick Test out →
                              </button>
                            </div>
                          )}

                        {item.module_ids && item.module_ids.length > 0 && (
                          <div className="flex flex-wrap items-center gap-1.5 text-[13px] text-ink-muted">
                            <span>In your plan:</span>
                            <button
                              type="button"
                              onClick={() => navigate('plan')}
                              className="cursor-pointer font-medium text-ink underline decoration-border-strong underline-offset-2 hover:text-accent"
                            >
                              View module in plan →
                            </button>
                          </div>
                        )}
                      </li>
                    ))}
                  </ul>

                  {decoded.gates && decoded.gates.length > 0 && (
                    <div className="rounded-[var(--radius-sm)] border-l-4 border-warning bg-warning-bg p-3 text-[13px] text-warning-ink">
                      <span className="font-semibold">
                        Hard requirements (license or years of experience):{' '}
                      </span>
                      {decoded.gates.join(', ')}
                    </div>
                  )}

                  {wordsToUse.length > 0 && (
                    <div className="space-y-1.5 border-t border-border pt-3">
                      <p className="text-[12px] font-medium text-ink-muted">Words to use</p>
                      <div className="flex flex-wrap gap-1.5">
                        {wordsToUse.map((phrase) => (
                          <Tag key={phrase} tone="stone">
                            {phrase}
                          </Tag>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              ) : (
                <p className="text-[13px] text-ink-muted">
                  No decoded requirements available yet.
                </p>
              )}
            </section>

            {/* Section 2: Resume & interview kit */}
            <section
              aria-label="Resume and interview kit"
              className="space-y-3 rounded-[var(--radius-md)] border border-border bg-surface-muted p-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h4 className="type-h3 text-ink">Resume &amp; interview kit</h4>
                  <p className="text-[13px] text-ink-muted">
                    Grounded strictly in your Defended and Artifact-backed proof.
                  </p>
                </div>

                <button
                  type="button"
                  onClick={() => void handleGenerateKit()}
                  disabled={generatingKit || Boolean(kitJobId)}
                  className="btn-primary min-h-[38px] px-3.5 text-[13px]"
                >
                  {generatingKit
                    ? 'Starting...'
                    : kit
                      ? 'Regenerate kit'
                      : 'Generate positioning kit'}
                </button>
              </div>

              {kitJobId && (
                <JobProgress
                  jobId={kitJobId}
                  title="Drafting resume bullets and talking points"
                  onDone={(job) => void handleKitJobDone(job)}
                  onSwitchProvider={onSwitchProvider}
                />
              )}

              {kitLoading && !kit && (
                <p className="text-[13px] text-ink-muted">Checking for positioning kit...</p>
              )}

              {!kitLoading && !kit && !kitJobId && (
                <div className="space-y-2 text-[13px] text-ink-muted">
                  <p>
                    No positioning kit generated yet. Generate evidence-backed talking points and
                    tailored resume bullets.
                  </p>
                  {unprovenMustHaves.length > 0 && (
                    <div className="rounded-[var(--radius-sm)] border border-border bg-surface p-3 text-ink-muted">
                      <p className="font-semibold text-ink">
                        Must-haves still unproven for this posting:
                      </p>
                      <p className="mt-0.5">{unprovenMustHaves.join(', ')}</p>
                    </div>
                  )}
                </div>
              )}

              {kit && (
                <div className="space-y-3 border-t border-border pt-3">
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-[13px] font-semibold text-ink-muted">Resume bullets</p>
                      {kit.resume_bullets.length > 0 && (
                        <button
                          type="button"
                          onClick={() => void handleCopyBullets()}
                          className="cursor-pointer text-[13px] font-medium text-accent underline underline-offset-2 hover:text-accent-hover"
                        >
                          {copiedBullets ? 'Copied' : 'Copy bullets'}
                        </button>
                      )}
                    </div>
                    {kit.resume_bullets.length > 0 ? (
                      <ul className="list-disc space-y-1 pl-4 text-[14px] leading-relaxed text-ink">
                        {kit.resume_bullets.map((bullet, idx) => (
                          <li key={idx}>{bullet}</li>
                        ))}
                      </ul>
                    ) : (
                      <p className="text-[13px] text-ink-muted">
                        Defend more blocks to unlock evidence-backed resume bullets.
                      </p>
                    )}
                  </div>

                  <div className="space-y-1.5 border-t border-border pt-3">
                    <p className="text-[13px] font-semibold text-ink-muted">Talking points</p>
                    {kit.talking_points.length > 0 ? (
                      <ul className="list-disc space-y-1 pl-4 text-[14px] leading-relaxed text-ink">
                        {kit.talking_points.map((point, idx) => (
                          <li key={idx}>{point}</li>
                        ))}
                      </ul>
                    ) : (
                      <p className="text-[13px] text-ink-muted">No talking points generated yet.</p>
                    )}
                  </div>

                  {kit.words_to_use.length > 0 && (
                    <div className="space-y-1.5 border-t border-border pt-3">
                      <p className="text-[13px] font-semibold text-ink-muted">Words to use</p>
                      <div className="flex flex-wrap gap-1.5">
                        {kit.words_to_use.map((phrase) => (
                          <Tag key={phrase} tone="stone">
                            {phrase}
                          </Tag>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </section>

            {/* Section 3: Application */}
            <section aria-label="Application tracking" className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h4 className="type-h3 text-ink">Application</h4>
                {!showApplicationForm && (
                  <button
                    type="button"
                    onClick={() => setShowApplicationForm(true)}
                    className="btn-secondary min-h-[34px] px-3 text-[13px]"
                  >
                    Track application
                  </button>
                )}
              </div>

              {appMessage && <Banner tone="success">{appMessage}</Banner>}

              {showApplicationForm && (
                <form
                  onSubmit={(e) => void handleTrackOrSave(e)}
                  className="space-y-3 rounded-[var(--radius-md)] border border-border bg-surface-muted p-4"
                >
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    <div>
                      <label
                        htmlFor={`app-status-${target.posting_id}`}
                        className="block text-[13px] font-medium text-ink-muted"
                      >
                        Pipeline stage
                      </label>
                      <select
                        id={`app-status-${target.posting_id}`}
                        value={status}
                        onChange={(e) => setStatus(e.target.value as ApplicationStatus)}
                        className="mt-1 w-full rounded-[var(--radius-md)] border border-border-strong bg-surface px-3 py-2 text-[14px] text-ink focus:border-accent focus:outline-none"
                      >
                        {PIPELINE_STATUSES.map((st) => (
                          <option key={st} value={st}>
                            {APPLICATION_STATUS_LABELS[st]}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div>
                      <label
                        htmlFor={`app-date-${target.posting_id}`}
                        className="block text-[13px] font-medium text-ink-muted"
                      >
                        Applied on
                      </label>
                      <input
                        id={`app-date-${target.posting_id}`}
                        type="date"
                        value={appliedOn}
                        onChange={(e) => setAppliedOn(e.target.value)}
                        className="mt-1 w-full rounded-[var(--radius-md)] border border-border-strong bg-surface px-3 py-2 text-[14px] text-ink focus:border-accent focus:outline-none"
                      />
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <label
                      htmlFor={`app-topic-${target.posting_id}`}
                      className="block text-[13px] font-medium text-ink-muted"
                    >
                      Topics that came up (screens / interviews)
                    </label>
                    <div className="flex gap-2">
                      <input
                        id={`app-topic-${target.posting_id}`}
                        type="text"
                        value={topicInput}
                        onChange={(e) => setTopicInput(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') {
                            e.preventDefault();
                            handleAddTopic();
                          }
                        }}
                        placeholder="e.g. system design, SQL joins"
                        className="min-w-0 flex-1 rounded-[var(--radius-md)] border border-border-strong bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
                      />
                      <button
                        type="button"
                        onClick={handleAddTopic}
                        className="btn-secondary min-h-[38px] px-3.5 text-[13px]"
                      >
                        Add
                      </button>
                    </div>
                    {topics.length > 0 && (
                      <div className="flex flex-wrap gap-1.5 pt-1">
                        {topics.map((topic) => (
                          <span
                            key={topic}
                            className="inline-flex items-center gap-1 rounded-[var(--radius-sm)] border border-border bg-surface px-2.5 py-0.5 text-[12px] text-ink"
                          >
                            {topic}
                            <button
                              type="button"
                              onClick={() => handleRemoveTopic(topic)}
                              aria-label={`Remove topic ${topic}`}
                              className="ml-0.5 cursor-pointer text-ink-muted hover:text-ink"
                            >
                              ×
                            </button>
                          </span>
                        ))}
                      </div>
                    )}
                  </div>

                  <div>
                    <label
                      htmlFor={`app-notes-${target.posting_id}`}
                      className="block text-[13px] font-medium text-ink-muted"
                    >
                      Notes
                    </label>
                    <textarea
                      id={`app-notes-${target.posting_id}`}
                      rows={2}
                      value={notes}
                      onChange={(e) => setNotes(e.target.value)}
                      placeholder="Recruiter feedback, interview timeline, or prep notes."
                      className="mt-1 w-full rounded-[var(--radius-md)] border border-border-strong bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
                    />
                  </div>

                  <div className="flex justify-end gap-2">
                    <button
                      type="submit"
                      disabled={savingApp}
                      className="btn-primary min-h-[38px] px-4 text-[13px]"
                    >
                      {savingApp
                        ? 'Saving...'
                        : target.application
                          ? 'Save application'
                          : 'Track application'}
                    </button>
                  </div>
                </form>
              )}
            </section>
          </div>
        )}
      </div>
    </article>
  );
}

export function JobsView({
  planVersion,
  onOpenUpdates,
  onSwitchProvider,
}: JobsViewProps) {
  const [targets, setTargets] = useState<TargetJob[]>([]);
  const [advisories, setAdvisories] = useState<Advisory[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [updatesNotice, setUpdatesNotice] = useState<string | null>(null);

  const [statusFilter, setStatusFilter] = useState<ApplicationStatus | 'all'>('all');
  const [dismissingId, setDismissingId] = useState<string | null>(null);

  const [showAddModal, setShowAddModal] = useState(false);
  const [newTitle, setNewTitle] = useState(() => loadDraft('jobs_new_posting_title', ''));
  const [newCompany, setNewCompany] = useState(() =>
    loadDraft('jobs_new_posting_company', ''),
  );
  const [newUrl, setNewUrl] = useState(() => loadDraft('jobs_new_posting_url', ''));
  const [newText, setNewText] = useState(() => loadDraft('jobs_new_posting_text', ''));
  const [addingPosting, setAddingPosting] = useState(false);

  const [readingJobId, setReadingJobId] = useState<string | null>(null);

  const loadJobs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [targetsRes, advisoriesRes] = await Promise.all([
        getTargets(),
        getAdvisories(),
      ]);
      setTargets(targetsRes);
      setAdvisories(advisoriesRes);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadJobs();
  }, [loadJobs, planVersion]);

  const handleDismissAdvisory = async (advisoryId: string) => {
    setError(null);
    setDismissingId(advisoryId);
    try {
      await dismissAdvisory(advisoryId);
      setAdvisories((prev) =>
        prev.map((a) => (a.id === advisoryId ? { ...a, dismissed: true } : a)),
      );
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setDismissingId(null);
    }
  };

  const handleAddPosting = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newText.trim() && !newUrl.trim()) {
      setError('Paste the posting text or enter a public posting URL.');
      return;
    }
    setError(null);
    setNotice(null);
    setUpdatesNotice(null);
    setAddingPosting(true);
    try {
      const job = await addPosting({
        title: newTitle.trim() || undefined,
        company: newCompany.trim() || undefined,
        url: newUrl.trim() || undefined,
        text: newText.trim() || undefined,
      });

      setNewTitle('');
      setNewCompany('');
      setNewUrl('');
      setNewText('');
      saveDraft('jobs_new_posting_title', '');
      saveDraft('jobs_new_posting_company', '');
      saveDraft('jobs_new_posting_url', '');
      saveDraft('jobs_new_posting_text', '');
      setShowAddModal(false);

      setReadingJobId(job.id);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setAddingPosting(false);
    }
  };

  const handlePostingJobDone = useCallback(
    (job: Job) => {
      setReadingJobId(null);
      void loadJobs();

      const newSkills = Array.isArray(job.result?.new_skills)
        ? (job.result.new_skills as unknown[])
        : [];
      if (newSkills.length > 0) {
        setUpdatesNotice(
          `This job asks for ${newSkills.length} ${
            newSkills.length === 1 ? 'skill' : 'skills'
          } you don't have in your plan. Review them in Updates.`,
        );
      } else {
        setNotice('Target job processed and requirements decoded.');
      }
    },
    [loadJobs],
  );

  const openAdvisories = advisories.filter((a) => !a.dismissed);

  const filteredTargets =
    statusFilter === 'all'
      ? targets
      : targets.filter((t) => t.application?.status === statusFilter);

  const decodedTargets = targets.filter(
    (t) => t.decoded && t.decoded.must_total > 0,
  );
  const avgFit =
    decodedTargets.length > 0
      ? Math.round(
          decodedTargets.reduce((sum, t) => {
            const d = t.decoded!;
            return sum + (d.must_defended / d.must_total) * 100;
          }, 0) / decodedTargets.length,
        )
      : 0;

  return (
    <section aria-labelledby="jobs-heading" className="min-h-screen bg-ground text-ink">
      {/* Hero Moment — Full-bleed Atlas Cobalt Header */}
      <header className="relative overflow-hidden bg-field-cobalt px-5 py-6 text-on-cobalt lg:px-8 lg:py-7">
        <TrailPattern
          variant="contours"
          tone="cobalt"
          className="pointer-events-none absolute right-0 bottom-0 h-[210px] w-[300px] opacity-80"
        />

        <div className="relative z-10 mx-auto max-w-[1080px] space-y-5">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="space-y-1.5">
              <h1 id="jobs-heading" className="type-h1 text-on-cobalt">
                Target roles.
              </h1>
              <p className="text-[15px] text-on-cobalt-muted">
                Decoded requirements, resume kits, and your live application pipeline.
              </p>
            </div>

            <button
              type="button"
              onClick={() => setShowAddModal(true)}
              className="btn-primary"
            >
              + Add target job
            </button>
          </div>

          <div className="flex flex-wrap items-end gap-8 border-t border-field-cobalt-line pt-5">
            <div>
              <div className="num-display text-on-cobalt">{avgFit}%</div>
              <div className="mt-1 text-[13px] text-on-cobalt-muted">
                average must-have fit
              </div>
            </div>
            <div>
              <div className="num-display text-on-cobalt">{targets.length}</div>
              <div className="mt-1 text-[13px] text-on-cobalt-muted">
                {targets.length === 1 ? 'tracked role' : 'tracked roles'}
              </div>
            </div>
          </div>
        </div>
      </header>

      <div className="mx-auto max-w-[1080px] space-y-6 px-5 py-7 lg:px-8">
        {error && (
          <Banner
            tone="error"
            action={
              <button
                type="button"
                onClick={() => void loadJobs()}
                className="btn-secondary min-h-[34px] border-danger px-3 text-[12px] text-danger"
              >
                Retry
              </button>
            }
          >
            {error}
          </Banner>
        )}

        {notice && <Banner tone="success">{notice}</Banner>}

        {updatesNotice && (
          <Banner
            tone="info"
            action={
              onOpenUpdates && (
                <button
                  type="button"
                  onClick={onOpenUpdates}
                  className="btn-secondary min-h-[34px] px-3 text-[12px]"
                >
                  Review in Updates
                </button>
              )
            }
          >
            {updatesNotice}
          </Banner>
        )}

        <MarketNote />

        {readingJobId && (
          <div className="card-paper space-y-2 p-5">
            <div className="flex items-center gap-2">
              <span className="font-semibold text-ink">Reading…</span>
              <Tag tone="sky">Adding target job</Tag>
            </div>
            <JobProgress
              jobId={readingJobId}
              title="Analyzing target job requirements"
              onDone={handlePostingJobDone}
              onSwitchProvider={onSwitchProvider}
            />
          </div>
        )}

        {openAdvisories.length > 0 && (
          <section aria-label="Outcome advisories" className="space-y-3">
            {openAdvisories.map((adv) => (
              <div
                key={adv.id}
                className="flex flex-wrap items-start justify-between gap-3 rounded-[var(--radius-md)] border border-warning/30 border-l-4 border-l-warning bg-warning-bg p-4 text-warning-ink"
              >
                <div className="min-w-0 flex-1 space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <Tag tone="amber">{ADVISORY_ACTION_LABELS[adv.action]}</Tag>
                    <span className="num-ui text-[12px] text-warning-ink">
                      {formatDay(adv.created_at)}
                    </span>
                  </div>
                  <p className="text-[14px] leading-relaxed text-ink">{adv.text}</p>
                  {adv.action === 'review_targets' && (
                    <button
                      type="button"
                      onClick={() => navigate('jobs')}
                      className="cursor-pointer text-[13px] font-medium text-ink underline hover:text-accent"
                    >
                      Review target jobs →
                    </button>
                  )}
                  {(adv.action === 'swap_blocks_to_positioning' ||
                    adv.action === 'add_interview_prep') && (
                    <button
                      type="button"
                      onClick={() => navigate('plan')}
                      className="cursor-pointer text-[13px] font-medium text-ink underline hover:text-accent"
                    >
                      Review schedule &amp; interview prep in Plan →
                    </button>
                  )}
                </div>

                <button
                  type="button"
                  disabled={dismissingId === adv.id}
                  onClick={() => void handleDismissAdvisory(adv.id)}
                  className="btn-secondary min-h-[34px] shrink-0 border-warning px-3 text-[12px] text-warning-ink"
                >
                  Dismiss
                </button>
              </div>
            ))}
          </section>
        )}

        {/* Pipeline stage filter strip */}
        {targets.length > 0 && (
          <div
            className="flex flex-wrap items-center gap-2"
            role="group"
            aria-label="Filter target jobs by stage"
          >
            <button
              type="button"
              aria-pressed={statusFilter === 'all'}
              onClick={() => setStatusFilter('all')}
              className={`num-ui min-h-[34px] cursor-pointer rounded-[var(--radius-sm)] border px-3 text-[13px] transition-colors ${
                statusFilter === 'all'
                  ? 'border-border-strong bg-field-pine text-on-pine'
                  : 'border-border bg-surface text-ink-muted hover:bg-surface-muted hover:text-ink'
              }`}
            >
              All ({targets.length})
            </button>
            {PIPELINE_STATUSES.map((st) => {
              const count = targets.filter((t) => t.application?.status === st).length;
              if (count === 0 && statusFilter !== st) return null;
              return (
                <button
                  key={st}
                  type="button"
                  aria-pressed={statusFilter === st}
                  onClick={() => setStatusFilter(st)}
                  className={`num-ui min-h-[34px] cursor-pointer rounded-[var(--radius-sm)] border px-3 text-[13px] transition-colors ${
                    statusFilter === st
                      ? 'border-border-strong bg-field-pine text-on-pine'
                      : 'border-border bg-surface text-ink-muted hover:bg-surface-muted hover:text-ink'
                  }`}
                >
                  {APPLICATION_STATUS_LABELS[st]} ({count})
                </button>
              );
            })}
          </div>
        )}

        {/* Targets list */}
        {loading && targets.length === 0 ? (
          <div className="card-paper p-6 text-[15px] text-ink-muted">
            Loading target jobs...
          </div>
        ) : filteredTargets.length === 0 ? (
          <div className="card-paper space-y-3 p-6 text-[15px] text-ink-muted">
            <p>
              {targets.length === 0
                ? 'No target jobs saved yet. Click "+ Add target job" to add a posting by text or URL.'
                : 'No applications in this pipeline stage.'}
            </p>
            {targets.length === 0 && (
              <button
                type="button"
                onClick={() => setShowAddModal(true)}
                className="btn-primary"
              >
                + Add target job
              </button>
            )}
          </div>
        ) : (
          <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-2">
            {filteredTargets.map((target) => (
              <TargetJobCard
                key={target.posting_id}
                target={target}
                defaultExpanded={targets.length === 1}
                onRefresh={loadJobs}
                onSwitchProvider={onSwitchProvider}
              />
            ))}
          </div>
        )}
      </div>

      {/* Add target job Modal */}
      <Modal
        open={showAddModal}
        title="Add target job"
        onClose={() => setShowAddModal(false)}
      >
        <form onSubmit={(e) => void handleAddPosting(e)} className="space-y-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="modal-job-title"
                className="block text-[13px] font-medium text-ink-muted"
              >
                Role title <span className="font-normal">(optional)</span>
              </label>
              <input
                id="modal-job-title"
                type="text"
                value={newTitle}
                onChange={(e) => {
                  setNewTitle(e.target.value);
                  saveDraft('jobs_new_posting_title', e.target.value);
                }}
                placeholder="e.g. Staff Platform Engineer"
                className="mt-1 w-full rounded-[var(--radius-md)] border border-border-strong bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
              />
            </div>
            <div>
              <label
                htmlFor="modal-job-company"
                className="block text-[13px] font-medium text-ink-muted"
              >
                Company <span className="font-normal">(optional)</span>
              </label>
              <input
                id="modal-job-company"
                type="text"
                value={newCompany}
                onChange={(e) => {
                  setNewCompany(e.target.value);
                  saveDraft('jobs_new_posting_company', e.target.value);
                }}
                placeholder="e.g. Acme Cloud"
                className="mt-1 w-full rounded-[var(--radius-md)] border border-border-strong bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label
              htmlFor="modal-job-text"
              className="block text-[13px] font-medium text-ink-muted"
            >
              Posting text
            </label>
            <textarea
              id="modal-job-text"
              rows={6}
              value={newText}
              onChange={(e) => {
                setNewText(e.target.value);
                saveDraft('jobs_new_posting_text', e.target.value);
              }}
              placeholder="Paste the full job description here (responsibilities, requirements, qualifications)..."
              className="mt-1 w-full rounded-[var(--radius-md)] border border-border-strong bg-surface px-3 py-2 text-[14px] leading-relaxed text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
            />
          </div>

          <div>
            <label
              htmlFor="modal-job-url"
              className="block text-[13px] font-medium text-ink-muted"
            >
              Posting URL <span className="font-normal">(optional)</span>
            </label>
            <input
              id="modal-job-url"
              type="url"
              value={newUrl}
              onChange={(e) => {
                setNewUrl(e.target.value);
                saveDraft('jobs_new_posting_url', e.target.value);
              }}
              placeholder="https://company.com/careers/role"
              className="mt-1 w-full rounded-[var(--radius-md)] border border-border-strong bg-surface px-3 py-2 text-[14px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
            />
            <p className="mt-1 text-[12px] text-ink-muted">
              Not LinkedIn, Naukri or Indeed; paste the text instead.
            </p>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setShowAddModal(false)}
              className="btn-secondary"
            >
              Cancel
            </button>
            <button type="submit" disabled={addingPosting} className="btn-primary">
              {addingPosting ? 'Adding job...' : 'Save target job'}
            </button>
          </div>
        </form>
      </Modal>
    </section>
  );
}
