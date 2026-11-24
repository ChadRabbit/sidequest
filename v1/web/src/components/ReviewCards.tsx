"use client";

import React, { useState, useEffect, useCallback } from "react";
import {
  api,
  ReviewCard,
  ReviewCardAnswerResult,
  ApiError,
} from "@/lib/api";
import { Tag } from "./Tag";

interface ReviewCardsProps {
  initialCards?: ReviewCard[] | null;
  onCardAnswered?: (result: ReviewCardAnswerResult) => void;
}

const GRADE_BUTTONS: Array<{
  label: string;
  rating: string;
  quality: number;
}> = [
  { label: "Again", rating: "again", quality: 1 },
  { label: "Hard", rating: "hard", quality: 2 },
  { label: "Good", rating: "good", quality: 4 },
  { label: "Easy", rating: "easy", quality: 5 },
];

export function ReviewCards({
  initialCards,
  onCardAnswered,
}: ReviewCardsProps) {
  const [cards, setCards] = useState<ReviewCard[]>(initialCards ?? []);
  const [totalDue, setTotalDue] = useState<number>(initialCards?.length ?? 0);
  const [reviewedCount, setReviewedCount] = useState<number>(0);
  const [loading, setLoading] = useState(initialCards === undefined);
  const [hidden, setHidden] = useState(false);

  const [revealed, setRevealed] = useState(false);
  const [userAnswer, setUserAnswer] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [lastFeedback, setLastFeedback] = useState<{
    question: string;
    passed: boolean;
    score: number;
    feedback: string;
  } | null>(null);

  const loadDueCards = useCallback(async () => {
    try {
      setLoading(true);
      const data = await api.getDueCards();
      if (data === null) {
        setHidden(true);
        setCards([]);
        setTotalDue(0);
      } else {
        setCards(data);
        setTotalDue(data.length);
        setReviewedCount(0);
        setHidden(false);
      }
    } catch {
      setHidden(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (initialCards !== undefined) {
      if (initialCards === null) {
        setHidden(true);
        setCards([]);
      } else {
        setCards(initialCards);
        setTotalDue(initialCards.length);
        setHidden(false);
      }
      setLoading(false);
      return;
    }
    loadDueCards();
  }, [initialCards, loadDueCards]);

  if (hidden || loading) {
    return null;
  }

  // Hide when 0 cards were due initially
  if (cards.length === 0 && reviewedCount === 0) {
    return null;
  }

  const activeCard = cards[0] ?? null;

  const submitAnswer = async (opts: {
    answerText: string;
    rating?: string;
    quality?: number;
  }) => {
    if (!activeCard) return;

    setActionError(null);
    setSubmitting(true);
    try {
      const res = await api.answerCard(activeCard.id, {
        answer: opts.answerText,
        rating: opts.rating,
        quality: opts.quality,
      });

      if (res && typeof res.feedback === "string") {
        setLastFeedback({
          question: activeCard.question,
          passed: Boolean(res.passed),
          score: typeof res.score === "number" ? res.score : opts.quality && opts.quality >= 4 ? 1 : 0,
          feedback: res.feedback,
        });
      }

      // Advance to the next due card immediately and update remaining count
      setCards((prev) => prev.slice(1));
      setReviewedCount((prev) => prev + 1);
      setRevealed(false);
      setUserAnswer("");
      onCardAnswered?.(res);
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to grade review card.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handleQuickGrade = (btn: {
    label: string;
    rating: string;
    quality: number;
  }) => {
    if (!activeCard) return;
    let synthesizedAnswer = userAnswer.trim();
    if (!synthesizedAnswer) {
      if (btn.quality >= 4) {
        synthesizedAnswer =
          activeCard.answer_key || `${btn.label}: recalled core concept`;
      } else if (btn.quality === 2) {
        synthesizedAnswer = activeCard.answer_key
          ? `Partial recall: ${activeCard.answer_key.slice(0, 80)}`
          : "Hard: partial recall";
      } else {
        synthesizedAnswer = "Did not recall answer.";
      }
    }
    submitAnswer({
      answerText: synthesizedAnswer,
      rating: btn.rating,
      quality: btn.quality,
    });
  };

  const handleFormSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!userAnswer.trim()) return;
    submitAnswer({ answerText: userAnswer.trim() });
  };

  const currentNumber = Math.min(reviewedCount + 1, Math.max(totalDue, cards.length));

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-border-subtle pb-2">
        <h2 className="font-serif text-xl font-normal text-ink">
          Review Cards
        </h2>
        <span className="font-mono text-xs text-ink-secondary">
          {activeCard
            ? `${currentNumber} of ${Math.max(totalDue, cards.length)} due (${cards.length} left)`
            : `0 due · ${reviewedCount} reviewed`}
        </span>
      </div>

      {actionError && (
        <div className="p-3 rounded bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
          {actionError}
        </div>
      )}

      {lastFeedback && (
        <div className="p-3 rounded border border-border-subtle bg-canvas-card flex items-start justify-between gap-3 text-xs">
          <div className="space-y-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <Tag
                label={lastFeedback.passed ? "passed" : "review again"}
                variant={lastFeedback.passed ? "verified" : "failed"}
                className="text-[10px]"
              />
              <span className="font-mono text-[11px] text-ink-secondary">
                Score: {Math.round(lastFeedback.score * 100)}%
              </span>
            </div>
            {lastFeedback.feedback && (
              <p className="text-ink-muted leading-relaxed">
                {lastFeedback.feedback}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={() => setLastFeedback(null)}
            className="font-mono text-[11px] text-ink-secondary hover:text-ink shrink-0 cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {activeCard ? (
        <div className="border border-border-subtle rounded-lg p-5 bg-canvas-card space-y-4">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <div className="flex items-center gap-2 flex-wrap">
              <Tag
                label={activeCard.skill || "General"}
                variant="neutral"
                className="text-[10px]"
              />
              <span className="font-mono text-[11px] text-ink-secondary">
                {activeCard.interval_days}d interval · {activeCard.reps} reps
              </span>
            </div>
            <span className="font-mono text-[11px] text-ink-secondary">
              1 of {cards.length} due
            </span>
          </div>

          <p className="font-serif text-lg text-ink leading-snug break-words">
            {activeCard.question}
          </p>

          {/* Short-answer response form for LLM rubric grading */}
          <form onSubmit={handleFormSubmit} className="space-y-2.5">
            <textarea
              rows={2}
              value={userAnswer}
              onChange={(e) => setUserAnswer(e.target.value)}
              placeholder="Write your short answer, or reveal key below to self-grade..."
              disabled={submitting}
              className="w-full px-3 py-2 rounded border border-border-subtle bg-canvas text-ink text-xs leading-relaxed focus:outline-none focus-visible:ring-1 focus-visible:ring-ink resize-y"
            />

            <div className="flex flex-wrap items-center justify-between gap-2">
              <button
                type="button"
                onClick={() => setRevealed((r) => !r)}
                className="text-xs font-mono text-ink-secondary hover:text-ink underline underline-offset-4 cursor-pointer"
              >
                {revealed ? "Hide answer" : "Reveal answer"}
              </button>

              {userAnswer.trim().length > 0 && (
                <button
                  type="submit"
                  disabled={submitting}
                  className="px-3.5 py-1.5 rounded bg-ink text-canvas hover:opacity-90 text-xs font-medium transition-opacity cursor-pointer disabled:opacity-40"
                >
                  {submitting ? "Grading..." : "Submit answer"}
                </button>
              )}
            </div>
          </form>

          {revealed && (
            <div className="p-3 rounded border border-border-subtle bg-canvas space-y-1">
              <span className="block font-mono text-[10px] uppercase tracking-wider text-ink-secondary">
                Answer Key
              </span>
              <p className="text-xs text-ink-muted leading-relaxed break-words">
                {activeCard.answer_key ||
                  "Submit your short explanation above or select a recall rating below."}
              </p>
            </div>
          )}

          {/* Inline grading buttons */}
          <div className="pt-2 border-t border-border-subtle flex flex-wrap items-center justify-between gap-2">
            <span className="font-mono text-[11px] text-ink-secondary">
              Rate recall:
            </span>
            <div className="flex flex-wrap items-center gap-1.5">
              {GRADE_BUTTONS.map((btn) => (
                <button
                  key={btn.rating}
                  type="button"
                  disabled={submitting}
                  onClick={() => handleQuickGrade(btn)}
                  className="px-3 py-1 rounded border border-border-subtle bg-canvas hover:bg-ink hover:text-canvas text-ink font-mono text-xs transition-colors cursor-pointer disabled:opacity-40"
                >
                  {btn.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      ) : (
        <div className="border border-border-subtle rounded-lg p-4 bg-canvas-card text-center">
          <p className="font-mono text-xs text-ink-secondary">
            All due cards reviewed for today.
          </p>
        </div>
      )}
    </section>
  );
}
