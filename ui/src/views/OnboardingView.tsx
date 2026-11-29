import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  buildPlan,
  getDecodedPostings,
  getErrorMessage,
  getExplore,
  getSkills,
  startExplore,
  submitOnboarding,
  updateSkillLevel,
  uploadResume,
  useJob,
} from '../api/client';
import {
  LEVEL_LABELS,
  type DecodedPosting,
  type Direction,
  type Job,
  type Level,
  type OnboardingPostingInput,
  type Seniority,
  type SkillState,
} from '../api/types';
import { MarketNote } from '../components/MarketNote';
import { Banner } from '../components/Banner';
import { DirectionCard } from '../components/DirectionCard';
import { JobProgress } from '../components/JobProgress';
import { Tag } from '../components/Tag';
import { GAP_LABEL } from '../lib/labels';
import { loadDraft, saveDraft } from '../lib/router';

interface OnboardingViewProps {
  initialStep?: 1 | 2;
  activeJob?: Job | null;
  onComplete: () => void;
  onSwitchProvider: () => void;
}

interface PostingDraft {
  id: number;
  url: string;
  text: string;
}

type OnboardingMode = 'job' | 'explore';

interface OnboardingFormDraft {
  mode: OnboardingMode;
  backgroundText: string;
  role: string;
  seniority: Seniority;
  region: string;
  hoursPerWeek: string;
  deadline: string;
  postings: PostingDraft[];
  interests: string;
  exploreHours: string;
}

const DRAFT_KEY = 'onboarding-form';
const MAX_POSTINGS = 5;
const LEVEL_OPTIONS: Level[] = [0, 1, 2];

const ONBOARD_CHECKLIST = [
  'Reading your background',
  'Reading the postings',
  'Matching your skills',
] as const;

const PLAN_CHECKLIST = [
  'Finding free resources',
  'Ordering modules',
  "Writing this week's blocks",
] as const;

const EXPLORE_CHECKLIST = [
  'Reading your background',
  'Finding roles that match it',
  'Describing what each one involves',
] as const;

const MODE_OPTIONS: { value: OnboardingMode; label: string }[] = [
  { value: 'job', label: 'I have a job in mind' },
  { value: 'explore', label: 'Not sure yet: show me directions' },
];

const DEFAULT_DRAFT: OnboardingFormDraft = {
  mode: 'job',
  backgroundText: '',
  role: '',
  seniority: 'mid',
  region: '',
  hoursPerWeek: '6',
  deadline: '',
  postings: [{ id: 1, url: '', text: '' }],
  interests: '',
  exploreHours: '3',
};

function isJobActive(job: Job | null | undefined): job is Job {
  return Boolean(
    job && (job.status === 'queued' || job.status === 'running' || job.status === 'paused'),
  );
}

function onboardStageIndex(job: Job | null): number {
  if (!job) return 0;
  if (job.status === 'done' || job.progress >= 1) return ONBOARD_CHECKLIST.length;
  const step = job.step.toLowerCase();
  if (
    step.includes('merg') ||
    step.includes('match') ||
    step.includes('assess') ||
    step.includes('skill') ||
    step.includes('canon') ||
    job.progress >= 0.55
  ) {
    return 2;
  }
  if (
    step.includes('posting') ||
    step.includes('fetch') ||
    step.includes('extract') ||
    step.includes('requirement') ||
    job.progress >= 0.1
  ) {
    return 1;
  }
  return 0;
}

function exploreStageIndex(job: Job | null): number {
  if (!job) return 0;
  if (job.status === 'done' || job.progress >= 1) return EXPLORE_CHECKLIST.length;
  if (job.progress >= 0.5) return 2;
  if (job.progress >= 0.1) return 1;
  return 0;
}

function planStageIndex(job: Job | null): number {
  if (!job) return 0;
  if (job.status === 'done' || job.progress >= 1) return PLAN_CHECKLIST.length;
  const step = job.step.toLowerCase();
  if (
    step.includes('sprint 1') ||
    step.includes('block') ||
    step.includes('writing') ||
    step.includes('generat') ||
    job.progress >= 0.7
  ) {
    return 2;
  }
  if (
    step.includes('outlin') ||
    step.includes('order') ||
    step.includes('schedul') ||
    step.includes('sprint') ||
    job.progress >= 0.55
  ) {
    return 1;
  }
  return 0;
}

interface WaitingChecklistCardProps {
  jobId: string;
  title: string;
  steps: readonly string[];
  resolveStage: (job: Job | null) => number;
  onDone: (job: Job) => void;
  onRetried: (newJob: Job) => void;
  onSwitchProvider: () => void;
  onBack: () => void;
  backLabel: string;
}

function WaitingChecklistCard({
  jobId,
  title,
  steps,
  resolveStage,
  onDone,
  onRetried,
  onSwitchProvider,
  onBack,
  backLabel,
}: WaitingChecklistCardProps) {
  const { job } = useJob(jobId);
  const stageIdx = resolveStage(job);
  const isStopped = job?.status === 'failed' || job?.status === 'cancelled';

  return (
    <div className="space-y-4 rounded-[12px] border border-line bg-surface p-5">
      <JobProgress
        jobId={jobId}
        title={title}
        onDone={onDone}
        onRetried={onRetried}
        onSwitchProvider={onSwitchProvider}
        borderless
      />

      <ol aria-label="Progress steps" className="space-y-2 border-t border-line pt-4">
        {steps.map((label, idx) => {
          const completed = idx < stageIdx;
          const active = idx === stageIdx && !isStopped;
          return (
            <li key={label} className="flex items-center gap-2.5 text-sm">
              <span
                aria-hidden="true"
                className={`inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-[4px] border tabular text-[12px] font-medium ${
                  completed
                    ? 'border-success bg-success-soft text-success'
                    : active
                      ? 'border-accent bg-accent text-on-accent'
                      : 'border-line bg-raised text-ink-muted'
                }`}
              >
                {completed ? '✓' : idx + 1}
              </span>
              <span
                className={
                  completed
                    ? 'text-ink-muted'
                    : active
                      ? 'font-medium text-ink'
                      : 'text-ink-faint'
                }
              >
                {label}
              </span>
            </li>
          );
        })}
      </ol>

      {isStopped && (
        <div className="flex justify-start pt-1">
          <button
            type="button"
            onClick={onBack}
            className="rounded-[8px] border border-line bg-surface px-3.5 py-1.5 text-[13px] font-medium text-ink hover:bg-raised transition-colors"
          >
            {backLabel}
          </button>
        </div>
      )}
    </div>
  );
}

