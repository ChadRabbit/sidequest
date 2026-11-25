import { useCallback, useEffect, useState } from 'react';
import {
  addPosting,
  createApplication,
  dismissAdvisory,
  extractPositioningKitFromJob,
  generatePositioningKit,
  getAdvisories,
  getApplications,
  getDecodedPostings,
  getErrorMessage,
  getPositioningKit,
  updateApplication,
} from '../api/client';
import {
  APPLICATION_STATUS_LABELS,
  type Advisory,
  type Application,
  type ApplicationStatus,
  type DecodedPosting,
  type Job,
  type PositioningKit,
} from '../api/types';
import { JobProgress } from '../components/JobProgress';
import { Tag } from '../components/Tag';
import { applicationStatusTone } from '../components/tagTones';
import { formatShortDate } from '../utils/url';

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

interface PostingJobCardProps {
  postingId: string;
  title: string;
  company: string;
  matchLine: string;
  application: Application | null;
  onRefresh: () => Promise<void>;
  onSwitchProvider: () => void;
}

function PostingJobCard({
  postingId,
  title,
  company,
  matchLine,
  application,
  onRefresh,
  onSwitchProvider,
}: PostingJobCardProps) {
  const [status, setStatus] = useState<ApplicationStatus>(application?.status ?? 'saved');
  const [appliedOn, setAppliedOn] = useState(application?.applied_on ?? '');
  const [notes, setNotes] = useState(application?.notes ?? '');
  const [topics, setTopics] = useState<string[]>(application?.topics ?? []);
  const [topicInput, setTopicInput] = useState('');
  const [savingApp, setSavingApp] = useState(false);
  const [appMessage, setAppMessage] = useState<string | null>(null);
  const [cardError, setCardError] = useState<string | null>(null);

  // Positioning kit state
  const [kitOpen, setKitOpen] = useState(false);
  const [kitLoading, setKitLoading] = useState(false);
  const [kit, setKit] = useState<PositioningKit | null>(null);
  const [kitLoaded, setKitLoaded] = useState(false);
  const [kitJobId, setKitJobId] = useState<string | null>(null);
  const [generatingKit, setGeneratingKit] = useState(false);
  const [copiedBullets, setCopiedBullets] = useState(false);

  useEffect(() => {
    setStatus(application?.status ?? 'saved');
    setAppliedOn(application?.applied_on ?? '');
    setNotes(application?.notes ?? '');
    setTopics(application?.topics ?? []);
  }, [application]);

  const handleTrackOrSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setCardError(null);
    setAppMessage(null);
    setSavingApp(true);
    try {
      if (!application) {
        await createApplication({
          posting_id: postingId,
          status,
          applied_on: appliedOn || null,
          notes: notes.trim(),
          topics,
        });
        setAppMessage('Application added to your pipeline.');
      } else {
        await updateApplication(application.id, {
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

  const loadKit = useCallback(async () => {
    setKitLoading(true);
    setCardError(null);
    try {
      const existing = await getPositioningKit(postingId);
      setKit(existing);
      setKitLoaded(true);
    } catch (err) {
      setCardError(getErrorMessage(err));
    } finally {
      setKitLoading(false);
    }
  }, [postingId]);

  const handleToggleKit = () => {
    const next = !kitOpen;
    setKitOpen(next);
    if (next && !kitLoaded && !kitLoading) {
      void loadKit();
    }
  };

  const handleGenerateKit = async () => {
    setCardError(null);
    setGeneratingKit(true);
    try {
      const job = await generatePositioningKit(postingId);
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
      // Clipboard may be unavailable in restricted contexts
    }
  };

  return (
    <article className="space-y-4 rounded-lg border border-line bg-surface p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base font-medium text-ink">
              {title || 'Saved posting'}
              {company ? ` · ${company}` : ''}
            </h3>
            {application ? (
              <Tag tone={applicationStatusTone(application.status)}>
                {APPLICATION_STATUS_LABELS[application.status]}
              </Tag>
            ) : (
              <Tag tone="stone">Not tracked</Tag>
            )}
          </div>
          {matchLine && <p className="text-xs text-ink-muted">{matchLine}</p>}
          {application?.updated_on && (
            <p className="text-[11px] text-ink-faint">
              Updated {formatShortDate(application.updated_on)}
              {application.applied_on
                ? ` · Applied ${formatShortDate(application.applied_on)}`
                : ''}
            </p>
          )}
        </div>

        <button
          type="button"
          onClick={handleToggleKit}
          className="rounded-md border border-line-strong bg-canvas px-3 py-1 text-xs font-medium text-ink hover:bg-subtle"
        >
          {kitOpen ? 'Hide positioning kit' : 'Positioning kit'}
        </button>
      </div>

      {cardError && (
        <div
          role="alert"
          className="rounded-md border border-[#f2ccc9] bg-[#fbeae9] p-2.5 text-xs text-[#991b1b]"
        >
          {cardError}
        </div>
      )}

      {appMessage && (
        <div
          role="status"
          className="rounded-md border border-[#cce4d6] bg-[#e7f3ec] p-2.5 text-xs text-[#1f5e3b]"
        >
          {appMessage}
        </div>
      )}

      {/* Application pipeline form */}
      <form
        onSubmit={(e) => void handleTrackOrSave(e)}
        className="space-y-3 rounded-md border border-line bg-canvas/70 p-3"
      >
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label
              htmlFor={`app-status-${postingId}`}
              className="block text-xs font-medium text-ink-muted"
            >
              Pipeline stage
            </label>
            <select
              id={`app-status-${postingId}`}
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
              htmlFor={`app-date-${postingId}`}
              className="block text-xs font-medium text-ink-muted"
            >
              Applied on
            </label>
            <input
              id={`app-date-${postingId}`}
              type="date"
              value={appliedOn}
              onChange={(e) => setAppliedOn(e.target.value)}
              className="mt-1 w-full rounded-md border border-line-strong bg-surface px-2.5 py-1.5 text-sm text-ink"
            />
          </div>
        </div>

        {/* Topics that came up in screens/interviews */}
        <div className="space-y-1.5">
          <label
            htmlFor={`app-topic-${postingId}`}
            className="block text-xs font-medium text-ink-muted"
          >
            Topics that came up (screens / interviews)
          </label>
          <div className="flex gap-2">
            <input
              id={`app-topic-${postingId}`}
              type="text"
              value={topicInput}
              onChange={(e) => setTopicInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  handleAddTopic();
                }
              }}
              placeholder="e.g. SQL window functions, case study"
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
            htmlFor={`app-notes-${postingId}`}
            className="block text-xs font-medium text-ink-muted"
          >
            Notes
          </label>
          <textarea
            id={`app-notes-${postingId}`}
            rows={2}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Recruiter notes, follow-up dates, or company-specific prep."
            className="mt-1 w-full rounded-md border border-line-strong bg-surface px-2.5 py-1.5 text-sm text-ink placeholder:text-ink-faint"
          />
        </div>

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={savingApp}
            className="rounded-md border border-ink bg-ink px-3.5 py-1.5 text-xs font-medium text-canvas hover:opacity-90 disabled:opacity-45"
          >
            {savingApp
              ? 'Saving...'
              : application
                ? 'Save application'
                : 'Track application'}
          </button>
        </div>
      </form>

      {/* Positioning kit drawer/panel */}
      {kitOpen && (
        <div className="space-y-3 rounded-md border border-line-strong bg-subtle/50 p-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h4 className="text-sm font-medium text-ink">Positioning kit</h4>
              <p className="text-xs text-ink-muted">
                Grounded strictly in your Defended and Artifact-backed proof.
              </p>
            </div>
            <button
              type="button"
              onClick={() => void handleGenerateKit()}
              disabled={generatingKit || Boolean(kitJobId)}
              className="rounded-md border border-ink bg-ink px-3 py-1.5 text-xs font-medium text-canvas hover:opacity-90 disabled:opacity-45"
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
            <p className="text-xs text-ink-muted">Checking for an existing positioning kit...</p>
          )}

          {!kitLoading && !kit && !kitJobId && (
            <p className="text-xs text-ink-muted">
              No positioning kit generated for this posting yet. Click &ldquo;Generate positioning
              kit&rdquo; to draft resume bullets, talking points, and verified phrases.
            </p>
          )}

          {kit && (
            <div className="space-y-3 border-t border-line pt-3">
              <div className="space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <p className="text-xs font-medium uppercase tracking-wide text-ink-faint">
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
                  <ul className="list-disc space-y-1.5 pl-4 text-sm leading-relaxed text-ink">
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

              <div className="space-y-1.5 border-t border-line pt-2.5">
                <p className="text-xs font-medium uppercase tracking-wide text-ink-faint">
                  Talking points
                </p>
                {kit.talking_points.length > 0 ? (
                  <ul className="list-disc space-y-1.5 pl-4 text-sm leading-relaxed text-ink">
                    {kit.talking_points.map((point, idx) => (
                      <li key={idx}>{point}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-ink-faint">No talking points yet.</p>
                )}
              </div>

              <div className="space-y-1.5 border-t border-line pt-2.5">
                <p className="text-xs font-medium uppercase tracking-wide text-ink-faint">
                  Words to use
                </p>
                {kit.words_to_use.length > 0 ? (
                  <div className="flex flex-wrap gap-1.5">
                    {kit.words_to_use.map((phrase) => (
                      <Tag key={phrase} tone="sage">
                        {phrase}
                      </Tag>
                    ))}
                  </div>
                ) : (
                  <p className="text-xs text-ink-faint">
                    No verified mirror phrases unlocked for this posting yet.
                  </p>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </article>
  );
}

export function JobsView({ onSwitchProvider }: JobsViewProps) {
  const [postings, setPostings] = useState<DecodedPosting[]>([]);
  const [applications, setApplications] = useState<Application[]>([]);
  const [advisories, setAdvisories] = useState<Advisory[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [statusFilter, setStatusFilter] = useState<ApplicationStatus | 'all'>('all');
  const [dismissingId, setDismissingId] = useState<string | null>(null);

  // Add posting form
  const [showAddPosting, setShowAddPosting] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newCompany, setNewCompany] = useState('');
  const [newUrl, setNewUrl] = useState('');
  const [newText, setNewText] = useState('');
  const [addingPosting, setAddingPosting] = useState(false);

  const loadJobs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [decodedRes, appsRes, advRes] = await Promise.all([
        getDecodedPostings().catch(() => [] as DecodedPosting[]),
        getApplications().catch(() => [] as Application[]),
        getAdvisories().catch(() => [] as Advisory[]),
      ]);
      setPostings(decodedRes);
      setApplications(appsRes);
      setAdvisories(advRes);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadJobs();
  }, [loadJobs]);

  const handleDismissAdvisory = async (advisory: Advisory) => {
    setError(null);
    setDismissingId(advisory.id);
    try {
      await dismissAdvisory(advisory.id);
      setAdvisories((prev) => prev.map((a) => (a.id === advisory.id ? { ...a, dismissed: true } : a)));
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setDismissingId(null);
    }
  };

  const handleAddPosting = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newUrl.trim() && !newText.trim()) {
      setError('Paste the posting text or enter its URL.');
      return;
    }
    setError(null);
    setNotice(null);
    setAddingPosting(true);
    try {
      await addPosting({
        title: newTitle.trim() || undefined,
        company: newCompany.trim() || undefined,
        url: newUrl.trim() || undefined,
        text: newText.trim() || undefined,
      });
      setNewTitle('');
      setNewCompany('');
      setNewUrl('');
      setNewText('');
      setShowAddPosting(false);
      setNotice('Posting saved. You can track your application and generate a positioning kit below.');
      await loadJobs();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setAddingPosting(false);
    }
  };

  const openAdvisories = advisories.filter((a) => !a.dismissed);
  const appByPostingId = new Map(applications.map((a) => [a.posting_id, a]));

  // Combine decoded postings with any standalone applications whose posting isn't decoded yet
  const combinedEntries: {
    postingId: string;
    title: string;
    company: string;
    matchLine: string;
    application: Application | null;
  }[] = postings.map((p) => ({
    postingId: p.posting_id,
    title: p.title,
    company: p.company,
    matchLine: p.match_line,
    application: appByPostingId.get(p.posting_id) ?? null,
  }));

  for (const app of applications) {
    if (!postings.some((p) => p.posting_id === app.posting_id)) {
      combinedEntries.push({
        postingId: app.posting_id,
        title: `Posting ${app.posting_id}`,
        company: '',
        matchLine: '',
        application: app,
      });
    }
  }

  const countsByStatus = new Map<ApplicationStatus, number>();
  for (const st of PIPELINE_STATUSES) countsByStatus.set(st, 0);
  for (const entry of combinedEntries) {
    if (entry.application) {
      countsByStatus.set(
        entry.application.status,
        (countsByStatus.get(entry.application.status) ?? 0) + 1,
      );
    }
  }

  const filteredEntries =
    statusFilter === 'all'
      ? combinedEntries
      : combinedEntries.filter((entry) => entry.application?.status === statusFilter);

  return (
    <section aria-labelledby="jobs-heading" className="space-y-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h1 id="jobs-heading" className="text-2xl font-medium text-ink">
            Jobs
          </h1>
          <p className="text-sm text-ink-muted">
            Track applications, log what comes up in interviews, and build proof-backed positioning
            kits.
          </p>
        </div>

        <button
          type="button"
          onClick={() => setShowAddPosting((v) => !v)}
          className="rounded-md border border-ink bg-ink px-3.5 py-1.5 text-xs font-medium text-canvas hover:opacity-90"
        >
          {showAddPosting ? 'Close form' : '+ Add posting'}
        </button>
      </header>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-[#f2ccc9] bg-[#fbeae9] p-3.5 text-sm text-[#991b1b]"
        >
          {error}
        </div>
      )}

      {notice && (
        <div
          role="status"
          className="rounded-lg border border-[#cce4d6] bg-[#e7f3ec] p-3 text-xs text-[#1f5e3b]"
        >
          {notice}
        </div>
      )}

      {/* Advisory cards */}
      {openAdvisories.length > 0 && (
        <section aria-label="Outcome advisories" className="space-y-2.5">
          {openAdvisories.map((adv) => (
            <div
              key={adv.id}
              className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-[#f2dca8] bg-[#fdf3df] p-4"
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <Tag tone="amber">{ADVISORY_ACTION_LABELS[adv.action]}</Tag>
                  <span className="text-[11px] text-[#854d0e]">
                    {formatShortDate(adv.created_at)}
                  </span>
                </div>
                <p className="text-sm leading-relaxed text-[#854d0e]">{adv.text}</p>
              </div>
              <button
                type="button"
                disabled={dismissingId === adv.id}
                onClick={() => void handleDismissAdvisory(adv)}
                className="shrink-0 rounded-md border border-[#854d0e] bg-surface px-2.5 py-1 text-xs font-medium text-[#854d0e] hover:bg-canvas disabled:opacity-45"
              >
                Dismiss
              </button>
            </div>
          ))}
        </section>
      )}

      {/* Add posting form */}
      {showAddPosting && (
        <form
          onSubmit={(e) => void handleAddPosting(e)}
          className="space-y-3 rounded-lg border border-line bg-surface p-4"
        >
          <h2 className="text-base font-medium text-ink">Save a job posting</h2>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="job-title" className="block text-xs font-medium text-ink-muted">
                Role title <span className="font-normal text-ink-faint">(optional)</span>
              </label>
              <input
                id="job-title"
                type="text"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                placeholder="e.g. Senior Data Analyst"
                className="mt-1 w-full rounded-md border border-line-strong bg-canvas px-2.5 py-1.5 text-sm text-ink placeholder:text-ink-faint"
              />
            </div>
            <div>
              <label htmlFor="job-company" className="block text-xs font-medium text-ink-muted">
                Company <span className="font-normal text-ink-faint">(optional)</span>
              </label>
              <input
                id="job-company"
                type="text"
                value={newCompany}
                onChange={(e) => setNewCompany(e.target.value)}
                placeholder="e.g. Acme Health"
                className="mt-1 w-full rounded-md border border-line-strong bg-canvas px-2.5 py-1.5 text-sm text-ink placeholder:text-ink-faint"
              />
            </div>
          </div>

          <div>
            <label htmlFor="job-url" className="block text-xs font-medium text-ink-muted">
              Posting URL <span className="font-normal text-ink-faint">(optional)</span>
            </label>
            <input
              id="job-url"
              type="url"
              value={newUrl}
              onChange={(e) => setNewUrl(e.target.value)}
              placeholder="https://company.com/careers/role"
              className="mt-1 w-full rounded-md border border-line-strong bg-canvas px-2.5 py-1.5 text-sm text-ink placeholder:text-ink-faint"
            />
          </div>

          <div>
            <label htmlFor="job-text" className="block text-xs font-medium text-ink-muted">
              Posting text
            </label>
            <textarea
              id="job-text"
              rows={5}
              value={newText}
              onChange={(e) => setNewText(e.target.value)}
              placeholder="Paste the job description (most reliable if the page requires JavaScript or login)."
              className="mt-1 w-full rounded-md border border-line-strong bg-canvas px-2.5 py-2 text-sm leading-relaxed text-ink placeholder:text-ink-faint"
            />
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={addingPosting}
              className="rounded-md border border-ink bg-ink px-4 py-1.5 text-xs font-medium text-canvas hover:opacity-90 disabled:opacity-45"
            >
              {addingPosting ? 'Saving...' : 'Save posting'}
            </button>
          </div>
        </form>
      )}

      {/* Pipeline stage filter strip */}
      {combinedEntries.length > 0 && (
        <div
          className="flex flex-wrap items-center gap-1.5"
          role="group"
          aria-label="Filter applications by stage"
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
            All ({combinedEntries.length})
          </button>
          {PIPELINE_STATUSES.map((st) => {
            const count = countsByStatus.get(st) ?? 0;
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

      {/* Postings & applications list */}
      {loading && combinedEntries.length === 0 ? (
        <div className="rounded-lg border border-line bg-surface p-6 text-sm text-ink-muted">
          Loading saved postings and applications...
        </div>
      ) : filteredEntries.length === 0 ? (
        <div className="rounded-lg border border-line bg-surface p-6 text-sm text-ink-muted">
          {combinedEntries.length === 0
            ? 'No saved postings yet. Click "+ Add posting" to save a job by text or URL.'
            : 'No applications in this stage.'}
        </div>
      ) : (
        <div className="space-y-4">
          {filteredEntries.map((entry) => (
            <PostingJobCard
              key={entry.postingId}
              postingId={entry.postingId}
              title={entry.title}
              company={entry.company}
              matchLine={entry.matchLine}
              application={entry.application}
              onRefresh={loadJobs}
              onSwitchProvider={onSwitchProvider}
            />
          ))}
        </div>
      )}
    </section>
  );
}
