"use client";

import React, { useState, useEffect, useRef } from "react";
import { api, QAItem, RunItem, ApiError } from "@/lib/api";

interface OnboardingProps {
  onCompleted: () => void;
}

export function Onboarding({ onCompleted }: OnboardingProps) {
  const [step, setStep] = useState<1 | 2 | 3 | "building">(1);

  // Step 1: Resume
  const [resumeText, setResumeText] = useState("");
  const [resumeFile, setResumeFile] = useState<File | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [step1Error, setStep1Error] = useState<string | null>(null);

  // Step 2: Questions
  const [questions, setQuestions] = useState<QAItem[]>([]);
  const [answers, setAnswers] = useState<Record<number, string>>({});
  const [isSavingAnswers, setIsSavingAnswers] = useState(false);
  const [step2Error, setStep2Error] = useState<string | null>(null);

  // Step 3: Goal
  const [goalText, setGoalText] = useState("");
  const [isSubmittingGoal, setIsSubmittingGoal] = useState(false);
  const [step3Error, setStep3Error] = useState<string | null>(null);

  // Building plan state (polling runs and active_task)
  const [runs, setRuns] = useState<RunItem[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // If already at "building", poll every 3s until pipeline finishes and active_task is present
  useEffect(() => {
    if (step !== "building") return;

    let cancelled = false;
    const checkState = async () => {
      try {
        const state = await api.getState();
        if (cancelled) return;
        setRuns(state.runs || []);

        // When task is created or pipeline finished and onboarded is true
        if (state.onboarded && (state.active_task || !state.pipeline?.running)) {
          onCompleted();
        }
      } catch {
        // Calmly keep polling
      }
    };

    checkState();
    const interval = setInterval(checkState, 3000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [step, onCompleted]);

  // Handle Step 1 Submit
  const handleResumeSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setStep1Error(null);

    if (!resumeFile && !resumeText.trim()) {
      setStep1Error("Please select a resume file or paste your resume text.");
      return;
    }

    setIsUploading(true);
    try {
      let res;
      if (resumeFile) {
        res = await api.uploadResumeFile(resumeFile);
      } else {
        res = await api.uploadResumeText(resumeText);
      }

      setQuestions(res.questions || []);
      const initialAnswers: Record<number, string> = {};
      (res.questions || []).forEach((q) => {
        initialAnswers[q.id] = "";
      });
      setAnswers(initialAnswers);
      setStep(2);
    } catch (err) {
      if (err instanceof ApiError) {
        setStep1Error(err.detail);
      } else {
        setStep1Error("Failed to parse resume. Please check your text or file.");
      }
    } finally {
      setIsUploading(false);
    }
  };

  // Handle Step 2 Submit
  const handleAnswersSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setStep2Error(null);
    setIsSavingAnswers(true);
    try {
      await api.submitAnswers(answers);
      setStep(3);
    } catch (err) {
      if (err instanceof ApiError) {
        setStep2Error(err.detail);
      } else {
        setStep2Error("Failed to save answers. Please try again.");
      }
    } finally {
      setIsSavingAnswers(false);
    }
  };

  // Handle Step 3 Submit
  const handleGoalSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setStep3Error(null);
    if (!goalText.trim()) {
      setStep3Error("Please describe your target role and available weekly hours.");
      return;
    }
    setIsSubmittingGoal(true);
    try {
      await api.submitGoal(goalText);
      setStep("building");
    } catch (err) {
      if (err instanceof ApiError) {
        setStep3Error(err.detail);
      } else {
        setStep3Error("Failed to submit goal. Please try again.");
      }
      setIsSubmittingGoal(false);
    }
  };

  if (step === "building") {
    return (
      <div className="tab-fade max-w-xl mx-auto py-12">
        <div className="text-center mb-8">
          <p className="font-mono text-xs uppercase tracking-wider text-ink-secondary mb-2">
            Pipeline active
          </p>
          <h2 className="font-serif text-2xl font-normal text-ink mb-3">
            Building your plan
          </h2>
          <p className="text-sm text-ink-secondary max-w-md mx-auto">
            Background agents are evaluating your depth against real job postings
            and designing your first project.
          </p>
        </div>

        <div className="border border-border-subtle rounded-lg bg-canvas-card p-4 space-y-2">
          <div className="flex items-center justify-between text-xs font-mono text-ink-secondary pb-2 border-b border-border-subtle">
            <span>Agent activity log</span>
            <span>polling 3s</span>
          </div>
          {runs.length === 0 ? (
            <p className="text-xs font-mono text-ink-secondary py-4 text-center">
              Starting agent workflow...
            </p>
          ) : (
            <div className="space-y-1.5 max-h-72 overflow-y-auto pt-1 font-mono text-xs">
              {runs.map((r, i) => (
                <div key={i} className="flex items-start gap-2 text-ink-muted">
                  <span
                    className={
                      r.status === "running"
                        ? "text-[#1F6C9F] dark:text-[#74C0FC]"
                        : r.status === "error"
                        ? "text-[#9F2F2D] dark:text-[#FFA8A8]"
                        : "text-[#346538] dark:text-[#8CE99A]"
                    }
                  >
                    [{r.status}]
                  </span>
                  <span className="font-medium text-ink">{r.stage}:</span>
                  <span className="text-ink-secondary break-all">
                    {r.detail || "in progress"}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="tab-fade max-w-xl mx-auto py-8">
      {/* Step Counter */}
      <div className="flex items-center justify-between mb-8 pb-3 border-b border-border-subtle">
        <h2 className="font-serif text-2xl font-normal text-ink">
          {step === 1 && "Share your background"}
          {step === 2 && "Depth assessment"}
          {step === 3 && "Target role & hours"}
        </h2>
        <span className="font-mono text-xs text-ink-secondary tracking-widest">
          {step} / 3
        </span>
      </div>

      {/* Step 1: Resume */}
      {step === 1 && (
        <form onSubmit={handleResumeSubmit} className="space-y-6">
          <div>
            <label
              htmlFor="resume-file-input"
              className="block text-sm font-medium text-ink mb-2"
            >
              Resume (PDF or .txt)
            </label>
            <div
              onClick={() => fileInputRef.current?.click()}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  fileInputRef.current?.click();
                }
              }}
              role="button"
              tabIndex={0}
              className="border border-dashed border-border-subtle rounded-lg p-6 text-center cursor-pointer hover:border-ink-secondary transition-colors bg-canvas-card focus:outline-none focus-visible:ring-1 focus-visible:ring-ink"
            >
              <input
                id="resume-file-input"
                ref={fileInputRef}
                type="file"
                accept=".pdf,.txt"
                className="hidden"
                aria-label="Upload resume PDF or text file"
                onChange={(e) => {
                  if (e.target.files && e.target.files[0]) {
                    setResumeFile(e.target.files[0]);
                  }
                }}
              />
              {resumeFile ? (
                <div className="space-y-1">
                  <p className="text-sm font-medium text-ink">{resumeFile.name}</p>
                  <p className="text-xs text-ink-secondary font-mono">
                    {(resumeFile.size / 1024).toFixed(1)} KB · Click to change
                  </p>
                </div>
              ) : (
                <div className="space-y-1">
                  <p className="text-sm text-ink-muted">
                    Click to browse or drop file here
                  </p>
                  <p className="text-xs text-ink-secondary">PDF or plain text</p>
                </div>
              )}
            </div>
          </div>

          <div className="relative flex items-center justify-center my-4">
            <div className="border-t border-border-subtle w-full"></div>
            <span className="bg-canvas px-3 text-xs text-ink-secondary font-mono uppercase">
              or paste it
            </span>
            <div className="border-t border-border-subtle w-full"></div>
          </div>

          <div>
            <label
              htmlFor="resume-text"
              className="block text-xs font-mono text-ink-secondary uppercase mb-2"
            >
              Resume text
            </label>
            <textarea
              id="resume-text"
              rows={8}
              value={resumeText}
              onChange={(e) => {
                setResumeText(e.target.value);
                if (resumeFile) setResumeFile(null);
              }}
              placeholder="Paste plain resume text or past work experience here..."
              className="w-full rounded-md border border-border-subtle bg-canvas-card px-3 py-2 text-sm text-ink placeholder:text-ink-secondary/50 focus:outline-none focus:border-ink transition-colors font-mono"
            />
          </div>

          {step1Error && (
            <div className="p-3 rounded-md bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
              {step1Error}
            </div>
          )}

          <div className="flex justify-end pt-2">
            <button
              type="submit"
              disabled={isUploading || (!resumeFile && !resumeText.trim())}
              className="px-5 py-2 rounded bg-ink text-canvas hover:opacity-90 disabled:opacity-40 transition-opacity text-sm font-medium cursor-pointer"
            >
              {isUploading ? "Reading resume (20-60s)..." : "Submit resume"}
            </button>
          </div>
        </form>
      )}

      {/* Step 2: Questions */}
      {step === 2 && (
        <form onSubmit={handleAnswersSubmit} className="space-y-6">
          <p className="text-sm text-ink-secondary">
            Based on your background, answer these depth questions to gauge real
            production experience. Brief, direct answers are best.
          </p>

          <div className="space-y-5">
            {questions.map((q, idx) => (
              <div
                key={q.id}
                className="p-4 rounded-lg border border-border-subtle bg-canvas-card space-y-2"
              >
                <label
                  htmlFor={`question-${q.id}`}
                  className="block text-sm font-medium text-ink"
                >
                  <span className="font-mono text-xs text-ink-secondary mr-2">
                    Q{idx + 1}.
                  </span>
                  {q.question}
                </label>
                <textarea
                  id={`question-${q.id}`}
                  rows={3}
                  value={answers[q.id] || ""}
                  onChange={(e) =>
                    setAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))
                  }
                  placeholder="What you built, trade-offs, or concrete experience..."
                  className="w-full rounded border border-border-subtle bg-canvas px-3 py-2 text-sm text-ink placeholder:text-ink-secondary/50 focus:outline-none focus:border-ink transition-colors"
                />
              </div>
            ))}
          </div>

          {step2Error && (
            <div className="p-3 rounded-md bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
              {step2Error}
            </div>
          )}

          <div className="flex justify-between items-center pt-2">
            <button
              type="button"
              onClick={() => setStep(1)}
              className="text-xs text-ink-secondary hover:text-ink transition-colors"
            >
              Back to resume
            </button>
            <button
              type="submit"
              disabled={isSavingAnswers}
              className="px-5 py-2 rounded bg-ink text-canvas hover:opacity-90 disabled:opacity-40 transition-opacity text-sm font-medium cursor-pointer"
            >
              {isSavingAnswers ? "Saving..." : "Continue"}
            </button>
          </div>
        </form>
      )}

      {/* Step 3: Goal */}
      {step === 3 && (
        <form onSubmit={handleGoalSubmit} className="space-y-6">
          <div>
            <label
              htmlFor="goal-text"
              className="block text-sm font-medium text-ink mb-2"
            >
              Target role, free hours, and timeframe
            </label>
            <textarea
              id="goal-text"
              rows={4}
              value={goalText}
              onChange={(e) => setGoalText(e.target.value)}
              placeholder="e.g. Forward Deployed Engineer at an AI company, 8 hours a week, by June 2027"
              className="w-full rounded border border-border-subtle bg-canvas-card px-3 py-2.5 text-sm text-ink placeholder:text-ink-secondary/50 focus:outline-none focus:border-ink transition-colors"
            />
            <p className="text-xs text-ink-secondary mt-2">
              Sidequest will tailor every assignment so you can complete it within
              your weekly availability.
            </p>
          </div>

          {step3Error && (
            <div className="p-3 rounded-md bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
              {step3Error}
            </div>
          )}

          <div className="flex justify-between items-center pt-2">
            <button
              type="button"
              onClick={() => setStep(2)}
              className="text-xs text-ink-secondary hover:text-ink transition-colors"
            >
              Back to questions
            </button>
            <button
              type="submit"
              disabled={isSubmittingGoal || !goalText.trim()}
              className="px-5 py-2 rounded bg-ink text-canvas hover:opacity-90 disabled:opacity-40 transition-opacity text-sm font-medium cursor-pointer"
            >
              {isSubmittingGoal ? "Setting goal..." : "Build learning plan"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
