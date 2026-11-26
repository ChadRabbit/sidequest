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
import { JobProgress } from '../components/JobProgress';
import { Modal } from '../components/Modal';
import { Tag } from '../components/Tag';
import {
  applicationStatusTone,
  gapTypeTone,
  proofStatusTone,
} from '../components/tagTones';
import { GAP_LABEL, PROOF_LABEL, formatDay } from '../lib/labels';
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

function TargetJobCard({ target, onRefresh, onSwitchProvider, defaultExpanded = false }: TargetJobCardProps) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const [showApplicationForm, setShowApplicationForm] = useState(Boolean(target.application));

  // Application form state
  const [status, setStatus] = useState<ApplicationStatus>(target.application?.status ?? 'saved');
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
    .filter((it) => it.requirement.kind === 'must' && (it.gap_type !== 'met' || it.proof === 'self_assessed'))
    .map((it) => it.requirement.name);

  return (
    <article className="space-y-3 rounded-lg border border-line bg-surface p-4 text-ink">
      {/* Top summary row: Title, company, stage pill, match line, fit bar */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-serif text-base font-medium text-ink">
              {target.title || 'Saved posting'}
              {target.company ? ` · ${target.company}` : ''}
            </h3>
            {target.application ? (
              <Tag tone={applicationStatusTone(target.application.status)}>
                {APPLICATION_STATUS_LABELS[target.application.status]}
              </Tag>
            ) : (
              <Tag tone="stone">Application not started</Tag>
            )}
          </div>

          {decoded?.match_line && (
            <p className="text-xs text-ink-muted">{decoded.match_line}</p>
          )}

          {/* Fit bar: must-haves proven / total */}
          {mustTotal > 0 && (
            <div className="flex items-center gap-2 pt-1 text-xs text-ink-muted">
              <span>
                {mustDefended} of {mustTotal} must-haves proven
              </span>
              <div
                className="h-1.5 w-24 overflow-hidden rounded-full bg-subtle"
                role="progressbar"
                aria-valuenow={fitPct}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-label="Must-haves proven fit"
              >
                <div
                  className="h-full bg-ink transition-all"
                  style={{ width: `${fitPct}%` }}
                />
              </div>
              <span className="tabular-nums text-[11px] text-ink-faint">{fitPct}%</span>
            </div>
          )}
        </div>

        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="rounded-md border border-line bg-canvas px-3 py-1.5 text-xs font-medium text-ink hover:bg-subtle"
        >
          {expanded ? 'Collapse' : 'Expand details'}
        </button>
      </div>

      {cardError && <Banner tone="error">{cardError}</Banner>}

      {/* Expandable content: What they ask for / Resume & interview kit / Application */}
      {expanded && (
        <div className="space-y-4 border-t border-line pt-4">
          {/* Section 1: What they ask for */}
          <section aria-label="What they ask for" className="space-y-3">
            <h4 className="font-serif text-sm font-medium text-ink">What they ask for</h4>

            {decoded && decoded.items.length > 0 ? (
              <div className="space-y-2 rounded-md border border-line bg-canvas/60 p-3">
                <ul className="divide-y divide-line">
                  {decoded.items.map((item, idx) => (
                    <li key={idx} className="space-y-1.5 py-2.5 first:pt-0 last:pb-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-sm font-medium text-ink">
                          {item.requirement.name}
                        </span>
                        <Tag tone={item.requirement.kind === 'must' ? 'stone' : 'amber'}>
                          {item.requirement.kind === 'must' ? 'Must' : 'Nice'}
                        </Tag>
                        <Tag tone={gapTypeTone(item.gap_type)}>
                          {GAP_LABEL[item.gap_type]}
                        </Tag>
                        <Tag tone={proofStatusTone(item.proof)}>
                          {PROOF_LABEL[item.proof]}
                        </Tag>
                      </div>

                      {!item.requirement.quote && (
                        <p className="text-[11px] text-ink-faint">
                          Inferred from the role; not quoted in the posting.
                        </p>
                      )}

                      {item.requirement.quote && (
                        <p className="text-xs leading-relaxed text-ink-muted">
                          “{item.requirement.quote}”{' '}
                          <span className="text-[11px] text-ink-faint">
                            {item.quote_verified ? '(verified quote)' : '(paraphrased)'}
                          </span>
                        </p>
                      )}

                      {item.gap_type === 'unproven_claim' && (!item.module_ids || item.module_ids.length === 0) && (
                        <div className="text-xs text-ink-faint">
                          <button
                            type="button"
                            onClick={() => navigate('plan')}
                            className="font-medium text-ink underline decoration-line-strong underline-offset-2 hover:text-ink-muted"
                          >
                            Prove it with a quick Test out →
                          </button>
                        </div>
                      )}

                      {item.module_ids && item.module_ids.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1 text-xs text-ink-faint">
                          <span>In your plan:</span>
                          <button
                            type="button"
                            onClick={() => navigate('plan')}
                            className="font-medium text-ink underline decoration-line-strong underline-offset-2 hover:text-ink-muted"
                          >
                            View module in plan →
                          </button>
                        </div>
                      )}
                    </li>
                  ))}
                </ul>

                {decoded.gates && decoded.gates.length > 0 && (
                  <div className="mt-2 rounded-md border border-[#f0dfb8] bg-[#fbf3e1] p-2.5 text-xs text-[#7a5410]">
                    <span className="font-medium">Hard requirements (license or years of experience): </span>
                    {decoded.gates.join(', ')}
                  </div>
                )}

                {wordsToUse.length > 0 && (
                  <div className="space-y-1 border-t border-line pt-2">
                    <p className="text-[11px] font-medium uppercase tracking-wide text-ink-faint">
                      Words to use
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {wordsToUse.map((phrase) => (
                        <Tag key={phrase} tone="sage">
                          {phrase}
                        </Tag>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <p className="text-xs text-ink-muted">No decoded requirements available yet.</p>
            )}
          </section>

          {/* Section 2: Resume & interview kit */}
          <section
            aria-label="Resume and interview kit"
            className="space-y-3 rounded-md border border-line bg-canvas/60 p-3"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h4 className="font-serif text-sm font-medium text-ink">
                  Resume & interview kit
                </h4>
                <p className="text-xs text-ink-muted">
                  Grounded strictly in your Defended and Artifact-backed proof.
                </p>
              </div>

              <button
                type="button"
                onClick={() => void handleGenerateKit()}
                disabled={generatingKit || Boolean(kitJobId)}
                className="rounded-md border border-ink bg-ink px-3 py-1 text-xs font-medium text-canvas hover:opacity-90 disabled:opacity-45"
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
              <p className="text-xs text-ink-muted">Checking for positioning kit...</p>
            )}

            {!kitLoading && !kit && !kitJobId && (
              <div className="space-y-2 text-xs text-ink-muted">
                <p>
                  No positioning kit generated yet. Generate evidence-backed talking points and
                  tailored resume bullets.
                </p>
                {unprovenMustHaves.length > 0 && (
                  <div className="rounded border border-line bg-surface p-2.5 text-ink-faint">
                    <p className="font-medium text-ink-muted">
                      Must-haves still unproven for this posting:
                    </p>
                    <p className="mt-0.5">{unprovenMustHaves.join(', ')}</p>
                  </div>
                )}
              </div>
            )}

            {kit && (
              <div className="space-y-3 border-t border-line pt-3">
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-[11px] font-medium uppercase tracking-wide text-ink-faint">
                      Resume bullets
                    </p>
                    {kit.resume_bullets.length > 0 && (
                      <button
                        type="button"
                        onClick={() => void handleCopyBullets()}
                        className="text-xs text-ink-muted underline hover:text-ink"
                      >
                        {copiedBullets ? 'Copied' : 'Copy bullets'}
                      </button>
                    )}
                  </div>
                  {kit.resume_bullets.length > 0 ? (
                    <ul className="list-disc space-y-1 pl-4 text-xs leading-relaxed text-ink">
                      {kit.resume_bullets.map((bullet, idx) => (
                        <li key={idx}>{bullet}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-xs text-ink-faint">
                      Defend more blocks to unlock evidence-backed resume bullets.
                    </p>
                  )}
                </div>

                <div className="space-y-1.5 border-t border-line pt-2">
                  <p className="text-[11px] font-medium uppercase tracking-wide text-ink-faint">
                    Talking points
                  </p>
                  {kit.talking_points.length > 0 ? (
                    <ul className="list-disc space-y-1 pl-4 text-xs leading-relaxed text-ink">
                      {kit.talking_points.map((point, idx) => (
                        <li key={idx}>{point}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-xs text-ink-faint">No talking points generated yet.</p>
                  )}
                </div>

                {kit.words_to_use.length > 0 && (
                  <div className="space-y-1 border-t border-line pt-2">
                    <p className="text-[11px] font-medium uppercase tracking-wide text-ink-faint">
                      Words to use
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {kit.words_to_use.map((phrase) => (
                        <Tag key={phrase} tone="sage">
                          {phrase}
                        </Tag>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </section>

          {/* Section 3: Application (collapsed until Track application) */}
          <section aria-label="Application tracking" className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h4 className="font-serif text-sm font-medium text-ink">Application</h4>
              {!showApplicationForm && (
                <button
                  type="button"
                  onClick={() => setShowApplicationForm(true)}
                  className="rounded-md border border-line-strong bg-surface px-2.5 py-1 text-xs font-medium text-ink hover:bg-subtle"
                >
                  Track application
                </button>
              )}
            </div>

            {appMessage && <Banner tone="success">{appMessage}</Banner>}

            {showApplicationForm && (
              <form
                onSubmit={(e) => void handleTrackOrSave(e)}
                className="space-y-3 rounded-md border border-line bg-canvas/70 p-3"
              >
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label
                      htmlFor={`app-status-${target.posting_id}`}
                      className="block text-xs font-medium text-ink-muted"
                    >
                      Pipeline stage
                    </label>
                    <select
                      id={`app-status-${target.posting_id}`}
                      value={status}
                      onChange={(e) => setStatus(e.target.value as ApplicationStatus)}
                      className="mt-1 w-full rounded-md border border-line-strong bg-surface px-2.5 py-1.5 text-sm text-ink"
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
                      className="block text-xs font-medium text-ink-muted"
                    >
                      Applied on
                    </label>
                    <input
                      id={`app-date-${target.posting_id}`}
                      type="date"
                      value={appliedOn}
                      onChange={(e) => setAppliedOn(e.target.value)}
                      className="mt-1 w-full rounded-md border border-line-strong bg-surface px-2.5 py-1.5 text-sm text-ink"
                    />
                  </div>
                </div>

                <div className="space-y-1.5">
                  <label
                    htmlFor={`app-topic-${target.posting_id}`}
                    className="block text-xs font-medium text-ink-muted"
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
                      className="min-w-0 flex-1 rounded-md border border-line-strong bg-surface px-2.5 py-1.5 text-sm text-ink placeholder:text-ink-faint"
                    />
                    <button
                      type="button"
                      onClick={handleAddTopic}
                      className="rounded-md border border-line-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-subtle"
                    >
                      Add
                    </button>
                  </div>
                  {topics.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {topics.map((topic) => (
                        <span
                          key={topic}
                          className="inline-flex items-center gap-1 rounded-full border border-line-strong bg-surface px-2.5 py-0.5 text-xs text-ink"
                        >
                          {topic}
                          <button
                            type="button"
                            onClick={() => handleRemoveTopic(topic)}
                            aria-label={`Remove topic ${topic}`}
                            className="ml-0.5 text-ink-faint hover:text-ink"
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
                    className="block text-xs font-medium text-ink-muted"
                  >
                    Notes
                  </label>
                  <textarea
                    id={`app-notes-${target.posting_id}`}
                    rows={2}
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    placeholder="Recruiter feedback, interview timeline, or prep notes."
                    className="mt-1 w-full rounded-md border border-line-strong bg-surface px-2.5 py-1.5 text-sm text-ink placeholder:text-ink-faint"
                  />
                </div>

                <div className="flex justify-end gap-2">
                  <button
                    type="submit"
                    disabled={savingApp}
                    className="rounded-md border border-ink bg-ink px-3.5 py-1.5 text-xs font-medium text-canvas hover:opacity-90 disabled:opacity-45"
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
    </article>
  );
}

export function JobsView({ planVersion, onOpenUpdates, onSwitchProvider }: JobsViewProps) {
  const [targets, setTargets] = useState<TargetJob[]>([]);
  const [advisories, setAdvisories] = useState<Advisory[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [updatesNotice, setUpdatesNotice] = useState<string | null>(null);

  const [statusFilter, setStatusFilter] = useState<ApplicationStatus | 'all'>('all');
  const [dismissingId, setDismissingId] = useState<string | null>(null);

  // Add target job modal state & drafts
  const [showAddModal, setShowAddModal] = useState(false);
  const [newTitle, setNewTitle] = useState(() => loadDraft('jobs_new_posting_title', ''));
  const [newCompany, setNewCompany] = useState(() => loadDraft('jobs_new_posting_company', ''));
  const [newUrl, setNewUrl] = useState(() => loadDraft('jobs_new_posting_url', ''));
  const [newText, setNewText] = useState(() => loadDraft('jobs_new_posting_text', ''));
  const [addingPosting, setAddingPosting] = useState(false);

  // JobProgress state for newly added posting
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

      // Clear form and drafts
      setNewTitle('');
      setNewCompany('');
      setNewUrl('');
      setNewText('');
      saveDraft('jobs_new_posting_title', '');
      saveDraft('jobs_new_posting_company', '');
      saveDraft('jobs_new_posting_url', '');
      saveDraft('jobs_new_posting_text', '');
      setShowAddModal(false);

      // Start Reading… progress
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

      // Check if job created proposals / new skills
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

  // Filter targets by application status if selected
  const filteredTargets =
    statusFilter === 'all'
      ? targets
      : targets.filter((t) => t.application?.status === statusFilter);

  return (
    <section aria-labelledby="jobs-heading" className="space-y-6 text-ink">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h1 id="jobs-heading" className="font-serif text-2xl font-medium text-ink">
            Jobs
          </h1>
          <p className="text-sm text-ink-muted">
            Target postings, decoded requirements, interview kit, and application pipeline.
          </p>
        </div>

        <button
          type="button"
          onClick={() => setShowAddModal(true)}
          className="rounded-md border border-ink bg-ink px-3.5 py-1.5 text-xs font-medium text-canvas hover:opacity-90"
        >
          + Add target job
        </button>
      </header>

      {/* Errors with Retry (no silent empty state) */}
      {error && (
        <Banner
          tone="error"
          action={
            <button
              type="button"
              onClick={() => void loadJobs()}
              className="rounded-md border border-[#991b1b] bg-surface px-3 py-1 text-xs font-medium text-[#991b1b] hover:bg-canvas"
            >
              Retry
            </button>
          }
        >
          {error}
        </Banner>
      )}

      {notice && <Banner tone="success">{notice}</Banner>}

      {/* New skills from added posting banner with button calling onOpenUpdates */}
      {updatesNotice && (
        <Banner
          tone="info"
          action={
            onOpenUpdates && (
              <button
                type="button"
                onClick={onOpenUpdates}
                className="rounded-md border border-[#cfe0ef] bg-surface px-3 py-1 text-xs font-medium text-[#1e4466] hover:bg-canvas"
              >
                Review in Updates
              </button>
            )
          }
        >
          {updatesNotice}
        </Banner>
      )}

      {/* Reading… card while addPosting job runs */}
      {readingJobId && (
        <div className="space-y-2 rounded-lg border border-line-strong bg-surface p-4">
          <div className="flex items-center gap-2">
            <span className="font-medium text-ink">Reading…</span>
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

      {/* Advisories with plain action links (navigate) and Dismiss */}
      {openAdvisories.length > 0 && (
        <section aria-label="Outcome advisories" className="space-y-2.5">
          {openAdvisories.map((adv) => (
            <div
              key={adv.id}
              className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-[#f2dca8] bg-[#fdf3df] p-4 text-[#854d0e]"
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <Tag tone="amber">{ADVISORY_ACTION_LABELS[adv.action]}</Tag>
                  <span className="text-[11px] text-[#854d0e]">
                    {formatDay(adv.created_at)}
                  </span>
                </div>
                <p className="text-sm leading-relaxed">{adv.text}</p>
                {adv.action === 'review_targets' && (
                  <button
                    type="button"
                    onClick={() => navigate('jobs')}
                    className="text-xs font-medium underline hover:opacity-80"
                  >
                    Review target jobs →
                  </button>
                )}
                {(adv.action === 'swap_blocks_to_positioning' ||
                  adv.action === 'add_interview_prep') && (
                  <button
                    type="button"
                    onClick={() => navigate('plan')}
                    className="text-xs font-medium underline hover:opacity-80"
                  >
                    Review schedule & interview prep in Plan →
                  </button>
                )}
              </div>

              <button
                type="button"
                disabled={dismissingId === adv.id}
                onClick={() => void handleDismissAdvisory(adv.id)}
                className="shrink-0 rounded-md border border-[#854d0e] bg-surface px-2.5 py-1 text-xs font-medium text-[#854d0e] hover:bg-canvas disabled:opacity-45"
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
          className="flex flex-wrap items-center gap-1.5"
          role="group"
          aria-label="Filter target jobs by stage"
        >
          <button
            type="button"
            aria-pressed={statusFilter === 'all'}
            onClick={() => setStatusFilter('all')}
            className={`rounded-full border px-2.5 py-1 text-xs font-medium transition-colors ${
              statusFilter === 'all'
                ? 'border-ink bg-ink text-canvas'
                : 'border-line bg-surface text-ink-muted hover:bg-subtle hover:text-ink'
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
                className={`rounded-full border px-2.5 py-1 text-xs font-medium transition-colors ${
                  statusFilter === st
                    ? 'border-ink bg-ink text-canvas'
                    : 'border-line bg-surface text-ink-muted hover:bg-subtle hover:text-ink'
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
        <div className="rounded-lg border border-line bg-surface p-6 text-sm text-ink-muted">
          Loading target jobs...
        </div>
      ) : filteredTargets.length === 0 ? (
        <div className="rounded-lg border border-line bg-surface p-6 text-sm text-ink-muted">
          {targets.length === 0
            ? 'No target jobs saved yet. Click "+ Add target job" to add a posting by text or URL.'
            : 'No applications in this pipeline stage.'}
        </div>
      ) : (
        <div className="space-y-4">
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

      {/* '+ Add target job' Modal (paste first, URL second with note, draft persisted) */}
      <Modal
        open={showAddModal}
        title="+ Add target job"
        onClose={() => setShowAddModal(false)}
      >
        <form onSubmit={(e) => void handleAddPosting(e)} className="space-y-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="modal-job-title" className="block text-xs font-medium text-ink-muted">
                Role title <span className="font-normal text-ink-faint">(optional)</span>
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
                className="mt-1 w-full rounded-md border border-line-strong bg-canvas px-2.5 py-1.5 text-sm text-ink placeholder:text-ink-faint"
              />
            </div>
            <div>
              <label htmlFor="modal-job-company" className="block text-xs font-medium text-ink-muted">
                Company <span className="font-normal text-ink-faint">(optional)</span>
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
                className="mt-1 w-full rounded-md border border-line-strong bg-canvas px-2.5 py-1.5 text-sm text-ink placeholder:text-ink-faint"
              />
            </div>
          </div>

          {/* Paste text FIRST (big textarea) */}
          <div>
            <label htmlFor="modal-job-text" className="block text-xs font-medium text-ink-muted">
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
              className="mt-1 w-full rounded-md border border-line-strong bg-canvas px-2.5 py-2 text-sm leading-relaxed text-ink placeholder:text-ink-faint"
            />
          </div>

          {/* Optional URL SECOND with note */}
          <div>
            <label htmlFor="modal-job-url" className="block text-xs font-medium text-ink-muted">
              Posting URL <span className="font-normal text-ink-faint">(optional)</span>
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
              className="mt-1 w-full rounded-md border border-line-strong bg-canvas px-2.5 py-1.5 text-sm text-ink placeholder:text-ink-faint"
            />
            <p className="mt-1 text-[11px] text-ink-muted">
              Not LinkedIn, Naukri or Indeed; paste the text instead.
            </p>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setShowAddModal(false)}
              className="rounded-md border border-line bg-surface px-3 py-1.5 text-xs font-medium text-ink-muted hover:bg-subtle"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={addingPosting}
              className="rounded-md border border-ink bg-ink px-4 py-1.5 text-xs font-medium text-canvas hover:opacity-90 disabled:opacity-45"
            >
              {addingPosting ? 'Adding job...' : 'Save target job'}
            </button>
          </div>
        </form>
      </Modal>
    </section>
  );
}