export function OnboardingView({
  initialStep = 1,
  activeJob = null,
  onComplete,
  onSwitchProvider,
}: OnboardingViewProps) {
  const initialDraft = useMemo(() => {
    const loaded = loadDraft<Partial<OnboardingFormDraft>>(DRAFT_KEY, DEFAULT_DRAFT);
    const validPostings =
      Array.isArray(loaded.postings) && loaded.postings.length > 0
        ? loaded.postings.map((p, idx) => ({
            id: typeof p.id === 'number' ? p.id : idx + 1,
            url: typeof p.url === 'string' ? p.url : '',
            text: typeof p.text === 'string' ? p.text : '',
          }))
        : DEFAULT_DRAFT.postings;
    return {
      mode: loaded.mode === 'explore' ? 'explore' : 'job',
      interests: typeof loaded.interests === 'string' ? loaded.interests : '',
      exploreHours: typeof loaded.exploreHours === 'string' ? loaded.exploreHours : '3',
      backgroundText: typeof loaded.backgroundText === 'string' ? loaded.backgroundText : '',
      role: typeof loaded.role === 'string' ? loaded.role : '',
      seniority:
        loaded.seniority === 'entry' || loaded.seniority === 'mid' || loaded.seniority === 'senior'
          ? loaded.seniority
          : 'mid',
      region: typeof loaded.region === 'string' ? loaded.region : '',
      hoursPerWeek: typeof loaded.hoursPerWeek === 'string' ? loaded.hoursPerWeek : '6',
      deadline: typeof loaded.deadline === 'string' ? loaded.deadline : '',
      postings: validPostings,
    } satisfies OnboardingFormDraft;
  }, []);

  const [step, setStep] = useState<1 | 2>(() => {
    if (isJobActive(activeJob)) {
      if (activeJob.kind === 'plan') return 2;
      if (activeJob.kind === 'onboard' || activeJob.kind === 'explore') return 1;
    }
    return initialStep;
  });

  const [mode, setMode] = useState<OnboardingMode>(() =>
    isJobActive(activeJob) && activeJob.kind === 'explore' ? 'explore' : initialDraft.mode,
  );
  const [interests, setInterests] = useState(initialDraft.interests);
  const [exploreHours, setExploreHours] = useState(initialDraft.exploreHours);
  const [exploreJobId, setExploreJobId] = useState<string | null>(() =>
    isJobActive(activeJob) && activeJob.kind === 'explore' ? activeJob.id : null,
  );
  const [directions, setDirections] = useState<Direction[] | null>(null);
  const [loadingDirections, setLoadingDirections] = useState(true);
  const [directionsError, setDirectionsError] = useState<string | null>(null);
  const [onboardFromExplore, setOnboardFromExplore] = useState(false);

  // Step 1 form state (persisted via loadDraft / saveDraft)
  const [backgroundText, setBackgroundText] = useState(initialDraft.backgroundText);
  const [pdfNotice, setPdfNotice] = useState<string | null>(null);
  const [uploadingPdf, setUploadingPdf] = useState(false);

  const [role, setRole] = useState(initialDraft.role);
  const [seniority, setSeniority] = useState<Seniority>(initialDraft.seniority);
  const [region, setRegion] = useState(initialDraft.region);
  const [hoursPerWeek, setHoursPerWeek] = useState(initialDraft.hoursPerWeek);
  const [deadline, setDeadline] = useState(initialDraft.deadline);

  const [postings, setPostings] = useState<PostingDraft[]>(initialDraft.postings);
  const [nextPostingId, setNextPostingId] = useState(
    () => Math.max(1, ...initialDraft.postings.map((p) => p.id)) + 1,
  );

  const [step1Error, setStep1Error] = useState<string | null>(null);
  const [submittingStep1, setSubmittingStep1] = useState(false);
  const [onboardJobId, setOnboardJobId] = useState<string | null>(() =>
    isJobActive(activeJob) && activeJob.kind === 'onboard' ? activeJob.id : null,
  );

  // Step 2 decoded postings & skills state
  const [decodedPostings, setDecodedPostings] = useState<DecodedPosting[]>([]);
  const [skills, setSkills] = useState<SkillState[]>([]);
  const [hasLoadedStep2, setHasLoadedStep2] = useState(false);
  const [loadingStep2, setLoadingStep2] = useState(false);
  const [step2Error, setStep2Error] = useState<string | null>(null);
  const [savingSkillId, setSavingSkillId] = useState<string | null>(null);
  const [buildingPlan, setBuildingPlan] = useState(false);
  const [planJobId, setPlanJobId] = useState<string | null>(() =>
    isJobActive(activeJob) && activeJob.kind === 'plan' ? activeJob.id : null,
  );
  const seenActiveJobIdsRef = useRef<Set<string>>(
    new Set(isJobActive(activeJob) ? [activeJob.id] : []),
  );

  // Persist full Step 1 form state
  useEffect(() => {
    const draft: OnboardingFormDraft = {
      mode,
      backgroundText,
      role,
      seniority,
      region,
      hoursPerWeek,
      deadline,
      postings,
      interests,
      exploreHours,
    };
    saveDraft(DRAFT_KEY, draft);
  }, [
    mode,
    backgroundText,
    role,
    seniority,
    region,
    hoursPerWeek,
    deadline,
    postings,
    interests,
    exploreHours,
  ]);

  // Reattach to active onboard/explore/plan job when activeJob arrives after mount/refresh
  useEffect(() => {
    if (!isJobActive(activeJob)) return;
    if (seenActiveJobIdsRef.current.has(activeJob.id)) return;
    if (activeJob.kind === 'onboard' && !onboardJobId && !planJobId && !exploreJobId) {
      seenActiveJobIdsRef.current.add(activeJob.id);
      setStep(1);
      setOnboardJobId(activeJob.id);
    } else if (activeJob.kind === 'explore' && !exploreJobId && !onboardJobId && !planJobId) {
      seenActiveJobIdsRef.current.add(activeJob.id);
      setStep(1);
      setMode('explore');
      setExploreJobId(activeJob.id);
    } else if (activeJob.kind === 'plan' && !planJobId && !onboardJobId) {
      seenActiveJobIdsRef.current.add(activeJob.id);
      setStep(2);
      setPlanJobId(activeJob.id);
    }
  }, [activeJob, onboardJobId, planJobId, exploreJobId]);

  // Directions already produced (survives refresh) come from GET /api/explore
  const loadDirections = useCallback(async () => {
    setLoadingDirections(true);
    setDirectionsError(null);
    try {
      const res = await getExplore();
      setDirections(res.directions);
    } catch (err) {
      setDirectionsError(getErrorMessage(err));
    } finally {
      setLoadingDirections(false);
    }
  }, []);

  useEffect(() => {
    void loadDirections();
  }, [loadDirections]);

  const loadStep2Data = useCallback(async () => {
    setLoadingStep2(true);
    setStep2Error(null);
    try {
      const [skillsRes, decodedRes] = await Promise.allSettled([
        getSkills(),
        getDecodedPostings(),
      ]);
      if (skillsRes.status === 'fulfilled') {
        setSkills(skillsRes.value);
      } else {
        setStep2Error(getErrorMessage(skillsRes.reason));
      }
      if (decodedRes.status === 'fulfilled') {
        setDecodedPostings(decodedRes.value);
      } else if (skillsRes.status === 'fulfilled') {
        setStep2Error(getErrorMessage(decodedRes.reason));
      }
      setHasLoadedStep2(true);
    } finally {
      setLoadingStep2(false);
    }
  }, []);

  useEffect(() => {
    if (step === 2 && !planJobId) {
      void loadStep2Data();
    }
  }, [step, planJobId, loadStep2Data]);

  const handleResumeUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingPdf(true);
    setStep1Error(null);
    setPdfNotice(null);
    try {
      const res = await uploadResume(file);
      setBackgroundText(res.text);
      setPdfNotice(
        `Extracted text from ${file.name}. Review and edit it below to confirm it looks right. Contact details are stripped before anything goes to your AI provider.`,
      );
    } catch (err) {
      setStep1Error(getErrorMessage(err));
    } finally {
      setUploadingPdf(false);
      e.target.value = '';
    }
  };

  const addPosting = () => {
    if (postings.length >= MAX_POSTINGS) return;
    setPostings((prev) => [...prev, { id: nextPostingId, url: '', text: '' }]);
    setNextPostingId((n) => n + 1);
  };

  const removePosting = (id: number) => {
    if (postings.length <= 1) return;
    setPostings((prev) => prev.filter((p) => p.id !== id));
  };

  const updatePosting = (id: number, field: 'url' | 'text', value: string) => {
    setPostings((prev) => prev.map((p) => (p.id === id ? { ...p, [field]: value } : p)));
  };

  const handleShowDirections = async (e: React.FormEvent) => {
    e.preventDefault();
    setStep1Error(null);

    const trimmedBackground = backgroundText.trim();
    const hours = Number(exploreHours);

    if (!trimmedBackground) {
      setStep1Error('Paste your background or upload a PDF resume first.');
      return;
    }
    if (!Number.isFinite(hours) || hours <= 0) {
      setStep1Error('Enter a valid number of hours per week.');
      return;
    }

    setSubmittingStep1(true);
    try {
      const job = await startExplore({
        background_text: trimmedBackground,
        region: region.trim(),
        interests: interests.trim(),
      });
      seenActiveJobIdsRef.current.add(job.id);
      setExploreJobId(job.id);
    } catch (err) {
      setStep1Error(getErrorMessage(err));
    } finally {
      setSubmittingStep1(false);
    }
  };

  const handleExploreDone = useCallback(
    (job: Job) => {
      setExploreJobId(null);
      const fromJob = job.result.directions;
      if (Array.isArray(fromJob)) {
        setDirections(fromJob as Direction[]);
        setDirectionsError(null);
      } else {
        void loadDirections();
      }
    },
    [loadDirections],
  );

  const handleChooseDirection = async (direction: Direction) => {
    setStep1Error(null);

    const trimmedBackground = backgroundText.trim();
    const hours = Number(exploreHours);

    if (!trimmedBackground) {
      setStep1Error('Paste your background or upload a PDF resume first.');
      return;
    }
    if (!Number.isFinite(hours) || hours <= 0) {
      setStep1Error('Enter a valid number of hours per week.');
      return;
    }

    setSubmittingStep1(true);
    try {
      const job = await submitOnboarding({
        background_text: trimmedBackground,
        role: direction.role,
        seniority: direction.seniority,
        region: region.trim(),
        hours_per_week: hours,
        deadline: null,
        postings: [
          {
            title: `${direction.role} (typical requirements)`,
            text: direction.sample_posting,
          },
        ],
      });
      seenActiveJobIdsRef.current.add(job.id);
      setOnboardFromExplore(true);
      setOnboardJobId(job.id);
    } catch (err) {
      setStep1Error(getErrorMessage(err));
    } finally {
      setSubmittingStep1(false);
    }
  };

  const handleStep1Submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setStep1Error(null);

    const trimmedBackground = backgroundText.trim();
    const trimmedRole = role.trim();
    const hours = Number(hoursPerWeek);

    if (!trimmedBackground) {
      setStep1Error('Paste your background or upload a PDF resume first.');
      return;
    }
    if (!trimmedRole) {
      setStep1Error('Enter the role you are aiming for.');
      return;
    }
    if (!Number.isFinite(hours) || hours <= 0) {
      setStep1Error('Enter a valid number of hours per week.');
      return;
    }

    const cleanedPostings: OnboardingPostingInput[] = postings
      .map((p) => {
        const entry: OnboardingPostingInput = {};
        if (p.text.trim()) entry.text = p.text.trim();
        if (p.url.trim()) entry.url = p.url.trim();
        return entry;
      })
      .filter((p) => Boolean(p.text || p.url));

    if (cleanedPostings.length === 0) {
      setStep1Error('Add at least 1 job posting (paste the text or enter a public URL).');
      return;
    }

    setSubmittingStep1(true);
    try {
      const job = await submitOnboarding({
        background_text: trimmedBackground,
        role: trimmedRole,
        seniority,
        region: region.trim(),
        hours_per_week: hours,
        deadline: deadline.trim() || null,
        postings: cleanedPostings,
      });
      seenActiveJobIdsRef.current.add(job.id);
      setOnboardJobId(job.id);
    } catch (err) {
      setStep1Error(getErrorMessage(err));
    } finally {
      setSubmittingStep1(false);
    }
  };

  const handleOnboardDone = useCallback(() => {
    setOnboardJobId(null);
    setStep(2);
  }, []);

  const handleSetSkillLevel = async (skill: SkillState, nextLevel: Level) => {
    if (skill.level === nextLevel) return;
    const previous = skill.level;
    setStep2Error(null);
    setSavingSkillId(skill.skill_id);
    setSkills((prev) =>
      prev.map((s) => (s.skill_id === skill.skill_id ? { ...s, level: nextLevel } : s)),
    );

    try {
      const saved = await updateSkillLevel(skill.skill_id, nextLevel);
      setSkills((prev) => prev.map((s) => (s.skill_id === skill.skill_id ? saved : s)));
    } catch (err) {
      setSkills((prev) =>
        prev.map((s) => (s.skill_id === skill.skill_id ? { ...s, level: previous } : s)),
      );
      setStep2Error(getErrorMessage(err));
    } finally {
      setSavingSkillId(null);
    }
  };

  const handleBuildPlan = async () => {
    setStep2Error(null);
    setBuildingPlan(true);
    try {
      const job = await buildPlan();
      seenActiveJobIdsRef.current.add(job.id);
      setPlanJobId(job.id);
    } catch (err) {
      setStep2Error(getErrorMessage(err));
    } finally {
      setBuildingPlan(false);
    }
  };

  const handlePlanDone = useCallback(() => {
    setPlanJobId(null);
    saveDraft(DRAFT_KEY, null);
    onComplete();
  }, [onComplete]);

  // Group skills by whether target jobs ask for them (must first, then nice)
  const { askedSkills, otherSkills, requirementKindBySkill } = useMemo(() => {
    const kindMap = new Map<string, 'must' | 'nice'>();
    for (const posting of decodedPostings) {
      for (const item of posting.items) {
        const sid = item.requirement.skill_id;
        if (!sid) continue;
        const current = kindMap.get(sid);
        if (item.requirement.kind === 'must' || !current) {
          kindMap.set(sid, item.requirement.kind);
        }
      }
    }

    if (kindMap.size === 0) {
      return {
        askedSkills: skills,
        otherSkills: [] as SkillState[],
        requirementKindBySkill: kindMap,
      };
    }

    const asked: SkillState[] = [];
    const other: SkillState[] = [];
    for (const skill of skills) {
      if (kindMap.has(skill.skill_id)) {
        asked.push(skill);
      } else {
        other.push(skill);
      }
    }

    asked.sort((a, b) => {
      const aMust = kindMap.get(a.skill_id) === 'must' ? 0 : 1;
      const bMust = kindMap.get(b.skill_id) === 'must' ? 0 : 1;
      if (aMust !== bMust) return aMust - bMust;
      return a.name.localeCompare(b.name);
    });

    return { askedSkills: asked, otherSkills: other, requirementKindBySkill: kindMap };
  }, [skills, decodedPostings]);

  const renderSkillRow = (skill: SkillState) => {
    const reqKind = requirementKindBySkill.get(skill.skill_id);
    const isSaving = savingSkillId === skill.skill_id;
    return (
      <div
        key={skill.skill_id}
        className="flex flex-col gap-2.5 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between sm:gap-4"
      >
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium text-ink">{skill.name}</span>
            {reqKind === 'must' && <Tag tone="sky">Must-have</Tag>}
            {reqKind === 'nice' && <Tag tone="stone">Nice-to-have</Tag>}
          </div>
          {skill.evidence.length > 0 && (
            <p className="text-xs leading-relaxed text-ink-muted">
              {skill.evidence.join(' · ')}
            </p>
          )}
        </div>

        <div
          role="radiogroup"
          aria-label={`${skill.name} level`}
          className="inline-flex w-fit shrink-0 rounded-[8px] border border-line bg-raised p-0.5"
        >
          {LEVEL_OPTIONS.map((lvl) => {
            const selected = skill.level === lvl;
            return (
              <button
                key={lvl}
                type="button"
                role="radio"
                aria-checked={selected}
                disabled={isSaving}
                onClick={() => void handleSetSkillLevel(skill, lvl)}
                className={`rounded-[6px] px-2.5 py-1 text-xs font-medium transition-colors disabled:opacity-60 ${
                  selected
                    ? 'bg-surface text-ink shadow-sm'
                    : 'text-ink-muted hover:bg-surface/50 hover:text-ink'
                }`}
              >
                {LEVEL_LABELS[lvl]}
              </button>
            );
          })}
        </div>
      </div>
    );
  };

  const directionList = directions ?? [];
  const hasDirections = directionList.length > 0;
  const loadingFirstDirections = directions === null && loadingDirections;
  const isExplore = mode === 'explore';

  // Background field is shared by both modes
  const backgroundField = (
    <div className="space-y-3 rounded-[12px] border border-line bg-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label htmlFor="background-text" className="text-sm font-medium text-ink">
          Your background
        </label>
        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-[8px] border border-line bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-raised">
          <span>{uploadingPdf ? 'Extracting PDF...' : 'Upload PDF resume'}</span>
          <input
            type="file"
            accept="application/pdf,.pdf"
            onChange={(e) => void handleResumeUpload(e)}
            disabled={uploadingPdf}
            aria-label="Upload PDF resume"
            className="sr-only"
          />
        </label>
      </div>

      {pdfNotice && <Banner tone="success">{pdfNotice}</Banner>}

      <textarea
        id="background-text"
        rows={6}
        required
        value={backgroundText}
        onChange={(e) => setBackgroundText(e.target.value)}
        placeholder="Paste your resume or a short summary of your experience, projects, degrees, and tools you already use."
        className="w-full min-w-0 rounded-[8px] border border-line bg-surface px-3 py-2 text-sm leading-relaxed text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
      />
    </div>
  );

  const retryDirectionsButton = (
    <button
      type="button"
      onClick={() => void loadDirections()}
      className="rounded-[8px] border border-danger bg-surface px-3 py-1 text-[12px] font-medium text-danger hover:bg-danger-soft transition-colors"
    >
      Retry
    </button>
  );

  return (
    <section aria-labelledby="onboarding-heading" className="mx-auto max-w-[680px] space-y-6">
      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-2 text-[12px] font-medium text-ink-muted">
          <Tag tone="stone">Step 1 of 2 · Profile</Tag>
          <span aria-hidden="true" className="text-ink-muted">/</span>
          <Tag tone="stone">Step 2 of 2 · Skills</Tag>
        </div>
        <h1 id="onboarding-heading" className="font-serif text-[24px] font-medium leading-tight text-ink">
          {step === 1
            ? isExplore
              ? 'Tell Sidequest where you are and what kind of work might suit you'
              : 'Tell Sidequest where you are and where you want to go'
            : 'Review your target jobs and current skills'}
        </h1>
        <p className="text-sm leading-relaxed text-ink-muted">
          {step === 1
            ? isExplore
              ? 'Paste your background. Sidequest suggests a few directions that fit it and describes what each one asks for day to day.'
              : 'Paste your background and 1 to 5 real postings you want. Sidequest extracts what those postings ask for and builds a plan that fits your hours.'
            : "Mark what you already know. Your plan skips what you're confident in; you can prove it later with Test out."}
        </p>
      </header>

      {/* Step 1: Waiting card replaces the form while onboarding runs */}
      {step === 1 && onboardJobId && (
        <WaitingChecklistCard
          jobId={onboardJobId}
          title="Reading your background and target postings"
          steps={ONBOARD_CHECKLIST}
          resolveStage={onboardStageIndex}
          onDone={handleOnboardDone}
          onRetried={(newJob) => {
            seenActiveJobIdsRef.current.add(newJob.id);
            setOnboardJobId(newJob.id);
          }}
          onSwitchProvider={onSwitchProvider}
          onBack={() => setOnboardJobId(null)}
          backLabel={onboardFromExplore ? 'Back to directions' : 'Back to form'}
        />
      )}

      {/* Step 1: Explore waiting card (directions are being written) */}
      {step === 1 && !onboardJobId && exploreJobId && (
        <WaitingChecklistCard
          jobId={exploreJobId}
          title="Finding directions that fit your background"
          steps={EXPLORE_CHECKLIST}
          resolveStage={exploreStageIndex}
          onDone={handleExploreDone}
          onRetried={(newJob) => {
            seenActiveJobIdsRef.current.add(newJob.id);
            setExploreJobId(newJob.id);
          }}
          onSwitchProvider={onSwitchProvider}
          onBack={() => setExploreJobId(null)}
          backLabel="Back to form"
        />
      )}

      {/* Step 1: Mode choice (job in mind vs not sure yet) */}
      {step === 1 && !onboardJobId && !exploreJobId && (
        <div
          role="radiogroup"
          aria-label="How would you like to start?"
          className="inline-flex w-fit max-w-full flex-wrap rounded-[8px] border border-line bg-raised p-0.5"
        >
          {MODE_OPTIONS.map((option) => {
            const selected = mode === option.value;
            return (
              <button
                key={option.value}
                type="button"
                role="radio"
                aria-checked={selected}
                onClick={() => {
                  setMode(option.value);
                  setStep1Error(null);
                }}
                className={`rounded-[6px] px-3 py-1.5 text-sm font-medium transition-colors ${
                  selected
                    ? 'bg-surface text-ink shadow-sm'
                    : 'text-ink-muted hover:bg-surface/50 hover:text-ink'
                }`}
              >
                {option.label}
              </button>
            );
          })}
        </div>
      )}

      {/* Step 1: Explore, loading previous directions */}
      {step === 1 && !onboardJobId && !exploreJobId && isExplore && loadingFirstDirections && (
        <div className="rounded-[12px] border border-line bg-surface p-6 text-sm text-ink-muted">
          Checking for directions you already have…
        </div>
      )}

      {/* Step 1: Explore, directions shown */}
      {step === 1 && !onboardJobId && !exploreJobId && isExplore && hasDirections && (
        <section aria-labelledby="directions-heading" className="space-y-4">
          <div className="flex flex-wrap items-end justify-between gap-2">
            <div className="min-w-0 flex-1 space-y-0.5">
              <h2 id="directions-heading" className="text-base font-medium text-ink">
                Directions that could fit you
              </h2>
              <p className="text-xs text-ink-muted">
                Pick the one closest to what you want. Sidequest builds your plan around it.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setDirections([])}
              className="shrink-0 text-xs font-medium text-ink-muted underline hover:text-ink"
            >
              Change my answers
            </button>
          </div>

          {step1Error && <Banner tone="error">{step1Error}</Banner>}

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {directionList.map((direction, idx) => (
              <DirectionCard
                key={`${idx}-${direction.role}`}
                direction={direction}
                disabled={submittingStep1}
                onChoose={(d) => void handleChooseDirection(d)}
              />
            ))}
          </div>

          <p className="text-xs text-ink-faint">
            Based on typical postings for this role, not a live job.
          </p>
        </section>
      )}

      {/* Step 1: Explore form */}
      {step === 1 && !onboardJobId && !exploreJobId && isExplore && !hasDirections && !loadingFirstDirections && (
        <form onSubmit={(e) => void handleShowDirections(e)} className="space-y-5">
          {directionsError && (
            <Banner tone="error" action={retryDirectionsButton}>
              {directionsError}
            </Banner>
          )}

          {backgroundField}

          <div className="grid grid-cols-1 gap-4 rounded-[12px] border border-line bg-surface p-5 sm:grid-cols-2">
            <div>
              <label htmlFor="explore-region" className="block text-sm font-medium text-ink">
                Region or remote
              </label>
              <input
                id="explore-region"
                type="text"
                value={region}
                onChange={(e) => setRegion(e.target.value)}
                placeholder="e.g. India, UK, US remote"
                className="mt-1.5 w-full min-w-0 rounded-[8px] border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
              />
            </div>

            <div>
              <label htmlFor="explore-hours" className="block text-sm font-medium text-ink">
                Hours per week
              </label>
              <input
                id="explore-hours"
                type="number"
                min={1}
                max={60}
                step={0.5}
                required
                value={exploreHours}
                onChange={(e) => setExploreHours(e.target.value)}
                className="mt-1.5 w-full min-w-0 rounded-[8px] border border-line bg-surface px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
              />
              <p className="mt-1 text-xs text-ink-faint">
                2-3 hours a week is enough to build a learning habit.
              </p>
            </div>

            <div className="sm:col-span-2">
              <label htmlFor="explore-interests" className="block text-sm font-medium text-ink">
                {"Anything you're curious about?"}{' '}
                <span className="font-normal text-ink-faint">(optional)</span>
              </label>
              <input
                id="explore-interests"
                type="text"
                value={interests}
                onChange={(e) => setInterests(e.target.value)}
                placeholder="e.g. spreadsheets, people, health, building things with code"
                className="mt-1.5 w-full min-w-0 rounded-[8px] border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
              />
            </div>
          </div>

          {step1Error && <Banner tone="error">{step1Error}</Banner>}

          <div className="flex items-center justify-end">
            <button
              type="submit"
              disabled={submittingStep1}
              className="rounded-[8px] bg-accent px-4 py-2 text-[14px] font-medium text-on-accent hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
            >
              {submittingStep1 ? 'Starting...' : 'Show me directions'}
            </button>
          </div>
        </form>
      )}

      {/* Step 1: Form */}
      {step === 1 && !onboardJobId && !exploreJobId && !isExplore && (
        <form onSubmit={(e) => void handleStep1Submit(e)} className="space-y-5">
          {backgroundField}

          <div className="grid grid-cols-1 gap-4 rounded-[12px] border border-line bg-surface p-5 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label htmlFor="target-role" className="block text-sm font-medium text-ink">
                Target role
              </label>
              <input
                id="target-role"
                type="text"
                required
                value={role}
                onChange={(e) => setRole(e.target.value)}
                placeholder="e.g. Data Analyst, Clinical Research Coordinator, Backend Engineer"
                className="mt-1.5 w-full min-w-0 rounded-[8px] border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
              />
            </div>

            <div>
              <label htmlFor="target-seniority" className="block text-sm font-medium text-ink">
                Seniority
              </label>
              <select
                id="target-seniority"
                value={seniority}
                onChange={(e) => setSeniority(e.target.value as Seniority)}
                className="mt-1.5 w-full min-w-0 rounded-[8px] border border-line bg-surface px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
              >
                <option value="entry">Entry</option>
                <option value="mid">Mid</option>
                <option value="senior">Senior</option>
              </select>
            </div>

            <div>
              <label htmlFor="target-region" className="block text-sm font-medium text-ink">
                Region or remote
              </label>
              <input
                id="target-region"
                type="text"
                value={region}
                onChange={(e) => setRegion(e.target.value)}
                placeholder="e.g. India, UK, US remote"
                className="mt-1.5 w-full min-w-0 rounded-[8px] border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
              />
            </div>

            <div>
              <label htmlFor="hours-per-week" className="block text-sm font-medium text-ink">
                Hours per week
              </label>
              <input
                id="hours-per-week"
                type="number"
                min={1}
                max={60}
                step={0.5}
                required
                value={hoursPerWeek}
                onChange={(e) => setHoursPerWeek(e.target.value)}
                className="mt-1.5 w-full min-w-0 rounded-[8px] border border-line bg-surface px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
              />
              <p className="mt-1 text-xs text-ink-faint">
                6 h/week is about 1 block a day on weekdays.
              </p>
            </div>

            <div>
              <label htmlFor="target-deadline" className="block text-sm font-medium text-ink">
                Deadline <span className="font-normal text-ink-faint">(optional)</span>
              </label>
              <input
                id="target-deadline"
                type="date"
                value={deadline}
                onChange={(e) => setDeadline(e.target.value)}
                className="mt-1.5 w-full min-w-0 rounded-[8px] border border-line bg-surface px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
              />
              <p className="mt-1 text-xs text-ink-faint">Defaults to 12 weeks if left blank.</p>
            </div>
          </div>

          <div className="space-y-4 rounded-[12px] border border-line bg-surface p-5">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0 flex-1 space-y-0.5">
                <h2 className="text-base font-medium text-ink">Target job postings (1–5)</h2>
                <p className="text-xs text-ink-muted">
                  No posting yet? Copy one from a company careers page; 1 is enough, 3 is better.
                </p>
              </div>
              {postings.length < MAX_POSTINGS && (
                <button
                  type="button"
                  onClick={addPosting}
                  className="shrink-0 rounded-[8px] border border-line bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-raised"
                >
                  + Add posting
                </button>
              )}
            </div>

            <div className="space-y-4">
              {postings.map((posting, index) => (
                <div
                  key={posting.id}
                  className="space-y-3 rounded-[8px] bg-raised p-3.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium text-ink-muted">
                      Posting {index + 1}
                    </span>
                    {postings.length > 1 && (
                      <button
                        type="button"
                        onClick={() => removePosting(posting.id)}
                        className="text-xs text-ink-faint underline hover:text-ink"
                      >
                        Remove
                      </button>
                    )}
                  </div>

                  {/* Paste text first */}
                  <div>
                    <label
                      htmlFor={`posting-text-${posting.id}`}
                      className="block text-xs font-medium text-ink"
                    >
                      Paste job description
                    </label>
                    <textarea
                      id={`posting-text-${posting.id}`}
                      rows={5}
                      value={posting.text}
                      onChange={(e) => updatePosting(posting.id, 'text', e.target.value)}
                      placeholder="Paste the job description, requirements, and any named certifications or licenses."
                      className="mt-1 w-full min-w-0 rounded-[8px] border border-line bg-surface px-3 py-2 text-sm leading-relaxed text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
                    />
                  </div>

                  {/* Optional public URL second */}
                  <div>
                    <label
                      htmlFor={`posting-url-${posting.id}`}
                      className="block text-xs text-ink-muted"
                    >
                      Or public posting URL <span className="text-ink-faint">(optional)</span>
                    </label>
                    <input
                      id={`posting-url-${posting.id}`}
                      type="url"
                      value={posting.url}
                      onChange={(e) => updatePosting(posting.id, 'url', e.target.value)}
                      placeholder="https://company.com/careers/role"
                      className="mt-1 w-full min-w-0 rounded-[8px] border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent focus:outline-none"
                    />
                    <p className="mt-1 text-xs text-ink-faint">
                      Not LinkedIn, Naukri or Indeed; paste the text instead.
                    </p>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {step1Error && <Banner tone="error">{step1Error}</Banner>}

          <div className="flex items-center justify-end">
            <button
              type="submit"
              disabled={submittingStep1}
              className="rounded-[8px] bg-accent px-4 py-2 text-[14px] font-medium text-on-accent hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
            >
              {submittingStep1 ? 'Starting...' : 'Analyze background and postings'}
            </button>
          </div>
        </form>
      )}

      {/* Step 2: Waiting card replaces Step 2 content while plan builds */}
      {step === 2 && planJobId && (
        <WaitingChecklistCard
          jobId={planJobId}
          title="Building your plan"
          steps={PLAN_CHECKLIST}
          resolveStage={planStageIndex}
          onDone={handlePlanDone}
          onRetried={(newJob) => {
            seenActiveJobIdsRef.current.add(newJob.id);
            setPlanJobId(newJob.id);
          }}
          onSwitchProvider={onSwitchProvider}
          onBack={() => setPlanJobId(null)}
          backLabel="Back to skills"
        />
      )}

      {/* Step 2: Decoded postings + 3-way segmented skill controls */}
      {step === 2 && !planJobId && (
        <div className="space-y-5">
          {step2Error && (
            <Banner
              tone="error"
              action={
                <button
                  type="button"
                  onClick={() => void loadStep2Data()}
                  className="rounded-[8px] border border-danger bg-surface px-3 py-1 text-[12px] font-medium text-danger hover:bg-danger-soft transition-colors"
                >
                  Retry
                </button>
              }
            >
              {step2Error}
            </Banner>
          )}

          {loadingStep2 && !hasLoadedStep2 ? (
            <div className="rounded-[12px] border border-line bg-surface p-6 text-sm text-ink-muted">
              Loading extracted requirements and skills…
            </div>
          ) : (
            <>
              <MarketNote />

              {/* What your target jobs ask for */}
              {decodedPostings.length > 0 && (
                <section
                  aria-labelledby="target-jobs-heading"
                  className="space-y-3 rounded-[12px] border border-line bg-surface p-5"
                >
                  <div className="space-y-0.5">
                    <h2 id="target-jobs-heading" className="text-base font-medium text-ink">
                      What your target jobs ask for
                    </h2>
                    <p className="text-xs text-ink-muted">
                      Extracted directly from the postings you shared.
                    </p>
                  </div>

                  <div className="space-y-3">
                    {decodedPostings.map((posting, idx) => {
                      const mustItems = posting.items.filter(
                        (it) => it.requirement.kind === 'must',
                      );
                      const niceItems = posting.items.filter(
                        (it) => it.requirement.kind === 'nice',
                      );
                      const gateNames = Array.from(
                        new Set([
                          ...posting.gates,
                          ...posting.items
                            .filter((it) => it.gap_type === 'gate')
                            .map((it) => it.requirement.name),
                        ]),
                      ).filter(Boolean);

                      return (
                        <div
                          key={posting.posting_id || idx}
                          className="space-y-3 rounded-[8px] bg-raised p-3.5"
                        >
                          <div>
                            <h3 className="font-sans text-sm font-semibold text-ink">
                              {posting.title || `Posting ${idx + 1}`}
                              {posting.company ? (
                                <span className="font-normal text-ink-muted">
                                  {' '}
                                  · {posting.company}
                                </span>
                              ) : null}
                            </h3>
                          </div>

                          {gateNames.length > 0 && (
                            <Banner tone="warning">
                              <span className="font-medium">{GAP_LABEL.gate}: </span>
                              {gateNames.join(', ')}
                            </Banner>
                          )}

                          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                            <div className="space-y-1.5">
                              <p className="text-[12px] font-medium text-ink-muted">
                                Must-haves ({mustItems.length})
                              </p>
                              {mustItems.length === 0 ? (
                                <p className="text-[12px] text-ink-muted">None listed.</p>
                              ) : (
                                <ul className="space-y-1 text-xs text-ink">
                                  {mustItems.map((it, itemIdx) => (
                                    <li
                                      key={`${it.requirement.skill_id}-${itemIdx}`}
                                      className="flex flex-wrap items-center gap-1.5"
                                    >
                                      <span>{it.requirement.name}</span>
                                      {it.gap_type === 'gate' && (
                                        <Tag tone="rose">{GAP_LABEL.gate}</Tag>
                                      )}
                                    </li>
                                  ))}
                                </ul>
                              )}
                            </div>

                            <div className="space-y-1.5">
                              <p className="text-[12px] font-medium text-ink-muted">
                                Nice-to-haves ({niceItems.length})
                              </p>
                              {niceItems.length === 0 ? (
                                <p className="text-[12px] text-ink-muted">None listed.</p>
                              ) : (
                                <ul className="space-y-1 text-xs text-ink-muted">
                                  {niceItems.map((it, itemIdx) => (
                                    <li
                                      key={`${it.requirement.skill_id}-${itemIdx}`}
                                      className="flex flex-wrap items-center gap-1.5"
                                    >
                                      <span>{it.requirement.name}</span>
                                      {it.gap_type === 'gate' && (
                                        <Tag tone="rose">{GAP_LABEL.gate}</Tag>
                                      )}
                                    </li>
                                  ))}
                                </ul>
                              )}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </section>
              )}

              {/* Skills grouped with 3-way segmented control */}
              <section
                aria-labelledby="skills-group-heading"
                className="space-y-4 rounded-[12px] border border-line bg-surface p-5"
              >
                <div className="space-y-1">
                  <h2 id="skills-group-heading" className="font-serif text-[18px] font-medium text-ink">
                    Asked by your target jobs ({askedSkills.length})
                  </h2>
                  <p className="text-[13px] leading-relaxed text-ink-secondary">
                    Mark what you already know. Your plan skips what you&apos;re confident in; you
                    can prove it later with Test out.
                  </p>
                </div>

                {skills.length === 0 && !step2Error ? (
                  <p className="py-3 text-[14px] text-ink-muted">
                    No skills extracted yet. Go back to Step 1 to add your background and postings.
                  </p>
                ) : askedSkills.length > 0 ? (
                  <div className="divide-y divide-line">
                    {askedSkills.map((skill) => renderSkillRow(skill))}
                  </div>
                ) : null}

                {otherSkills.length > 0 && (
                  <div className="space-y-2 border-t border-line pt-4">
                    <h3 className="font-sans text-[12px] font-medium text-ink-muted">
                      Also from your background ({otherSkills.length})
                    </h3>
                    <div className="divide-y divide-line">
                      {otherSkills.map((skill) => renderSkillRow(skill))}
                    </div>
                  </div>
                )}
              </section>
            </>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3">
            <button
              type="button"
              onClick={() => setStep(1)}
              className="rounded-[8px] border border-line bg-surface px-3.5 py-2 text-sm font-medium text-ink hover:bg-raised"
            >
              Back to Step 1
            </button>
            <button
              type="button"
              onClick={() => void handleBuildPlan()}
              disabled={buildingPlan || (loadingStep2 && !hasLoadedStep2)}
              className="rounded-[8px] bg-accent px-4 py-2 text-[14px] font-medium text-on-accent hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
            >
              {buildingPlan ? 'Starting...' : 'Build my plan'}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
