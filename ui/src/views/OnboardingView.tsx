import { useCallback, useEffect, useState } from 'react';
import {
  buildPlan,
  getErrorMessage,
  getSkills,
  submitOnboarding,
  updateSkillLevel,
  uploadResume,
} from '../api/client';
import {
  LEVEL_LABELS,
  type Job,
  type Level,
  type OnboardingPostingInput,
  type Seniority,
  type SkillState,
} from '../api/types';
import { JobProgress } from '../components/JobProgress';
import { Tag } from '../components/Tag';
import { levelTone } from '../components/tagTones';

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

const MAX_POSTINGS = 5;

function nextLevel(current: Level): Level {
  return ((current + 1) % 3) as Level;
}

export function OnboardingView({
  initialStep = 1,
  onComplete,
  onSwitchProvider,
}: OnboardingViewProps) {
  const [step, setStep] = useState<1 | 2>(initialStep);

  // Step 1 form state
  const [backgroundText, setBackgroundText] = useState('');
  const [pdfNotice, setPdfNotice] = useState<string | null>(null);
  const [uploadingPdf, setUploadingPdf] = useState(false);

  const [role, setRole] = useState('');
  const [seniority, setSeniority] = useState<Seniority>('mid');
  const [region, setRegion] = useState('');
  const [hoursPerWeek, setHoursPerWeek] = useState('6');
  const [deadline, setDeadline] = useState('');

  const [postings, setPostings] = useState<PostingDraft[]>([{ id: 1, url: '', text: '' }]);
  const [nextPostingId, setNextPostingId] = useState(2);

  const [step1Error, setStep1Error] = useState<string | null>(null);
  const [submittingStep1, setSubmittingStep1] = useState(false);
  const [onboardJobId, setOnboardJobId] = useState<string | null>(null);

  // Step 2 skills state
  const [skills, setSkills] = useState<SkillState[]>([]);
  const [loadingSkills, setLoadingSkills] = useState(false);
  const [skillsError, setSkillsError] = useState<string | null>(null);
  const [savingSkillId, setSavingSkillId] = useState<string | null>(null);
  const [buildingPlan, setBuildingPlan] = useState(false);
  const [planJobId, setPlanJobId] = useState<string | null>(null);

  const loadSkills = useCallback(async () => {
    setLoadingSkills(true);
    setSkillsError(null);
    try {
      const list = await getSkills();
      setSkills(list);
    } catch (err) {
      setSkillsError(getErrorMessage(err));
    } finally {
      setLoadingSkills(false);
    }
  }, []);

  useEffect(() => {
    if (step === 2) {
      void loadSkills();
    }
  }, [step, loadSkills]);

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
      setStep1Error('Add at least 1 job posting (paste the text or enter its URL).');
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

  const handleCycleSkill = async (skill: SkillState) => {
    const previous = skill.level;
    const updated = nextLevel(previous);
    setSkillsError(null);
    setSavingSkillId(skill.skill_id);
    setSkills((prev) =>
      prev.map((s) => (s.skill_id === skill.skill_id ? { ...s, level: updated } : s)),
    );

    try {
      const saved = await updateSkillLevel(skill.skill_id, updated);
      setSkills((prev) => prev.map((s) => (s.skill_id === skill.skill_id ? saved : s)));
    } catch (err) {
      setSkills((prev) =>
        prev.map((s) => (s.skill_id === skill.skill_id ? { ...s, level: previous } : s)),
      );
      setSkillsError(getErrorMessage(err));
    } finally {
      setSavingSkillId(null);
    }
  };

  const handleBuildPlan = async () => {
    setSkillsError(null);
    setBuildingPlan(true);
    try {
      const job = await buildPlan();
      setPlanJobId(job.id);
    } catch (err) {
      setSkillsError(getErrorMessage(err));
    } finally {
      setBuildingPlan(false);
    }
  };

  const handlePlanDone = useCallback(() => {
    setPlanJobId(null);
    onComplete();
  }, [onComplete]);

  return (
    <section aria-labelledby="onboarding-heading" className="space-y-6">
      <header className="space-y-2">
        <div className="flex items-center gap-2 text-xs font-medium text-ink-faint">
          <Tag tone={step === 1 ? 'sky' : 'sage'}>Step 1 of 2 · Profile</Tag>
          <span aria-hidden="true">/</span>
          <Tag tone={step === 2 ? 'sky' : 'stone'}>Step 2 of 2 · Skills</Tag>
        </div>
        <h1 id="onboarding-heading" className="text-2xl font-medium text-ink">
          {step === 1 ? 'Tell Sidequest where you are and where you want to go' : 'Confirm your current skills'}
        </h1>
        <p className="text-sm leading-relaxed text-ink-muted">
          {step === 1
            ? 'Paste your background and 1 to 5 real postings you want. Sidequest extracts what those postings ask for and builds a plan that fits your hours.'
            : 'Click any chip to cycle between New, Familiar, and Confident. Everything starts as Self-assessed until you defend blocks in your plan.'}
        </p>
      </header>

      {step === 1 && (
        <>
          {onboardJobId && (
            <JobProgress
              jobId={onboardJobId}
              title="Extracting requirements and matching your skills"
              onDone={handleOnboardDone}
              onSwitchProvider={onSwitchProvider}
            />
          )}

          <form onSubmit={(e) => void handleStep1Submit(e)} className="space-y-5">
            <div className="space-y-3 rounded-lg border border-line bg-surface p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label htmlFor="background-text" className="text-sm font-medium text-ink">
                  Your background
                </label>
                <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-line-strong bg-canvas px-3 py-1.5 text-xs font-medium text-ink hover:bg-subtle">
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

              {pdfNotice && (
                <div className="rounded-md border border-[#cce4d6] bg-[#e7f3ec] p-2.5 text-xs text-[#1f5e3b]">
                  {pdfNotice}
                </div>
              )}

              <textarea
                id="background-text"
                rows={6}
                required
                value={backgroundText}
                onChange={(e) => setBackgroundText(e.target.value)}
                placeholder="Paste your resume or a short summary of your experience, projects, degrees, and tools you already use."
                className="w-full rounded-md border border-line-strong bg-canvas px-3 py-2 text-sm leading-relaxed text-ink placeholder:text-ink-faint"
              />
            </div>

            <div className="grid grid-cols-1 gap-4 rounded-lg border border-line bg-surface p-4 sm:grid-cols-2">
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
                  className="mt-1.5 w-full rounded-md border border-line-strong bg-canvas px-3 py-2 text-sm text-ink placeholder:text-ink-faint"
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
                  className="mt-1.5 w-full rounded-md border border-line-strong bg-canvas px-3 py-2 text-sm text-ink"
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
                  className="mt-1.5 w-full rounded-md border border-line-strong bg-canvas px-3 py-2 text-sm text-ink placeholder:text-ink-faint"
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
                  className="mt-1.5 w-full rounded-md border border-line-strong bg-canvas px-3 py-2 text-sm text-ink"
                />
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
                  className="mt-1.5 w-full rounded-md border border-line-strong bg-canvas px-3 py-2 text-sm text-ink"
                />
                <p className="mt-1 text-xs text-ink-faint">Defaults to 12 weeks if left blank.</p>
              </div>
            </div>

            <div className="space-y-4 rounded-lg border border-line bg-surface p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-medium text-ink">Job postings (1–5)</h2>
                  <p className="text-xs text-ink-muted">
                    Paste the job text directly (most reliable) or enter a public posting URL.
                  </p>
                </div>
                {postings.length < MAX_POSTINGS && (
                  <button
                    type="button"
                    onClick={addPosting}
                    className="rounded-md border border-line-strong bg-canvas px-3 py-1.5 text-xs font-medium text-ink hover:bg-subtle"
                  >
                    + Add posting
                  </button>
                )}
              </div>

              <div className="space-y-4">
                {postings.map((posting, index) => (
                  <div
                    key={posting.id}
                    className="space-y-2.5 rounded-md border border-line bg-canvas/60 p-3"
                  >
                    <div className="flex items-center justify-between">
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

                    <div>
                      <label
                        htmlFor={`posting-url-${posting.id}`}
                        className="block text-xs text-ink-muted"
                      >
                        Posting URL (optional)
                      </label>
                      <input
                        id={`posting-url-${posting.id}`}
                        type="url"
                        value={posting.url}
                        onChange={(e) => updatePosting(posting.id, 'url', e.target.value)}
                        placeholder="https://company.com/careers/role"
                        className="mt-1 w-full rounded-md border border-line-strong bg-surface px-2.5 py-1.5 text-sm text-ink placeholder:text-ink-faint"
                      />
                    </div>

                    <div>
                      <label
                        htmlFor={`posting-text-${posting.id}`}
                        className="block text-xs text-ink-muted"
                      >
                        Posting text
                      </label>
                      <textarea
                        id={`posting-text-${posting.id}`}
                        rows={4}
                        value={posting.text}
                        onChange={(e) => updatePosting(posting.id, 'text', e.target.value)}
                        placeholder="Paste the job description, requirements, and any named certifications or licenses."
                        className="mt-1 w-full rounded-md border border-line-strong bg-surface px-2.5 py-2 text-sm leading-relaxed text-ink placeholder:text-ink-faint"
                      />
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {step1Error && (
              <div
                role="alert"
                className="rounded-lg border border-[#f2ccc9] bg-[#fbeae9] p-3.5 text-sm text-[#991b1b]"
              >
                {step1Error}
              </div>
            )}

            <div className="flex items-center justify-end">
              <button
                type="submit"
                disabled={submittingStep1 || Boolean(onboardJobId)}
                className="rounded-md border border-ink bg-ink px-4 py-2 text-sm font-medium text-canvas hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
              >
                {submittingStep1 ? 'Starting...' : 'Analyze background and postings'}
              </button>
            </div>
          </form>
        </>
      )}

      {step === 2 && (
        <div className="space-y-5">
          {planJobId && (
            <JobProgress
              jobId={planJobId}
              title="Building your plan"
              onDone={handlePlanDone}
              onSwitchProvider={onSwitchProvider}
            />
          )}

          {skillsError && (
            <div
              role="alert"
              className="rounded-lg border border-[#f2ccc9] bg-[#fbeae9] p-3.5 text-sm text-[#991b1b]"
            >
              {skillsError}
            </div>
          )}

          <div className="rounded-lg border border-line bg-surface p-4">
            <div className="flex flex-wrap items-center justify-between gap-2 pb-3">
              <h2 className="text-base font-medium text-ink">
                Your skills ({skills.length})
              </h2>
              <span className="text-xs text-ink-faint">Click a chip to cycle its level</span>
            </div>

            {loadingSkills ? (
              <p className="py-4 text-sm text-ink-muted">Loading extracted skills...</p>
            ) : skills.length === 0 ? (
              <p className="py-4 text-sm text-ink-muted">
                No skills extracted yet. Go back to Step 1 to add your background and postings.
              </p>
            ) : (
              <div className="flex flex-wrap gap-2" role="list" aria-label="Extracted skills">
                {skills.map((skill) => (
                  <button
                    key={skill.skill_id}
                    type="button"
                    role="listitem"
                    disabled={savingSkillId === skill.skill_id}
                    onClick={() => void handleCycleSkill(skill)}
                    aria-label={`${skill.name}: ${LEVEL_LABELS[skill.level]}. Click to cycle level.`}
                    title={skill.evidence.length > 0 ? skill.evidence.join(' · ') : undefined}
                    className="inline-flex items-center gap-2 rounded-full border border-line-strong bg-canvas px-3 py-1.5 text-left text-sm text-ink transition-colors hover:border-ink hover:bg-subtle disabled:opacity-60"
                  >
                    <span className="font-medium">{skill.name}</span>
                    <Tag tone={levelTone(skill.level)}>{LEVEL_LABELS[skill.level]}</Tag>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <button
              type="button"
              onClick={() => setStep(1)}
              disabled={Boolean(planJobId)}
              className="rounded-md border border-line-strong bg-surface px-3.5 py-2 text-sm font-medium text-ink hover:bg-subtle disabled:opacity-45"
            >
              Back to Step 1
            </button>
            <button
              type="button"
              onClick={() => void handleBuildPlan()}
              disabled={buildingPlan || Boolean(planJobId) || loadingSkills}
              className="rounded-md border border-ink bg-ink px-4 py-2 text-sm font-medium text-canvas hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-45"
            >
              {buildingPlan ? 'Starting...' : 'Build my plan'}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
