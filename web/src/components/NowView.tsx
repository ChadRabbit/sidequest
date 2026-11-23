"use client";

import React, { useState } from "react";
import ReactMarkdown from "react-markdown";
import { Task, DailyNote, PipelineState, api, ApiError } from "@/lib/api";
import { TaskCard } from "./TaskCard";
import { ArticleCard } from "./ArticleCard";
import { NewsList } from "./NewsList";
import { PrepWeek } from "./PrepWeek";
import { ReviewCards } from "./ReviewCards";

interface NowViewProps {
  dailyNote: DailyNote | null;
  activeTask: Task | null;
  pipeline: PipelineState;
  onRefresh: () => void;
}

export function NowView({
  dailyNote,
  activeTask,
  pipeline,
  onRefresh,
}: NowViewProps) {
  const [isActionLoading, setIsActionLoading] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  // Run pipeline for next task
  const handlePlanNext = async () => {
    setActionError(null);
    setIsActionLoading(true);
    try {
      await api.runDaily();
      onRefresh();
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to start agent planner.");
      }
    } finally {
      setIsActionLoading(false);
    }
  };

  return (
    <div className="tab-fade space-y-12">
      {/* 1. Daily Note */}
      {dailyNote ? (
        <section className="space-y-3">
          <div className="flex items-baseline justify-between">
            <span className="font-mono text-xs uppercase tracking-wider text-ink-secondary">
              Today&apos;s Focus
            </span>
            {dailyNote.at && (
              <span className="font-mono text-xs text-ink-secondary">
                {dailyNote.at.slice(0, 10)}
              </span>
            )}
          </div>
          <h2 className="font-serif text-2xl font-normal text-ink tracking-tight leading-snug">
            {dailyNote.headline}
          </h2>
          <div className="prose-minimal text-ink-muted">
            <ReactMarkdown>{dailyNote.body_md}</ReactMarkdown>
          </div>
        </section>
      ) : null}

      {/* 2. Read first (ArticleCard) shown above task card when there is an active task */}
      {activeTask && (
        <ArticleCard taskId={activeTask.id} />
      )}

      {/* 3. Current Assignment */}
      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <span className="font-mono text-xs uppercase tracking-wider text-ink-secondary">
            Current Assignment
          </span>
        </div>

        {actionError && (
          <div className="p-3 rounded bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
            {actionError}
          </div>
        )}

        {activeTask ? (
          <TaskCard
            task={activeTask}
            onRefresh={onRefresh}
            pipelineRunning={pipeline.running}
          />
        ) : (
          <div className="border border-border-subtle rounded-lg p-6 sm:p-8 bg-canvas-card text-center space-y-4">
            {pipeline.running ? (
              <div className="space-y-2">
                <p className="font-serif text-xl font-normal text-ink">
                  Planning your next task
                </p>
                <p className="text-xs text-ink-secondary font-mono">
                  Agents are analyzing market demand and finding your highest-leverage gap.
                </p>
              </div>
            ) : (
              <div className="space-y-3">
                <p className="font-serif text-xl font-normal text-ink">
                  No active project right now
                </p>
                <p className="text-sm text-ink-secondary max-w-sm mx-auto">
                  Run the agent planner to assess new job postings and generate your next assignment.
                </p>
                <button
                  type="button"
                  onClick={handlePlanNext}
                  disabled={isActionLoading}
                  className="px-5 py-2.5 rounded bg-ink text-canvas hover:opacity-90 disabled:opacity-40 transition-opacity text-sm font-medium cursor-pointer"
                >
                  {isActionLoading ? "Starting agents..." : "Plan my next task"}
                </button>
              </div>
            )}
          </div>
        )}
      </section>

      {/* 4. This week's prep sprint */}
      <PrepWeek onProgressLogged={onRefresh} />

      {/* 5. Spaced-repetition due review cards */}
      <ReviewCards />

      {/* 6. For you today (NewsList) */}
      <NewsList />
    </div>
  );
}
