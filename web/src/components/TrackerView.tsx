"use client";

import React, { useState } from "react";
import { Task, Gap, SkillItem, RunItem, Level, api, ApiError } from "@/lib/api";
import { Tag } from "./Tag";
import { LearningPlan } from "./LearningPlan";
import { PostDrafts } from "./PostDrafts";
import { Readiness } from "./Readiness";
import { Roadmap } from "./Roadmap";
import { QuizFlow } from "./QuizFlow";
import { HealthPanel } from "./HealthPanel";

interface TrackerViewProps {
  tasks: Task[];
  gaps: Gap[];
  skills: SkillItem[];
  postings: number;
  runs: RunItem[];
  isRunning: boolean;
  onRefresh: () => void;
}

export function TrackerView({
  tasks,
  gaps,
  skills,
  postings,
  runs,
  isRunning,
  onRefresh,
}: TrackerViewProps) {
  const [expandedSkill, setExpandedSkill] = useState<string | null>(null);
  const [isAgentRunning, setIsAgentRunning] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [prepRefreshKey, setPrepRefreshKey] = useState(0);

  const handlePrepRefresh = () => {
    setPrepRefreshKey((k) => k + 1);
    onRefresh();
  };

  const knownSkills = Array.from(
    new Set([
      ...gaps.map((g) => g.skill),
      ...skills.map((s) => s.skill),
      ...tasks.map((t) => t.gap_skill),
    ].filter(Boolean))
  );

  const handleRunAgents = async () => {
    setActionError(null);
    setIsAgentRunning(true);
    try {
      await api.runDaily();
      onRefresh();
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to trigger agent workflow.");
      }
    } finally {
      setIsAgentRunning(false);
    }
  };

  // Group tasks
  const inProgressTasks = tasks.filter((t) => t.status === "doing");
  const todoTasks = tasks.filter((t) => t.status === "todo");
  const verifiedTasks = tasks.filter((t) => t.status === "verified");
  const skippedTasks = tasks.filter((t) => t.status === "skipped");

  const taskGroups = [
    { title: "In Progress", tasks: inProgressTasks, emptyText: "No tasks in progress" },
    { title: "To Do", tasks: todoTasks, emptyText: "No pending tasks" },
    { title: "Verified", tasks: verifiedTasks, emptyText: "No verified tasks yet" },
    { title: "Skipped", tasks: skippedTasks, emptyText: "None" },
  ];

  // Helper for 4-step level meter
  const renderLevelMeter = (level: Level) => {
    const levels: Level[] = ["none", "exposure", "working", "strong"];
    const activeIndex = levels.indexOf(level);

    return (
      <div className="flex items-center gap-1" title={`Level: ${level}`}>
        {levels.map((lvl, idx) => {
          const isFilled = idx <= activeIndex && activeIndex > 0;
          return (
            <span
              key={lvl}
              className={`inline-block w-2.5 h-1.5 rounded-sm transition-colors ${
                isFilled
                  ? "bg-ink"
                  : "bg-border-subtle"
              }`}
            />
          );
        })}
        <span className="font-mono text-[11px] text-ink-secondary ml-1.5 capitalize">
          {level}
        </span>
      </div>
    );
  };

  return (
    <div className="tab-fade space-y-12">
      {actionError && (
        <div className="p-3 rounded bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
          {actionError}
        </div>
      )}

      {/* Role Readiness Gauge & Per-Skill Breakdown */}
      <Readiness refreshKey={prepRefreshKey} />

      {/* Prep Strategy Roadmap & Hour Logging */}
      <Roadmap
        refreshKey={prepRefreshKey}
        onProgressLogged={handlePrepRefresh}
      />

      {/* Interactive Skill Quiz Flow */}
      <QuizFlow
        skills={knownSkills}
        onQuizCompleted={() => handlePrepRefresh()}
      />

      {/* (a) Tasks grouped - Fix: Line 1 full title (no truncation), Line 2 mono meta */}
      <section className="space-y-4">
        <div className="flex items-baseline justify-between border-b border-border-subtle pb-2">
          <h2 className="font-serif text-xl font-normal text-ink">
            Assigned Projects
          </h2>
          <span className="font-mono text-xs text-ink-secondary">
            {tasks.length} total
          </span>
        </div>

        <div className="space-y-6">
          {taskGroups.map((group) => {
            if (group.tasks.length === 0 && group.title === "Skipped") return null;

            return (
              <div key={group.title} className="space-y-2">
                <span className="block font-mono text-[11px] uppercase tracking-wider text-ink-secondary">
                  {group.title} ({group.tasks.length})
                </span>

                {group.tasks.length === 0 ? (
                  <p className="text-xs text-ink-secondary italic py-1">
                    {group.emptyText}
                  </p>
                ) : (
                  <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden">
                    {group.tasks.map((task) => (
                      <div
                        key={task.id}
                        className="p-3 text-xs hover:bg-canvas/50 transition-colors space-y-1.5"
                      >
                        {/* Line 1: full title, wrapping allowed, no truncation */}
                        <div className="font-medium text-ink leading-snug break-words">
                          {task.title}
                        </div>
                        {/* Line 2: mono meta (gap skill · hours · date) */}
                        <div className="flex items-center gap-2 text-ink-secondary font-mono text-[11px] flex-wrap">
                          <Tag
                            label={task.gap_skill}
                            variant="neutral"
                            className="shrink-0 text-[10px]"
                          />
                          <span>·</span>
                          <span>{task.hours}h</span>
                          <span>·</span>
                          <span>
                            {(task.verified_at || task.started_at || task.created_at).slice(0, 10)}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>

      {/* Learning Plan Section */}
      <LearningPlan />

      {/* (b) Skill gaps */}
      <section className="space-y-4">
        <div className="flex items-baseline justify-between border-b border-border-subtle pb-2">
          <h2 className="font-serif text-xl font-normal text-ink">
            Skill Gaps
          </h2>
          <span className="font-mono text-xs text-ink-secondary">
            market priority
          </span>
        </div>

        {gaps.length === 0 ? (
          <p className="text-xs text-ink-secondary italic">
            No gaps analyzed yet. Run agents to evaluate postings.
          </p>
        ) : (
          <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden">
            {gaps.map((gap) => (
              <div
                key={gap.skill}
                className="p-3.5 space-y-1.5 text-xs hover:bg-canvas/50 transition-colors"
              >
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <span className="font-medium text-ink text-sm">
                    {gap.skill}
                  </span>
                  <div className="flex items-center gap-3">
                    <span className="font-mono text-xs text-ink-muted">
                      {Math.round(gap.demand * 100)}% of postings
                    </span>
                    <Tag label={gap.have} variant={gap.have} className="text-[10px]" />
                  </div>
                </div>
                {gap.why && (
                  <p className="text-ink-secondary text-xs leading-relaxed">
                    {gap.why}
                  </p>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* (c) Skills with 4-step level meter & clickable evidence */}
      <section className="space-y-4">
        <div className="flex items-baseline justify-between border-b border-border-subtle pb-2">
          <h2 className="font-serif text-xl font-normal text-ink">
            Evidenced Skills
          </h2>
          <span className="font-mono text-xs text-ink-secondary">
            {skills.length} verified
          </span>
        </div>

        {skills.length === 0 ? (
          <p className="text-xs text-ink-secondary italic">
            No evidenced skills logged yet.
          </p>
        ) : (
          <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden">
            {skills.map((s) => {
              const isExpanded = expandedSkill === s.skill;
              return (
                <div
                  key={s.skill}
                  className="transition-colors hover:bg-canvas/50"
                >
                  <button
                    type="button"
                    onClick={() =>
                      setExpandedSkill(isExpanded ? null : s.skill)
                    }
                    className="w-full flex flex-col sm:flex-row sm:items-center justify-between gap-2 p-3 text-left focus:outline-none focus-visible:ring-1 focus-visible:ring-ink"
                  >
                    <span className="font-medium text-ink text-xs">
                      {s.skill}
                    </span>
                    <div className="flex items-center gap-4">
                      {renderLevelMeter(s.level)}
                      <span className="text-ink-secondary text-xs">
                        {isExpanded ? "−" : "+"}
                      </span>
                    </div>
                  </button>

                  {isExpanded && (
                    <div className="px-3 pb-3 pt-1 border-t border-border-subtle/60 bg-canvas/40 space-y-1">
                      <p className="text-xs text-ink-muted leading-relaxed">
                        {s.evidence || "No evidence text recorded."}
                      </p>
                      <div className="flex items-center gap-3 font-mono text-[10px] text-ink-secondary">
                        <span>source: {s.source_ref}</span>
                        <span>updated: {s.updated_at?.slice(0, 10)}</span>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* LinkedIn Post Drafts Section */}
      <PostDrafts />

      {/* Footer Line & Agent Runs */}
      <footer className="pt-8 border-t border-border-subtle space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
          <span className="text-ink-secondary">
            <span className="font-mono text-ink font-medium">{postings}</span>{" "}
            postings analysed
          </span>

          <button
            type="button"
            onClick={handleRunAgents}
            disabled={isAgentRunning || isRunning}
            className="px-4 py-1.5 rounded bg-ink text-canvas hover:opacity-90 disabled:opacity-40 transition-opacity text-xs font-medium self-start sm:self-auto cursor-pointer"
          >
            {isAgentRunning || isRunning ? "Running agents..." : "Run agents now"}
          </button>
        </div>

        {runs.length > 0 && (
          <div className="space-y-1.5 pt-2">
            <span className="block font-mono text-[10px] uppercase tracking-wider text-ink-secondary">
              Recent agent runs
            </span>
            <div className="border border-border-subtle rounded bg-canvas-card p-3 space-y-1 max-h-48 overflow-y-auto font-mono text-[11px]">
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
                  <span className="text-ink-secondary truncate flex-1">
                    {r.detail || "completed"}
                  </span>
                  <span className="text-[10px] text-ink-secondary shrink-0">
                    {r.started_at?.slice(11, 16)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </footer>

      {/* System Health Panel */}
      <HealthPanel />
    </div>
  );
}
