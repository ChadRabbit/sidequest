"use client";

import React, { useState, useEffect } from "react";
import ReactMarkdown from "react-markdown";
import { Task, DoneCheck, api, ApiError } from "@/lib/api";
import { Tag } from "./Tag";

interface TaskCardProps {
  task: Task;
  onRefresh: () => void;
  pipelineRunning?: boolean;
}

export function TaskCard({ task, onRefresh, pipelineRunning }: TaskCardProps) {
  const [repoPath, setRepoPath] = useState(
    task.repo_path || task.repo_name || ""
  );
  const [deployedUrl, setDeployedUrl] = useState(task.url || "");
  const [isActionLoading, setIsActionLoading] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [verifyResults, setVerifyResults] = useState<DoneCheck[] | null>(null);

  useEffect(() => {
    setRepoPath(task.repo_path || task.repo_name || "");
    setDeployedUrl(task.url || "");
    setVerifyResults(null);
  }, [task]);

  const handleStartTask = async (e: React.FormEvent) => {
    e.preventDefault();
    setActionError(null);
    setIsActionLoading(true);
    try {
      await api.startTask(task.id, repoPath.trim() || undefined);
      onRefresh();
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to start task. Please try again.");
      }
    } finally {
      setIsActionLoading(false);
    }
  };

  const handleVerifyTask = async () => {
    setActionError(null);
    setIsActionLoading(true);
    try {
      const res = await api.verifyTask(task.id, deployedUrl.trim() || undefined);
      setVerifyResults(res.checks);
      onRefresh();
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Verification failed. Please check the logs.");
      }
    } finally {
      setIsActionLoading(false);
    }
  };

  const handleSelfReport = async () => {
    setActionError(null);
    setIsActionLoading(true);
    try {
      await api.selfReportTask(task.id, true);
      onRefresh();
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to confirm check.");
      }
    } finally {
      setIsActionLoading(false);
    }
  };

  const handleSkipTask = async () => {
    if (!window.confirm("Skip this task and ask the agents to plan a replacement?")) {
      return;
    }
    setActionError(null);
    setIsActionLoading(true);
    try {
      await api.skipTask(task.id);
      onRefresh();
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to skip task.");
      }
    } finally {
      setIsActionLoading(false);
    }
  };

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

  const checksToDisplay = verifyResults || task.done_checks || [];
  const hasSelfReportCheck = checksToDisplay.some((c) => c.kind === "self_report");

  return (
    <div className="border border-border-subtle rounded-lg p-4 sm:p-6 bg-canvas-card space-y-6 overflow-hidden min-w-0">
      {/* Header tags */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border-subtle pb-4">
        <div className="flex items-center gap-2">
          <Tag label={task.kind} variant={task.kind} />
          <Tag label={task.status} variant={task.status} />
        </div>
        <span className="font-mono text-xs text-ink-secondary">
          {task.hours}h estimated
        </span>
      </div>

      {/* Task Title & Gap */}
      <div className="space-y-2">
        <h3 className="font-serif text-2xl font-normal text-ink tracking-tight">
          {task.title}
        </h3>
        {task.why_now && (
          <p className="text-sm text-ink-secondary leading-relaxed">
            {task.why_now}
          </p>
        )}
      </div>

      {/* Brief in Markdown */}
      {task.brief_md && (
        <div className="border-t border-border-subtle pt-4">
          <span className="block font-mono text-[11px] uppercase tracking-wider text-ink-secondary mb-2">
            Project Brief
          </span>
          <div className="prose-minimal">
            <ReactMarkdown>{task.brief_md}</ReactMarkdown>
          </div>
        </div>
      )}

      {/* Done Checks Checklist */}
      {checksToDisplay.length > 0 && (
        <div className="border-t border-border-subtle pt-4 space-y-3">
          <span className="block font-mono text-[11px] uppercase tracking-wider text-ink-secondary">
            Verification Criteria
          </span>
          <div className="space-y-2">
            {checksToDisplay.map((check, idx) => {
              const isPassed = check.passed === true;
              const isFailed = check.passed === false;
              const checkVariant = isPassed
                ? "verified"
                : isFailed
                ? "failed"
                : "todo";

              return (
                <div
                  key={idx}
                  className="flex flex-col sm:flex-row sm:items-start justify-between gap-2 p-2.5 rounded border border-border-subtle bg-canvas/60 text-xs"
                >
                  <div className="space-y-1">
                    <p className="font-medium text-ink">
                      {check.description}
                    </p>
                    <p className="font-mono text-ink-secondary text-[11px]">
                      {check.target}
                    </p>
                    {check.detail && (
                      <p className="font-mono text-[11px] text-ink-muted">
                        result: {check.detail}
                      </p>
                    )}
                  </div>
                  <div className="shrink-0 self-start">
                    <Tag
                      label={
                        isPassed
                          ? "Passed"
                          : isFailed
                          ? "Check failed"
                          : "Pending"
                      }
                      variant={checkVariant}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Action Area based on status */}
      <div className="border-t border-border-subtle pt-4">
        {actionError && (
          <div className="mb-4 p-3 rounded bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
            {actionError}
          </div>
        )}

        {/* Status: TODO */}
        {task.status === "todo" && (
          <form
            onSubmit={handleStartTask}
            className="space-y-3"
          >
            <div>
              <label
                htmlFor="repo-path"
                className="block text-xs font-mono text-ink-secondary uppercase mb-1"
              >
                Working directory / Repo path
              </label>
              <input
                id="repo-path"
                type="text"
                value={repoPath}
                onChange={(e) => setRepoPath(e.target.value)}
                placeholder="e.g. ~/workplace/my-project"
                className="w-full rounded border border-border-subtle bg-canvas px-3 py-2 text-xs font-mono text-ink placeholder:text-ink-secondary/50 focus:outline-none focus:border-ink transition-colors"
              />
            </div>
            <div className="flex items-center justify-between pt-1">
              <button
                type="submit"
                disabled={isActionLoading}
                className="px-4 py-2 rounded bg-ink text-canvas hover:opacity-90 disabled:opacity-40 transition-opacity text-xs font-medium cursor-pointer"
              >
                {isActionLoading ? "Starting..." : "Start project"}
              </button>
              <button
                type="button"
                onClick={handleSkipTask}
                disabled={isActionLoading}
                className="text-xs text-ink-secondary hover:text-ink transition-colors cursor-pointer"
              >
                Skip this one
              </button>
            </div>
          </form>
        )}

        {/* Status: DOING */}
        {task.status === "doing" && (
          <div className="space-y-4">
            <div>
              <label
                htmlFor="deployed-url"
                className="block text-xs font-mono text-ink-secondary uppercase mb-1"
              >
                Deployed URL (optional)
              </label>
              <input
                id="deployed-url"
                type="url"
                value={deployedUrl}
                onChange={(e) => setDeployedUrl(e.target.value)}
                placeholder="https://..."
                className="w-full rounded border border-border-subtle bg-canvas px-3 py-2 text-xs font-mono text-ink placeholder:text-ink-secondary/50 focus:outline-none focus:border-ink transition-colors"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleVerifyTask}
                  disabled={isActionLoading}
                  className="px-4 py-2 rounded bg-ink text-canvas hover:opacity-90 disabled:opacity-40 transition-opacity text-xs font-medium cursor-pointer"
                >
                  {isActionLoading ? "Verifying..." : "Check if done"}
                </button>

                {hasSelfReportCheck && (
                  <button
                    type="button"
                    onClick={handleSelfReport}
                    disabled={isActionLoading}
                    className="px-3 py-2 rounded border border-border-subtle bg-canvas text-ink hover:border-ink transition-colors text-xs font-medium cursor-pointer"
                  >
                    Yes, done (self-report)
                  </button>
                )}
              </div>

              <button
                type="button"
                onClick={handleSkipTask}
                disabled={isActionLoading}
                className="text-xs text-ink-secondary hover:text-ink transition-colors cursor-pointer"
              >
                Skip this one
              </button>
            </div>
          </div>
        )}

        {/* Status: VERIFIED */}
        {task.status === "verified" && (
          <div className="p-4 rounded border border-[#DAE8D8] dark:border-[rgba(52,101,56,0.35)] bg-[#EDF3EC] dark:bg-[rgba(52,101,56,0.22)] space-y-3">
            <div className="flex items-center gap-2">
              <Tag label="Verified" variant="verified" />
              <span className="text-xs font-medium text-[#346538] dark:text-[#8CE99A]">
                Project verified and logged into your evidence ledger.
              </span>
            </div>
            <p className="text-xs text-ink-secondary">
              Your skills and gaps have been updated. A new task will be planned on the next run.
            </p>
            <div>
              <button
                type="button"
                onClick={handlePlanNext}
                disabled={isActionLoading || pipelineRunning}
                className="px-4 py-2 rounded bg-ink text-canvas hover:opacity-90 disabled:opacity-40 transition-opacity text-xs font-medium cursor-pointer"
              >
                {pipelineRunning ? "Planning next..." : "Plan next"}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
