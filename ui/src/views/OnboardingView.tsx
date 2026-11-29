import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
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
} from '../api/client';
import {
  type DecodedPosting,
  type Direction,
  type Job,
  type Level,
  type OnboardingPostingInput,
  type Seniority,
  type SkillState,
} from '../api/types';
import { Banner } from '../components/Banner';
import { Logo, TrailPattern } from '../components/brand';
import { DirectionCard } from '../components/DirectionCard';
import { JobProgress } from '../components/JobProgress';
import { MarketNote } from '../components/MarketNote';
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
const HOUR_PRESETS = ['4', '6', '8', '10'];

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
    step.includes('order') ||
    step.includes('module') ||
    step.includes('syllabus') ||
    job.progress >= 0.35
  ) {
    return 1;
  }
  return 0;
}

// eslint-disable-next-line react-refresh/only-export-components
export function formatElapsed(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

interface WaitingChecklistCardProps {
  jobId: string;
  title: string;
  steps: readonly string[];
  resolveStage: (job: Job | null) => number;
  onDone: (job: Job) => void;
  onRetried: (job: Job) => void;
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
  return (
    <JobProgress
      jobId={jobId}
      title={title}
      steps={steps}
      resolveStage={resolveStage}
      onDone={onDone}
      onRetried={onRetried}
      onSwitchProvider={onSwitchProvider}
      onBack={onBack}
      backLabel={backLabel}
    />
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
    if (initialStep === 2) return 2;
    if (isJobActive(activeJob)) {
      return activeJob.kind === 'plan' || activeJob.kind === 'plan_rest' ? 2 : 1;
    }
    return 1;
  });

  const [mode, setMode] = useState<OnboardingMode>(initialDraft.mode);
  const [backgroundText, setBackgroundText] = useState(initialDraft.backgroundText);
  const [role, setRole] = useState(initialDraft.role);
  const [seniority, setSeniority] = useState<Seniority>(initialDraft.seniority);
  const [region, setRegion] = useState(initialDraft.region);
  const [hoursPerWeek, setHoursPerWeek] = useState(initialDraft.hoursPerWeek);
  const [deadline, setDeadline] = useState(initialDraft.deadline);
  const [postings, setPostings] = useState<PostingDraft[]>(initialDraft.postings);
  const [interests, setInterests] = useState(initialDraft.interests);
  const [exploreHours, setExploreHours] = useState(initialDraft.exploreHours);

  const [directions, setDirections] = useState<Direction[] | null>(null);
  const [loadingDirections, setLoadingDirections] = useState(false);
  const [directionsError, setDirectionsError] = useState<string | null>(null);

  const [uploadingPdf, setUploadingPdf] = useState(false);
  const [pdfNotice, setPdfNotice] = useState<string | null>(null);

  const [step1Error, setStep1Error] = useState<string | null>(null);
  const [submittingStep1, setSubmittingStep1] = useState(false);

  const [onboardJobId, setOnboardJobId] = useState<string | null>(() =>
    activeJob && isJobActive(activeJob) && activeJob.kind === 'onboard' ? activeJob.id : null,
  );
  const [exploreJobId, setExploreJobId] = useState<string | null>(() =>
    activeJob && isJobActive(activeJob) && activeJob.kind === 'explore' ? activeJob.id : null,
  );
  const [onboardFromExplore, setOnboardFromExplore] = useState(false);

  const [skills, setSkills] = useState<SkillState[]>([]);
  const [decodedPostings, setDecodedPostings] = useState<DecodedPosting[]>([]);
  const [loadingStep2, setLoadingStep2] = useState(false);
  const [hasLoadedStep2, setHasLoadedStep2] = useState(false);
  const [step2Error, setStep2Error] = useState<string | null>(null);
  const [savingSkillId, setSavingSkillId] = useState<string | null>(null);
  const [buildingPlan, setBuildingPlan] = useState(false);

  const [planJobId, setPlanJobId] = useState<string | null>(() =>
    activeJob && isJobActive(activeJob) && (activeJob.kind === 'plan' || activeJob.kind === 'plan_rest')
      ? activeJob.id
      : null,
  );

  const seenActiveJobIdsRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    if (!activeJob) return;
    if (seenActiveJobIdsRef.current.has(activeJob.id)) return;
    if (!isJobActive(activeJob)) return;
    seenActiveJobIdsRef.current.add(activeJob.id);

    if (activeJob.kind === 'onboard') {
      setOnboardJobId(activeJob.id);
      setStep(1);
    } else if (activeJob.kind === 'explore') {
      setExploreJobId(activeJob.id);
      setStep(1);
    } else if (activeJob.kind === 'plan' || activeJob.kind === 'plan_rest') {
      setPlanJobId(activeJob.id);
      setStep(2);
    }
  }, [activeJob]);

  // Persist draft to local storage
  useEffect(() => {
    saveDraft(DRAFT_KEY, {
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
    });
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
      } else {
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
    setPdfNotice(null);
    setStep1Error(null);
    try {
      const res = await uploadResume(file);
      setBackgroundText(res.text);
      setPdfNotice('Loaded resume. You can review and edit your background below.');
    } catch (err) {
      setStep1Error(getErrorMessage(err));
    } finally {
      setUploadingPdf(false);
      e.target.value = '';
    }
  };

  const addPosting = () => {
    if (postings.length >= MAX_POSTINGS) return;
    const nextId = postings.length > 0 ? Math.max(...postings.map((p) => p.id)) + 1 : 1;
    setPostings([...postings, { id: nextId, url: '', text: '' }]);
  };

  const removePosting = (id: number) => {
    if (postings.length <= 1) return;
    setPostings(postings.filter((p) => p.id !== id));
  };

  const updatePosting = (id: number, field: 'url' | 'text', value: string) => {
    setPostings(postings.map((p) => (p.id === id ? { ...p, [field]: value } : p)));
  };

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

  const handleExploreSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setStep1Error(null);
    const bgTrimmed = backgroundText.trim();
    if (!bgTrimmed) {
      setStep1Error('Paste your background or upload a PDF resume first.');
      return;
    }
    const parsedHours = Number.parseFloat(exploreHours);
    if (!Number.isFinite(parsedHours) || parsedHours <= 0) {
      setStep1Error('Enter a valid number of hours per week.');
      return;
    }
    setSubmittingStep1(true);
    try {
      const job = await startExplore({
        background_text: bgTrimmed,
        interests: interests.trim(),
        region: region.trim(),
      });
      seenActiveJobIdsRef.current.add(job.id);
      setExploreJobId(job.id);
    } catch (err) {
      setStep1Error(getErrorMessage(err));
    } finally {
      setSubmittingStep1(false);
    }
  };

  const handleChooseDirection = async (direction: Direction) => {
    setStep1Error(null);
    const bgTrimmed = backgroundText.trim();
    if (!bgTrimmed) {
      setStep1Error('Paste your background or upload a PDF resume first.');
      return;
    }
    const parsedHours = Number.parseFloat(exploreHours || hoursPerWeek);
    if (!Number.isFinite(parsedHours) || parsedHours <= 0) {
      setStep1Error('Enter a valid number of hours per week.');
      return;
    }
    setSubmittingStep1(true);
    try {
      const job = await submitOnboarding({
        background_text: bgTrimmed,
        role: direction.role,
        seniority: direction.seniority,
        region: region.trim(),
        hours_per_week: parsedHours,
        deadline: deadline.trim() || undefined,
        postings: [],
      });
      seenActiveJobIdsRef.current.add(job.id);
      setOnboardJobId(job.id);
      setOnboardFromExplore(true);
    } catch (err) {
      setStep1Error(getErrorMessage(err));
    } finally {
      setSubmittingStep1(false);
    }
  };

  const handleStep1Submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setStep1Error(null);
    const bgTrimmed = backgroundText.trim();
    const roleTrimmed = role.trim();
    const parsedHours = Number.parseFloat(hoursPerWeek);

    if (!bgTrimmed) {
      setStep1Error('Paste your background or upload a PDF resume first.');
      return;
    }
    if (!roleTrimmed) {
      setStep1Error('Enter the role you are aiming for.');
      return;
    }
    if (!Number.isFinite(parsedHours) || parsedHours <= 0) {
      setStep1Error('Enter a valid number of hours per week.');
      return;
    }

    const validPostings: OnboardingPostingInput[] = postings
      .map((p) => ({
        url: p.url.trim() || undefined,
        text: p.text.trim() || undefined,
      }))
      .filter((p) => Boolean(p.url || p.text));

    if (validPostings.length === 0) {
      setStep1Error('Add at least 1 job posting (paste the text or enter a public URL).');
      return;
    }

    setSubmittingStep1(true);
    try {
      const job = await submitOnboarding({
        background_text: bgTrimmed,
        role: roleTrimmed,
        seniority,
        region: region.trim(),
        hours_per_week: parsedHours,
        deadline: deadline.trim() || undefined,
        postings: validPostings,
      });
      seenActiveJobIdsRef.current.add(job.id);
      setOnboardJobId(job.id);
      setOnboardFromExplore(false);
    } catch (err) {
      setStep1Error(getErrorMessage(err));
    } finally {
      setSubmittingStep1(false);
    }
  };

  const handleOnboardDone = () => {
    setOnboardJobId(null);
    setStep(2);
  };

  const handleExploreDone = () => {
    setExploreJobId(null);
    void loadDirections();
  };

  const handleSetSkillLevel = async (skill: SkillState, newLevel: Level) => {
    setStep2Error(null);
    setSavingSkillId(skill.skill_id);
    const previousLevel = skill.level;
    setSkills((prev) =>
      prev.map((s) => (s.skill_id === skill.skill_id ? { ...s, level: newLevel } : s)),
    );
    try {
      await updateSkillLevel(skill.skill_id, newLevel);
    } catch (err) {
      setSkills((prev) =>
        prev.map((s) => (s.skill_id === skill.skill_id ? { ...s, level: previousLevel } : s)),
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

  const handlePlanDone = () => {
    setPlanJobId(null);
    saveDraft(DRAFT_KEY, null);
    onComplete();
  };

  const { askedSkills, otherSkills, requirementKindBySkill } = useMemo(() => {
    const kindMap = new Map<string, 'must' | 'nice'>();
    for (const posting of decodedPostings) {
      for (const item of posting.items) {
        if (item.requirement.skill_id) {
          const existing = kindMap.get(item.requirement.skill_id);
          if (item.requirement.kind === 'must' || !existing) {
            kindMap.set(item.requirement.skill_id, item.requirement.kind);
          }
        }
      }
    }

    if (kindMap.size === 0) {
      const sorted = [...skills].sort((a, b) => a.name.localeCompare(b.name));
      return { askedSkills: sorted, otherSkills: [], requirementKindBySkill: kindMap };
    }

    const asked: SkillState[] = [];
    const other: SkillState[] = [];
    skills.forEach((skill) => {
      if (kindMap.has(skill.skill_id)) {
        asked.push(skill);
      } else {
        other.push(skill);
      }
    });

    asked.sort((a, b) => {
      const aMust = kindMap.get(a.skill_id) === 'must' ? 0 : 1;
      const bMust = kindMap.get(b.skill_id) === 'must' ? 0 : 1;
      if (aMust !== bMust) return aMust - bMust;
      return a.name.localeCompare(b.name);
    });
    other.sort((a, b) => a.name.localeCompare(b.name));

    return { askedSkills: asked, otherSkills: other, requirementKindBySkill: kindMap };
  }, [skills, decodedPostings]);

  const targetGapsCount = useMemo(() => {
    return skills.filter((s) => s.level === 0).length;
  }, [skills]);

  const isExplore = mode === 'explore';
  const directionList = directions ?? [];
  const hasDirections = directionList.length > 0;
  const loadingFirstDirections = directions === null && loadingDirections;

  // Render Skill Card with clean level toggle chips
  const renderSkillCard = (skill: SkillState) => {
    const reqKind = requirementKindBySkill.get(skill.skill_id);
    const isSaving = savingSkillId === skill.skill_id;

    return (
      <div
        key={skill.skill_id}
        className="card-paper p-5 flex flex-col justify-between space-y-3 transition-colors hover:border-border-strong"
      >
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="type-h3 text-ink">{skill.name}</h3>
            {reqKind === 'must' ? (
              <Tag tone="rose">Must-have</Tag>
            ) : reqKind === 'nice' ? (
              <Tag tone="stone">Nice-to-have</Tag>
            ) : (
              <Tag tone="stone">Background</Tag>
            )}
          </div>
          {skill.evidence.length > 0 && (
            <p className="text-[13px] text-ink-muted leading-relaxed line-clamp-2">
              {skill.evidence.join(' · ')}
            </p>
          )}
        </div>

        {/* Level toggle styled with clean tactile chips */}
        <div className="pt-2 border-t border-border flex flex-wrap items-center gap-1.5" role="radiogroup" aria-label={`${skill.name} state`}>
          <button
            type="button"
            role="radio"
            aria-checked={skill.level === 0}
            disabled={isSaving}
            title="Schedule this from scratch"
            onClick={() => void handleSetSkillLevel(skill, 0)}
            className={`cursor-pointer px-2.5 py-1 text-xs font-semibold rounded-[var(--radius-sm)] border transition-colors ${
              skill.level === 0
                ? 'bg-accent text-on-accent border-accent'
                : 'bg-surface-muted text-ink-muted border-border hover:text-ink hover:border-border-strong'
            }`}
          >
            Teach me
          </button>
          <button
            type="button"
            role="radio"
            aria-checked={skill.level === 1}
            disabled={isSaving}
            title="Schedule a shorter refresher, then prove it"
            onClick={() => void handleSetSkillLevel(skill, 1)}
            className={`cursor-pointer px-2.5 py-1 text-xs font-medium rounded-[var(--radius-sm)] border transition-colors ${
              skill.level === 1
                ? 'bg-surface text-ink border-border-strong font-semibold'
                : 'bg-surface-muted text-ink-muted border-border hover:text-ink hover:border-border-strong'
            }`}
          >
            I&apos;m familiar
          </button>
          <button
            type="button"
            role="radio"
            aria-checked={skill.level === 2}
            disabled={isSaving}
            title="Leave it out of my plan"
            onClick={() => void handleSetSkillLevel(skill, 2)}
            className={`cursor-pointer px-2.5 py-1 text-xs font-medium rounded-[var(--radius-sm)] border transition-colors ${
              skill.level === 2
                ? 'bg-surface text-ink border-border-strong font-semibold'
                : 'bg-surface-muted text-ink-muted border-border hover:text-ink hover:border-border-strong'
            }`}
          >
            I know this
          </button>
        </div>
      </div>
    );
  };

  return (
    <div className="w-full">
      {/* Step 1: Top Framing Band (Ochre Sun) */}
      {step === 1 && !onboardJobId && !exploreJobId && (
        <div className="bg-field-ochre text-on-ochre px-5 lg:px-8 py-6 lg:py-8 anim-poster-enter">
          <div className="max-w-[1080px] mx-auto">
            {/* Top bar with Logo & 2-step route indicator */}
            <div className="flex items-center justify-between gap-4">
              <Logo size={28} withWordmark tone="on-light" />
              <div className="flex items-center gap-2 select-none" aria-label="Onboarding steps">
                <span className="flex items-center gap-1.5 text-[13px] font-semibold text-[#161A18]">
                  <span className="w-2.5 h-2.5 rounded-full bg-[#161A18]" aria-hidden="true" />
                  1. Your route
                </span>
                <span className="w-6 h-[2px] bg-[#161A18]/30" aria-hidden="true" />
                <span className="flex items-center gap-1.5 text-[13px] font-medium text-[#161A18]/60">
                  <span className="w-2.5 h-2.5 rounded-full border border-[#161A18]/60" aria-hidden="true" />
                  2. Skill check
                </span>
              </div>
            </div>

            {/* Split header row */}
            <div className="flex items-end justify-between gap-8 mt-6">
              <div>
                <h1 className="type-hero text-on-ochre">
                  Chart your route.
                </h1>
                <p className="type-lead text-on-ochre-muted mt-3 max-w-[48ch]">
                  Tell Sidequest where you are today and the roles you want next.
                </p>
              </div>
              <div className="hidden lg:block shrink-0">
                <TrailPattern variant="waypoints" tone="ochre" className="w-[240px] h-[120px]" />
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Step 2: Top Framing Band (Ochre Sun) */}
      {step === 2 && !planJobId && (
        <div className="bg-field-ochre text-on-ochre px-5 lg:px-8 py-6 lg:py-8 anim-poster-enter">
          <div className="max-w-[1080px] mx-auto">
            {/* Top bar with Logo & step 2 active indicator */}
            <div className="flex items-center justify-between gap-4">
              <Logo size={28} withWordmark tone="on-light" />
              <div className="flex items-center gap-2 select-none" aria-label="Onboarding steps">
                <span className="flex items-center gap-1.5 text-[13px] font-medium text-[#161A18]/80">
                  <span className="w-4 h-4 rounded-full bg-[#123A30] text-[#F6F2E9] inline-flex items-center justify-center shrink-0" aria-hidden="true">
                    <svg viewBox="0 0 12 12" width="10" height="10" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <polyline points="2.5 6 4.5 8.5 9.5 3.5" />
                    </svg>
                  </span>
                  1. Your route
                </span>
                <span className="w-6 h-[2px] bg-[#161A18]" aria-hidden="true" />
                <span className="flex items-center gap-1.5 text-[13px] font-semibold text-[#161A18]">
                  <span className="w-2.5 h-2.5 rounded-full bg-[#161A18]" aria-hidden="true" />
                  2. Skill check
                </span>
              </div>
            </div>

            {/* Split header row */}
            <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-6 sm:gap-8 mt-6">
              <div>
                <h1 className="type-hero text-on-ochre">
                  Check your gear.
                </h1>
                <p className="type-lead text-on-ochre-muted mt-2 max-w-[48ch]">
                  Mark what you already know so Sidequest schedules only real gaps.
                </p>
              </div>

              {/* Right summary readout */}
              <div className="flex items-center gap-6 bg-surface/30 px-5 py-3 rounded-[var(--radius-md)] border border-[#161A18]/15 shrink-0">
                <div>
                  <span className="num-display text-on-ochre">{skills.length}</span>
                  <span className="block text-[13px] text-on-ochre-muted font-medium">skills found</span>
                </div>
                <div className="w-[1px] h-10 bg-[#161A18]/20" aria-hidden="true" />
                <div>
                  <span className="num-display text-on-ochre">{targetGapsCount}</span>
                  <span className="block text-[13px] text-on-ochre-muted font-medium">gaps queued</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Step 1: Waiting Checklist Card */}
      {step === 1 && onboardJobId && (
        <WaitingChecklistCard
          jobId={onboardJobId}
          title="Scouting the trail."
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

      {/* Step 1: Explore Waiting Card */}
      {step === 1 && !onboardJobId && exploreJobId && (
        <WaitingChecklistCard
          jobId={exploreJobId}
          title="Mapping directions."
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

      {/* Step 2: Plan Waiting Card */}
      {step === 2 && planJobId && (
        <WaitingChecklistCard
          jobId={planJobId}
          title="Building your trail."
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

      {/* Step 1: Form Area */}
      {step === 1 && !onboardJobId && !exploreJobId && (
        <div className="max-w-[1080px] mx-auto px-5 lg:px-8 py-7 space-y-6 anim-poster-enter">
          {/* Mode switch (job in mind vs explore) */}
          <div className="flex items-center gap-2">
            <div
              role="radiogroup"
              aria-label="How would you like to start?"
              className="inline-flex rounded-[var(--radius-md)] border border-border bg-surface-muted p-1"
            >
              <button
                type="button"
                role="radio"
                aria-checked={mode === 'job'}
                onClick={() => {
                  setMode('job');
                  setStep1Error(null);
                }}
                className={`px-3.5 py-1.5 text-[14px] font-medium rounded-[var(--radius-sm)] transition-colors ${
                  mode === 'job'
                    ? 'bg-field-pine text-on-pine'
                    : 'text-ink-muted hover:text-ink'
                }`}
              >
                I have a job in mind
              </button>
              <button
                type="button"
                role="radio"
                aria-checked={mode === 'explore'}
                onClick={() => {
                  setMode('explore');
                  setStep1Error(null);
                  if (directions === null && !loadingDirections) {
                    void loadDirections();
                  }
                }}
                className={`px-3.5 py-1.5 text-[14px] font-medium rounded-[var(--radius-sm)] transition-colors ${
                  mode === 'explore'
                    ? 'bg-field-pine text-on-pine'
                    : 'text-ink-muted hover:text-ink'
                }`}
              >
                Not sure yet: show me directions
              </button>
            </div>
          </div>

          {step1Error && <Banner tone="error">{step1Error}</Banner>}
          {directionsError && <Banner tone="error">{directionsError}</Banner>}

          {/* Mode: Explore Directions Display */}
          {isExplore && hasDirections && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="type-h2 text-ink">
                  Directions that fit your background ({directionList.length})
                </h2>
                <button
                  type="button"
                  onClick={() => void loadDirections()}
                  className="btn-secondary !min-h-[34px] !text-xs !py-0 !px-3"
                >
                  Refresh directions
                </button>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                {directionList.map((direction) => (
                  <DirectionCard
                    key={`${direction.role}-${direction.seniority}`}
                    direction={direction}
                    disabled={submittingStep1}
                    onChoose={(d) => void handleChooseDirection(d)}
                  />
                ))}
              </div>
            </div>
          )}

          {/* Mode: Explore Loading or Form */}
          {isExplore && !hasDirections && (
            <form onSubmit={(e) => void handleExploreSubmit(e)} className="space-y-6">
              {loadingFirstDirections ? (
                <div className="card-paper p-8 text-center text-ink-muted">
                  Checking for directions matching your profile...
                </div>
              ) : (
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                  {/* Card 1: Where you are */}
                  <div className="card-paper p-6 space-y-4">
                    <h2 className="type-h3 text-ink">Where you are</h2>
                    <label className="flex flex-col items-center justify-center border-2 border-dashed border-border-strong rounded-[var(--radius-md)] p-5 cursor-pointer hover:bg-surface-muted transition-colors text-center">
                      <span className="text-sm font-semibold text-ink">
                        {uploadingPdf ? 'Extracting PDF...' : 'Upload PDF resume'}
                      </span>
                      <span className="text-xs text-ink-muted mt-0.5">Click to upload your resume</span>
                      <input
                        type="file"
                        accept="application/pdf,.pdf"
                        onChange={(e) => void handleResumeUpload(e)}
                        disabled={uploadingPdf}
                        className="sr-only"
                      />
                    </label>
                    {pdfNotice && <Banner tone="success">{pdfNotice}</Banner>}
                    <div>
                      <label htmlFor="explore-bg" className="block text-xs font-medium text-ink mb-1">
                        Or paste background summary
                      </label>
                      <textarea
                        id="explore-bg"
                        rows={6}
                        required
                        value={backgroundText}
                        onChange={(e) => setBackgroundText(e.target.value)}
                        placeholder="Paste your resume or a short summary of projects, degrees, and tools you already know."
                        className="w-full rounded-[var(--radius-md)] border border-border bg-surface p-3 text-[15px] text-ink placeholder:text-ink-muted focus:border-accent focus:outline-none"
                      />
                    </div>
                  </div>

                  {/* Card 2: Explore Options */}
                  <div className="card-paper p-6 space-y-4 flex flex-col justify-between">
                    <div className="space-y-4">
                      <h2 className="type-h3 text-ink">What interests you</h2>
                      <div>
                        <label htmlFor="explore-interests" className="block text-xs font-medium text-ink mb-1">
                          Interests & target topics <span className="font-normal text-ink-muted">(optional)</span>
                        </label>
                        <textarea
                          id="explore-interests"
                          rows={4}
                          value={interests}
                          onChange={(e) => setInterests(e.target.value)}
                          placeholder="e.g. Distributed systems, product analytics, medical devices, edge computing..."
                          className="w-full rounded-[var(--radius-md)] border border-border bg-surface p-3 text-[15px] text-ink placeholder:text-ink-muted focus:border-accent focus:outline-none"
                        />
                      </div>

                      <div>
                        <label htmlFor="explore-hours" className="block text-xs font-medium text-ink mb-1">
                          Weekly hours to explore
                        </label>
                        <input
                          id="explore-hours"
                          type="number"
                          min={1}
                          max={40}
                          value={exploreHours}
                          onChange={(e) => setExploreHours(e.target.value)}
                          className="w-full rounded-[var(--radius-md)] border border-border bg-surface p-2.5 text-[15px] text-ink focus:border-accent focus:outline-none"
                        />
                      </div>
                    </div>

                    <div className="pt-4 flex items-center justify-between border-t border-border">
                      <button
                        type="button"
                        onClick={onSwitchProvider}
                        className="text-sm font-medium text-ink-muted hover:text-ink underline underline-offset-2"
                      >
                        Switch provider
                      </button>
                      <button
                        type="submit"
                        disabled={submittingStep1}
                        className="btn-primary"
                      >
                        {submittingStep1 ? 'Finding...' : 'Show directions'}
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </form>
          )}

          {/* Mode: Job In Mind Form */}
          {!isExplore && (
            <form onSubmit={(e) => void handleStep1Submit(e)} className="space-y-6">
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                {/* Card 1: Where you are */}
                <div className="card-paper p-6 space-y-4">
                  <div className="flex items-center justify-between">
                    <h2 className="type-h3 text-ink">Where you are</h2>
                    <span className="text-xs text-ink-muted">Step 1 of 2</span>
                  </div>

                  {/* PDF resume dropzone */}
                  <label className="group flex flex-col items-center justify-center border-2 border-dashed border-border-strong rounded-[var(--radius-md)] p-6 cursor-pointer hover:bg-surface-muted transition-all active:scale-[0.99] text-center">
                    <svg
                      viewBox="0 0 32 32"
                      width="32"
                      height="32"
                      fill="none"
                      className="mb-2 text-ink-muted group-hover:text-ink transition-colors"
                      aria-hidden="true"
                    >
                      <path
                        d="M7 4h12l6 6v18H7V4z"
                        fill="var(--color-surface-muted)"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinejoin="round"
                      />
                      <path
                        d="M19 4v6h6"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                      <line
                        x1="11"
                        y1="16"
                        x2="21"
                        y2="16"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                      />
                      <line
                        x1="11"
                        y1="21"
                        x2="18"
                        y2="21"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                      />
                      <circle cx="21" cy="21" r="1.5" fill="var(--color-accent)" />
                    </svg>
                    <span className="text-sm font-semibold text-ink">
                      {uploadingPdf ? 'Extracting PDF...' : 'Upload PDF resume'}
                    </span>
                    <span className="text-xs text-ink-muted mt-1">
                      Click to upload your resume (parsed 100% locally)
                    </span>
                    <input
                      type="file"
                      accept="application/pdf,.pdf"
                      onChange={(e) => void handleResumeUpload(e)}
                      disabled={uploadingPdf}
                      className="sr-only"
                    />
                  </label>

                  {pdfNotice && <Banner tone="success">{pdfNotice}</Banner>}

                  <div>
                    <label htmlFor="resume-paste" className="block text-xs font-medium text-ink mb-1">
                      Or paste background & experience
                    </label>
                    <textarea
                      id="resume-paste"
                      rows={8}
                      required
                      value={backgroundText}
                      onChange={(e) => setBackgroundText(e.target.value)}
                      placeholder="Paste your resume or a short summary of your experience, projects, degrees, and tools you already use."
                      className="w-full rounded-[var(--radius-md)] border border-border bg-surface p-3 text-[15px] leading-relaxed text-ink placeholder:text-ink-muted focus:border-accent focus:outline-none"
                    />
                  </div>
                </div>

                {/* Card 2: Where you want to go */}
                <div className="card-paper p-6 space-y-4">
                  <div className="flex items-center justify-between">
                    <h2 className="type-h3 text-ink">Where you want to go</h2>
                    <span className="text-xs text-ink-muted">Target postings</span>
                  </div>

                  <div>
                    <label htmlFor="target-role" className="block text-xs font-medium text-ink mb-1">
                      Target role title
                    </label>
                    <input
                      id="target-role"
                      type="text"
                      required
                      value={role}
                      onChange={(e) => setRole(e.target.value)}
                      placeholder="e.g. Data Analyst, Backend Engineer, Product Manager"
                      className="w-full rounded-[var(--radius-md)] border border-border bg-surface px-3 py-2 text-[15px] text-ink placeholder:text-ink-muted focus:border-accent focus:outline-none"
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label htmlFor="target-seniority" className="block text-xs font-medium text-ink mb-1">
                        Seniority
                      </label>
                      <select
                        id="target-seniority"
                        value={seniority}
                        onChange={(e) => setSeniority(e.target.value as Seniority)}
                        className="w-full rounded-[var(--radius-md)] border border-border bg-surface px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
                      >
                        <option value="entry">Entry</option>
                        <option value="mid">Mid</option>
                        <option value="senior">Senior</option>
                      </select>
                    </div>

                    <div>
                      <label htmlFor="target-region" className="block text-xs font-medium text-ink mb-1">
                        Region / Remote
                      </label>
                      <input
                        id="target-region"
                        type="text"
                        value={region}
                        onChange={(e) => setRegion(e.target.value)}
                        placeholder="e.g. India, US remote"
                        className="w-full rounded-[var(--radius-md)] border border-border bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-muted focus:border-accent focus:outline-none"
                      />
                    </div>
                  </div>

                  {/* Weekly hours pill selector */}
                  <div>
                    <label className="block text-xs font-medium text-ink mb-1.5">
                      Weekly study hours
                    </label>
                    <div className="flex flex-wrap items-center gap-2">
                      {HOUR_PRESETS.map((preset) => (
                        <button
                          key={preset}
                          type="button"
                          onClick={() => setHoursPerWeek(preset)}
                          className={`num-ui px-3.5 py-1.5 text-sm rounded-[var(--radius-sm)] border transition-colors ${
                            hoursPerWeek === preset
                              ? 'bg-field-pine text-on-pine border-field-pine font-semibold'
                              : 'bg-surface border-border text-ink hover:border-border-strong'
                          }`}
                        >
                          {preset}h
                        </button>
                      ))}
                      <div className="flex items-center gap-1.5 ml-2">
                        <input
                          id="hours-per-week"
                          type="number"
                          min={1}
                          max={60}
                          step={0.5}
                          required
                          value={hoursPerWeek}
                          onChange={(e) => setHoursPerWeek(e.target.value)}
                          className="w-16 rounded-[var(--radius-sm)] border border-border bg-surface px-2 py-1 text-sm num-ui text-ink focus:border-accent focus:outline-none"
                        />
                        <span className="text-xs text-ink-muted">h/wk</span>
                      </div>
                    </div>
                    <p className="text-[12px] text-ink-muted mt-1">6h/week is about 1 block a day on weekdays.</p>
                  </div>

                  {/* Deadline input */}
                  <div>
                    <label htmlFor="target-deadline" className="block text-xs font-medium text-ink mb-1">
                      Target deadline <span className="font-normal text-ink-muted">(optional)</span>
                    </label>
                    <input
                      id="target-deadline"
                      type="date"
                      value={deadline}
                      onChange={(e) => setDeadline(e.target.value)}
                      className="w-full rounded-[var(--radius-md)] border border-border bg-surface px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none"
                    />
                  </div>

                  {/* Postings */}
                  <div className="space-y-3 pt-2 border-t border-border">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-medium text-ink">Job postings ({postings.length}/{MAX_POSTINGS})</span>
                      {postings.length < MAX_POSTINGS && (
                        <button
                          type="button"
                          onClick={addPosting}
                          className="text-xs font-semibold text-accent hover:underline"
                        >
                          + Add posting
                        </button>
                      )}
                    </div>

                    <div className="space-y-3">
                      {postings.map((p, idx) => (
                        <div key={p.id} className="rounded-[var(--radius-md)] border border-border bg-surface-muted p-3 space-y-2">
                          <div className="flex items-center justify-between">
                            <span className="text-[12px] font-semibold text-ink">Posting {idx + 1}</span>
                            {postings.length > 1 && (
                              <button
                                type="button"
                                onClick={() => removePosting(p.id)}
                                className="text-[11px] text-danger hover:underline"
                              >
                                Remove
                              </button>
                            )}
                          </div>
                          <textarea
                            rows={3}
                            value={p.text}
                            onChange={(e) => updatePosting(p.id, 'text', e.target.value)}
                            placeholder="Paste job description text & requirements..."
                            className="w-full rounded-[var(--radius-sm)] border border-border bg-surface p-2 text-[13px] text-ink placeholder:text-ink-muted focus:border-accent focus:outline-none"
                          />
                          <input
                            type="url"
                            value={p.url}
                            onChange={(e) => updatePosting(p.id, 'url', e.target.value)}
                            placeholder="Optional public posting URL"
                            className="w-full rounded-[var(--radius-sm)] border border-border bg-surface px-2.5 py-1 text-[12px] text-ink placeholder:text-ink-muted focus:border-accent focus:outline-none"
                          />
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </div>

              {/* Bottom bar */}
              <div className="flex items-center justify-between pt-4 border-t border-border">
                <button
                  type="button"
                  onClick={onSwitchProvider}
                  className="btn-secondary"
                >
                  Switch provider
                </button>
                <button
                  type="submit"
                  disabled={submittingStep1}
                  className="btn-primary"
                >
                  {submittingStep1 ? 'Analyzing route...' : 'Map my skill gaps'}
                </button>
              </div>
            </form>
          )}
        </div>
      )}

      {/* Step 2: Skills Review Area */}
      {step === 2 && !planJobId && (
        <>
          <div className="max-w-[1080px] mx-auto px-5 lg:px-8 py-7 space-y-6 anim-poster-enter">
          {step2Error && (
            <Banner
              tone="error"
              action={
                <button
                  type="button"
                  onClick={() => void loadStep2Data()}
                  className="btn-secondary !min-h-[28px] !text-xs !py-0 !px-2"
                >
                  Retry
                </button>
              }
            >
              {step2Error}
            </Banner>
          )}

          {loadingStep2 && !hasLoadedStep2 ? (
            <div className="card-paper p-8 text-center text-ink-muted">
              Loading extracted requirements and skills…
            </div>
          ) : (
            <>
              <MarketNote />

              {/* Decoded postings cards */}
              {decodedPostings.length > 0 && (
                <div className="space-y-3">
                  <h2 className="type-h3 text-ink">What your target jobs ask for</h2>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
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
                          className="card-paper p-5 space-y-3"
                        >
                          <div>
                            <h3 className="text-base font-semibold text-ink">
                              {posting.title || `Posting ${idx + 1}`}
                              {posting.company && (
                                <span className="font-normal text-ink-muted"> · {posting.company}</span>
                              )}
                            </h3>
                          </div>

                          {gateNames.length > 0 && (
                            <Banner tone="warning">
                              <span className="font-semibold">{GAP_LABEL.gate}: </span>
                              {gateNames.join(', ')}
                            </Banner>
                          )}

                          <div className="space-y-2 text-xs">
                            <p className="font-semibold text-ink-muted">Must-haves ({mustItems.length})</p>
                            <div className="flex flex-wrap gap-1.5">
                              {mustItems.map((it, itemIdx) => (
                                <span key={`${it.requirement.skill_id}-${itemIdx}`} className="bg-surface-muted text-ink border border-border rounded-[var(--radius-sm)] px-2 py-0.5">
                                  {it.requirement.name}
                                </span>
                              ))}
                            </div>
                            {niceItems.length > 0 && (
                              <>
                                <p className="font-semibold text-ink-muted pt-1">Nice-to-haves ({niceItems.length})</p>
                                <div className="flex flex-wrap gap-1.5">
                                  {niceItems.map((it, itemIdx) => (
                                    <span key={`${it.requirement.skill_id}-${itemIdx}`} className="bg-surface-muted text-ink-muted border border-border rounded-[var(--radius-sm)] px-2 py-0.5">
                                      {it.requirement.name}
                                    </span>
                                  ))}
                                </div>
                              </>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Skills Grid */}
              <div className="space-y-4">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <h2 className="type-h2 text-ink">
                    Target skills ({askedSkills.length})
                  </h2>
                  <p className="text-[13px] text-ink-muted">
                    Toggle your current level for each skill
                  </p>
                </div>

                {skills.length === 0 && !step2Error ? (
                  <p className="card-paper p-6 text-center text-ink-muted">
                    No skills extracted yet. Go back to Step 1 to add your background and postings.
                  </p>
                ) : askedSkills.length > 0 ? (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    {askedSkills.map(renderSkillCard)}
                  </div>
                ) : null}

                {otherSkills.length > 0 && (
                  <div className="space-y-3 pt-6 border-t border-border">
                    <h3 className="type-h3 text-ink-muted">
                      Also from your background ({otherSkills.length})
                    </h3>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      {otherSkills.map(renderSkillCard)}
                    </div>
                  </div>
                )}
              </div>
            </>
          )}

          </div>

          {/* Full-bleed sticky bottom action bar */}
          <div className="sticky bottom-0 z-20 bg-surface border-t border-border">
            <div className="max-w-[1080px] mx-auto px-5 lg:px-8 py-4 flex items-center justify-between">
              <button
                type="button"
                onClick={() => setStep(1)}
                className="btn-secondary"
              >
                Back to inputs
              </button>
              <button
                type="button"
                onClick={() => void handleBuildPlan()}
                disabled={buildingPlan || (loadingStep2 && !hasLoadedStep2)}
                className="btn-primary"
              >
                {buildingPlan ? 'Building...' : 'Build my learning trail'}
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
