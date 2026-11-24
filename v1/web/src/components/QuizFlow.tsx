"use client";

import React, { useState } from "react";
import { api, Quiz, QuizAttemptResult, ApiError } from "@/lib/api";
import { Tag } from "./Tag";

interface QuizFlowProps {
  skills?: string[];
  onQuizCompleted?: (result: QuizAttemptResult) => void;
}

type FlowStage = "setup" | "active" | "results";

export function QuizFlow({ skills = [], onQuizCompleted }: QuizFlowProps) {
  const [stage, setStage] = useState<FlowStage>("setup");
  const [selectedSkill, setSelectedSkill] = useState<string>("all");
  const [customSkill, setCustomSkill] = useState<string>("");
  const [quiz, setQuiz] = useState<Quiz | null>(null);
  const [answers, setAnswers] = useState<string[]>([]);
  const [result, setResult] = useState<QuizAttemptResult | null>(null);

  const [isLoading, setIsLoading] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const uniqueSkills = Array.from(
    new Set(skills.map((s) => s.trim()).filter(Boolean))
  );

  const handleStartQuiz = async (e: React.FormEvent) => {
    e.preventDefault();
    setActionError(null);
    setIsLoading(true);

    const effectiveSkill =
      customSkill.trim() ||
      (selectedSkill !== "all"
        ? selectedSkill
        : uniqueSkills[0] || "Software Engineering");

    try {
      let created = await api.makeQuiz({
        source: `skill:${effectiveSkill}`,
        skill: effectiveSkill,
      });

      if (
        created &&
        (!Array.isArray(created.questions) || created.questions.length === 0) &&
        created.id
      ) {
        created = await api.getQuiz(created.id);
      }

      if (!created || !Array.isArray(created.questions) || created.questions.length === 0) {
        setActionError("Quiz was generated with no questions. Try another skill.");
        return;
      }

      setQuiz(created);
      setAnswers(new Array(created.questions.length).fill(""));
      setResult(null);
      setStage("active");
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setUnavailable(true);
      } else if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to generate quiz.");
      }
    } finally {
      setIsLoading(false);
    }
  };

  const handleAnswerChange = (index: number, value: string) => {
    setAnswers((prev) => {
      const next = [...prev];
      next[index] = value;
      return next;
    });
  };

  const handleSubmitAttempt = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!quiz) return;

    setActionError(null);
    setIsLoading(true);
    try {
      const attemptResult = await api.submitQuizAttempt(quiz.id, {
        answers,
      });
      setResult(attemptResult);
      setStage("results");
      onQuizCompleted?.(attemptResult);
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to grade quiz attempt.");
      }
    } finally {
      setIsLoading(false);
    }
  };

  const handleReset = () => {
    setQuiz(null);
    setAnswers([]);
    setResult(null);
    setActionError(null);
    setStage("setup");
  };

  if (unavailable) {
    return null;
  }

  const answeredCount = answers.filter((a) => a.trim().length > 0).length;

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-border-subtle pb-2">
        <h2 className="font-serif text-xl font-normal text-ink">
          Skill Quiz
        </h2>
        <span className="font-mono text-xs text-ink-secondary">
          {stage === "active" && quiz
            ? `${answeredCount} of ${quiz.questions.length} answered`
            : stage === "results" && result
            ? `Score: ${Math.round((result.total || 0) * 100)}%`
            : "5 short-answer questions"}
        </span>
      </div>

      {actionError && (
        <div className="p-3 rounded bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
          {actionError}
        </div>
      )}

      {/* 1. Setup State */}
      {stage === "setup" && (
        <form
          onSubmit={handleStartQuiz}
          className="border border-border-subtle rounded-lg p-5 bg-canvas-card space-y-4"
        >
          <p className="text-xs text-ink-secondary leading-relaxed">
            Test practical understanding and trade-offs. Passing (&ge;70%) raises
            unverified skills to exposure and schedules spaced-repetition review
            cards.
          </p>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label
                htmlFor="quiz-skill-select"
                className="block font-mono text-[10px] uppercase tracking-wider text-ink-secondary mb-1"
              >
                Skill
              </label>
              <select
                id="quiz-skill-select"
                value={selectedSkill}
                onChange={(e) => setSelectedSkill(e.target.value)}
                disabled={isLoading}
                className="w-full px-3 py-1.5 rounded border border-border-subtle bg-canvas text-ink text-xs font-mono focus:outline-none focus-visible:ring-1 focus-visible:ring-ink"
              >
                <option value="all">
                  {uniqueSkills.length > 0
                    ? `All / Top Gap (${uniqueSkills[0]})`
                    : "All Skills"}
                </option>
                {uniqueSkills.map((sk) => (
                  <option key={sk} value={sk}>
                    {sk}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label
                htmlFor="quiz-custom-skill"
                className="block font-mono text-[10px] uppercase tracking-wider text-ink-secondary mb-1"
              >
                Or custom topic (optional)
              </label>
              <input
                id="quiz-custom-skill"
                type="text"
                value={customSkill}
                onChange={(e) => setCustomSkill(e.target.value)}
                placeholder="e.g. Kubernetes, LLM Evals, RAG..."
                disabled={isLoading}
                className="w-full px-3 py-1.5 rounded border border-border-subtle bg-canvas text-ink text-xs focus:outline-none focus-visible:ring-1 focus-visible:ring-ink"
              />
            </div>
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={isLoading}
              className="px-4 py-2 rounded bg-ink text-canvas hover:opacity-90 text-xs font-medium transition-opacity cursor-pointer disabled:opacity-40"
            >
              {isLoading ? "Generating quiz..." : "Take quiz"}
            </button>
          </div>
        </form>
      )}

      {/* 2. Active Quiz State */}
      {stage === "active" && quiz && (
        <form
          onSubmit={handleSubmitAttempt}
          className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden"
        >
          <div className="p-4 bg-canvas/40 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 flex-wrap">
              <Tag
                label={quiz.skill || quiz.subject || "Quiz"}
                variant="neutral"
                className="text-[10px]"
              />
              <span className="font-serif text-base text-ink">
                {quiz.subject}
              </span>
            </div>
            <span className="font-mono text-xs text-ink-secondary">
              {answeredCount}/{quiz.questions.length}
            </span>
          </div>

          {quiz.questions.map((q, idx) => (
            <div key={idx} className="p-4 space-y-2.5">
              <div className="flex items-baseline justify-between gap-2">
                <span className="font-mono text-[11px] uppercase tracking-wider text-ink-secondary">
                  Question {idx + 1} of {quiz.questions.length}
                </span>
              </div>

              <p className="text-sm font-medium text-ink leading-snug break-words">
                {q.question}
              </p>

              {Array.isArray(q.options) && q.options.length > 0 ? (
                <div className="space-y-1.5 pt-1">
                  {q.options.map((opt, optIdx) => (
                    <label
                      key={optIdx}
                      className="flex items-start gap-2.5 p-2 rounded border border-border-subtle bg-canvas hover:bg-canvas-card text-xs text-ink cursor-pointer"
                    >
                      <input
                        type="radio"
                        name={`quiz-q-${idx}`}
                        value={opt}
                        checked={answers[idx] === opt}
                        onChange={() => handleAnswerChange(idx, opt)}
                        disabled={isLoading}
                        className="mt-0.5"
                      />
                      <span className="break-words">{opt}</span>
                    </label>
                  ))}
                </div>
              ) : (
                <textarea
                  rows={3}
                  value={answers[idx] || ""}
                  onChange={(e) => handleAnswerChange(idx, e.target.value)}
                  placeholder="Write a concise technical answer covering key trade-offs and failure modes..."
                  disabled={isLoading}
                  className="w-full px-3 py-2 rounded border border-border-subtle bg-canvas text-ink text-xs leading-relaxed focus:outline-none focus-visible:ring-1 focus-visible:ring-ink resize-y"
                />
              )}
            </div>
          ))}

          <div className="p-4 flex flex-wrap items-center justify-between gap-3 bg-canvas/30">
            <button
              type="button"
              onClick={handleReset}
              disabled={isLoading}
              className="text-xs font-mono text-ink-secondary hover:text-ink cursor-pointer disabled:opacity-40"
            >
              Cancel
            </button>

            <button
              type="submit"
              disabled={isLoading}
              className="px-4 py-2 rounded bg-ink text-canvas hover:opacity-90 text-xs font-medium transition-opacity cursor-pointer disabled:opacity-40"
            >
              {isLoading ? "Grading attempt..." : "Submit attempt"}
            </button>
          </div>
        </form>
      )}

      {/* 3. Results State */}
      {stage === "results" && result && quiz && (
        <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden">
          <div className="p-5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="space-y-1">
                <span className="block font-mono text-[11px] uppercase tracking-wider text-ink-secondary">
                  {quiz.subject || quiz.skill} Result
                </span>
                <div className="flex items-baseline gap-3">
                  <span className="font-serif text-3xl text-ink">
                    {Math.round((result.total || 0) * 100)}%
                  </span>
                  <Tag
                    label={result.passed ? "passed" : "below 70% threshold"}
                    variant={result.passed ? "verified" : "failed"}
                    className="text-[10px]"
                  />
                </div>
              </div>

              {result.cards_created > 0 && (
                <span className="font-mono text-xs text-ink-secondary">
                  +{result.cards_created} review card
                  {result.cards_created === 1 ? "" : "s"} added
                </span>
              )}
            </div>
          </div>

          {/* Per-question feedback */}
          <div className="divide-y divide-border-subtle">
            {quiz.questions.map((q, idx) => {
              const qScore =
                result.grades?.[idx]?.score ?? result.scores?.[idx] ?? 0;
              const qFeedback = result.grades?.[idx]?.feedback ?? "";
              const qPassed = qScore >= 0.7;

              return (
                <div key={idx} className="p-4 space-y-2 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-[11px] uppercase tracking-wider text-ink-secondary">
                      Question {idx + 1}
                    </span>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[11px] text-ink-secondary">
                        {Math.round(qScore * 100)}%
                      </span>
                      <Tag
                        label={qPassed ? "pass" : "miss"}
                        variant={qPassed ? "verified" : "failed"}
                        className="text-[10px]"
                      />
                    </div>
                  </div>

                  <p className="font-medium text-ink break-words">
                    {q.question}
                  </p>

                  {answers[idx] && (
                    <p className="text-ink-secondary font-mono text-[11px] bg-canvas p-2 rounded border border-border-subtle break-words">
                      Your answer: {answers[idx]}
                    </p>
                  )}

                  {qFeedback && (
                    <p className="text-ink-muted leading-relaxed">
                      {qFeedback}
                    </p>
                  )}
                </div>
              );
            })}
          </div>

          <div className="p-4 flex justify-end bg-canvas/30">
            <button
              type="button"
              onClick={handleReset}
              className="px-4 py-1.5 rounded bg-ink text-canvas hover:opacity-90 text-xs font-medium transition-opacity cursor-pointer"
            >
              New quiz
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
