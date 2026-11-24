"use client";

import React, { useState, useEffect, useCallback } from "react";
import ReactMarkdown from "react-markdown";
import {
  api,
  safeHref,
  PrepPlan,
  PrepMilestone,
  PrepPick,
  ApiError,
} from "@/lib/api";
import { Tag } from "./Tag";

interface RoadmapProps {
  initialPlan?: PrepPlan | null;
  refreshKey?: number;
  onProgressLogged?: () => void;
}

export function Roadmap({
  initialPlan,
  refreshKey = 0,
  onProgressLogged,
}: RoadmapProps) {
  const [plan, setPlan] = useState<PrepPlan | null>(initialPlan ?? null);
  const [loading, setLoading] = useState(initialPlan === undefined);
  const [hidden, setHidden] = useState(false);
  const [showRationale, setShowRationale] = useState(false);

  // Inline 'Log hours' form state
  const [openMilestoneIdx, setOpenMilestoneIdx] = useState<number | null>(null);
  const [selectedResourceId, setSelectedResourceId] = useState<number>(0);
  const [hoursInput, setHoursInput] = useState<string>("1.5");
  const [noteInput, setNoteInput] = useState<string>("");
  const [kindInput, setKindInput] = useState<"hours" | "finished">("hours");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);

  const loadPlan = useCallback(async () => {
    try {
      setLoading(true);
      const res = await api.getPrepPlan();
      if (!res) {
        setHidden(true);
        setPlan(null);
      } else {
        setPlan(res);
        setHidden(false);
      }
    } catch {
      setHidden(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (initialPlan !== undefined && refreshKey === 0) {
      setPlan(initialPlan);
      setHidden(initialPlan === null);
      setLoading(false);
      return;
    }
    loadPlan();
  }, [initialPlan, refreshKey, loadPlan]);

  if (hidden || loading || !plan) {
    return null;
  }

  const milestones: PrepMilestone[] =
    plan.milestones ?? plan.plan?.milestones ?? [];
  if (milestones.length === 0) {
    return null;
  }

  const picks: PrepPick[] = plan.picks ?? plan.plan?.picks ?? [];
  const pickById = new Map<number, PrepPick>();
  for (const p of picks) {
    pickById.set(p.resource_id, p);
  }

  const currentWeek =
    (!Array.isArray(plan.this_week) && plan.this_week?.week) || 1;

  const getMilestoneStatus = (
    m: PrepMilestone
  ): { label: "completed" | "current" | "upcoming"; variant: string } => {
    if (m.status === "completed") {
      return { label: "completed", variant: "verified" };
    }
    if (m.status === "current") {
      return { label: "current", variant: "doing" };
    }
    if (m.status === "upcoming") {
      return { label: "upcoming", variant: "todo" };
    }
    if (m.end_week < currentWeek) {
      return { label: "completed", variant: "verified" };
    }
    if (m.start_week <= currentWeek && currentWeek <= m.end_week) {
      return { label: "current", variant: "doing" };
    }
    return { label: "upcoming", variant: "todo" };
  };

  const getMilestoneSkills = (m: PrepMilestone): string[] => {
    if (Array.isArray(m.skills) && m.skills.length > 0) {
      return m.skills;
    }
    const skillWeights = new Map<string, number>();
    for (const rid of m.items || []) {
      const pick = pickById.get(rid);
      if (pick?.skills) {
        for (const [sk, w] of Object.entries(pick.skills)) {
          skillWeights.set(sk, (skillWeights.get(sk) || 0) + Number(w));
        }
      }
    }
    if (skillWeights.size > 0) {
      return Array.from(skillWeights.entries())
        .sort((a, b) => b[1] - a[1])
        .map(([sk]) => sk)
        .slice(0, 4);
    }
    const colonIdx = m.title.indexOf(":");
    if (colonIdx !== -1) {
      return m.title
        .slice(colonIdx + 1)
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
    }
    return [];
  };

  const handleOpenLogForm = (m: PrepMilestone) => {
    setActionError(null);
    setActionSuccess(null);
    if (openMilestoneIdx === m.index) {
      setOpenMilestoneIdx(null);
      return;
    }
    const defaultRid = m.items?.[0] ?? picks[0]?.resource_id ?? 0;
    setSelectedResourceId(defaultRid);
    setHoursInput("1.5");
    setKindInput("hours");
    setNoteInput("");
    setOpenMilestoneIdx(m.index);
  };

  const handleSubmitHours = async (
    e: React.FormEvent,
    m: PrepMilestone
  ) => {
    e.preventDefault();
    const parsedHours = parseFloat(hoursInput);
    if (Number.isNaN(parsedHours) || parsedHours <= 0) {
      setActionError("Please enter valid hours greater than 0.");
      return;
    }

    const rid = selectedResourceId || m.items?.[0] || picks[0]?.resource_id || 0;
    const skills = getMilestoneSkills(m);

    setActionError(null);
    setActionSuccess(null);
    setIsSubmitting(true);
    try {
      await api.logPrepProgress({
        resource_id: rid,
        item_id: rid,
        kind: kindInput,
        skill: skills[0],
        hours: parsedHours,
        note: noteInput.trim() || undefined,
        done: kindInput === "finished",
      });
      setActionSuccess(
        `Logged ${parsedHours}h${
          kindInput === "finished" ? " (marked finished)" : ""
        } for ${m.title}.`
      );
      setOpenMilestoneIdx(null);
      setNoteInput("");
      await loadPlan();
      onProgressLogged?.();
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to log progress.");
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const rationaleMd = plan.rationale_md ?? plan.plan?.rationale_md ?? "";
  const totalPlannedHours =
    plan.hours_planned ??
    plan.plan?.hours_planned ??
    milestones.reduce((s, m) => s + (Number(m.hours) || 0), 0);

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-border-subtle pb-2">
        <div className="flex items-baseline gap-2.5">
          <h2 className="font-serif text-xl font-normal text-ink">
            Prep Roadmap
          </h2>
          {plan.version && (
            <span className="font-mono text-[11px] text-ink-secondary">
              v{plan.version}
            </span>
          )}
        </div>
        <span className="font-mono text-xs text-ink-secondary">
          {milestones.length} milestones · {Math.round(totalPlannedHours * 10) / 10}h total
        </span>
      </div>

      {actionError && (
        <div className="p-3 rounded bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
          {actionError}
        </div>
      )}

      {actionSuccess && (
        <div className="p-3 rounded bg-[#EDF3EC] dark:bg-[rgba(52,101,56,0.22)] border border-[#DAE8D8] dark:border-[rgba(52,101,56,0.35)] text-xs text-[#346538] dark:text-[#8CE99A] flex items-center justify-between gap-2">
          <span>{actionSuccess}</span>
          <button
            type="button"
            onClick={() => setActionSuccess(null)}
            className="font-mono text-[11px] underline cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {rationaleMd && (
        <div className="border border-border-subtle rounded-lg p-3.5 bg-canvas-card space-y-2">
          <div className="flex items-center justify-between gap-2">
            <span className="font-mono text-[11px] uppercase tracking-wider text-ink-secondary">
              Strategy Rationale
            </span>
            <button
              type="button"
              onClick={() => setShowRationale((s) => !s)}
              className="font-mono text-xs text-ink-secondary hover:text-ink cursor-pointer"
            >
              {showRationale ? "Hide" : "Read rationale"}
            </button>
          </div>
          {showRationale && (
            <div className="prose-minimal text-xs text-ink-muted pt-1">
              <ReactMarkdown>{rationaleMd}</ReactMarkdown>
            </div>
          )}
        </div>
      )}

      <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden">
        {milestones.map((m) => {
          const status = getMilestoneStatus(m);
          const skills = getMilestoneSkills(m);
          const isFormOpen = openMilestoneIdx === m.index;
          const milestonePicks = (m.items || [])
            .map((rid) => pickById.get(rid))
            .filter((p): p is PrepPick => Boolean(p));

          return (
            <div
              key={m.index}
              className="p-4 space-y-3 hover:bg-canvas/40 transition-colors"
            >
              <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2">
                <div className="space-y-1.5 min-w-0 flex-1">
                  <div className="flex items-center gap-2 flex-wrap">
                    <Tag
                      label={status.label}
                      variant={status.variant}
                      className="text-[10px]"
                    />
                    <span className="font-mono text-[11px] text-ink-secondary">
                      {m.start_week === m.end_week
                        ? `Week ${m.start_week}`
                        : `Weeks ${m.start_week}–${m.end_week}`}
                    </span>
                    <span className="font-mono text-[11px] text-ink-secondary">
                      · {m.hours}h
                    </span>
                  </div>

                  <h3 className="font-serif text-base font-normal text-ink leading-snug break-words">
                    {m.title}
                  </h3>

                  {skills.length > 0 && (
                    <div className="flex items-center gap-1.5 flex-wrap pt-0.5">
                      {skills.map((sk) => (
                        <Tag
                          key={sk}
                          label={sk}
                          variant="neutral"
                          className="text-[10px]"
                        />
                      ))}
                    </div>
                  )}
                </div>

                <button
                  type="button"
                  onClick={() => handleOpenLogForm(m)}
                  className="px-3 py-1 rounded border border-border-subtle bg-canvas hover:bg-canvas-card text-ink font-mono text-xs transition-colors cursor-pointer shrink-0 self-start sm:self-auto"
                >
                  {isFormOpen ? "Cancel" : "Log hours"}
                </button>
              </div>

              {/* Milestone resources */}
              {milestonePicks.length > 0 && (
                <ul className="space-y-1.5 pt-1">
                  {milestonePicks.map((p) => {
                    const href = safeHref(p.url);
                    return (
                      <li
                        key={p.resource_id}
                        className="flex flex-wrap items-baseline justify-between gap-2 text-xs pl-2 border-l border-border-subtle"
                      >
                        <div className="flex items-center gap-2 min-w-0 flex-wrap">
                          <span className="font-mono text-[10px] uppercase text-ink-secondary">
                            {p.kind}
                          </span>
                          {href ? (
                            <a
                              href={href}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="text-ink hover:underline break-words"
                            >
                              {p.title} ↗
                            </a>
                          ) : (
                            <span className="text-ink break-words">
                              {p.title}
                            </span>
                          )}
                        </div>
                        <span className="font-mono text-[11px] text-ink-secondary shrink-0">
                          {p.hours}h
                        </span>
                      </li>
                    );
                  })}
                </ul>
              )}

              {/* Milestone exit check / capstone */}
              {(m.check?.target || m.capstone?.title) && (
                <div className="pt-1 flex flex-wrap items-center gap-2 font-mono text-[11px] text-ink-secondary">
                  {m.check?.target && <span>Exit check: {m.check.target}</span>}
                  {m.capstone?.title && (
                    <span>· Capstone: {m.capstone.title}</span>
                  )}
                </div>
              )}

              {/* Inline 'Log hours' form */}
              {isFormOpen && (
                <form
                  onSubmit={(e) => handleSubmitHours(e, m)}
                  className="pt-3 border-t border-border-subtle space-y-2.5"
                >
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                    {milestonePicks.length > 0 && (
                      <div className="sm:col-span-2">
                        <label
                          htmlFor={`roadmap-res-${m.index}`}
                          className="block font-mono text-[10px] uppercase tracking-wider text-ink-secondary mb-1"
                        >
                          Resource
                        </label>
                        <select
                          id={`roadmap-res-${m.index}`}
                          value={selectedResourceId}
                          onChange={(e) =>
                            setSelectedResourceId(Number(e.target.value))
                          }
                          className="w-full px-2.5 py-1.5 rounded border border-border-subtle bg-canvas text-ink text-xs focus:outline-none focus-visible:ring-1 focus-visible:ring-ink"
                        >
                          {milestonePicks.map((p) => (
                            <option key={p.resource_id} value={p.resource_id}>
                              {p.title} ({p.hours}h)
                            </option>
                          ))}
                        </select>
                      </div>
                    )}

                    <div className="flex items-end gap-2">
                      <div className="flex-1">
                        <label
                          htmlFor={`roadmap-hours-${m.index}`}
                          className="block font-mono text-[10px] uppercase tracking-wider text-ink-secondary mb-1"
                        >
                          Hours
                        </label>
                        <input
                          id={`roadmap-hours-${m.index}`}
                          type="number"
                          min="0.25"
                          step="0.25"
                          value={hoursInput}
                          onChange={(e) => setHoursInput(e.target.value)}
                          className="w-full px-2.5 py-1.5 rounded border border-border-subtle bg-canvas text-ink font-mono text-xs focus:outline-none focus-visible:ring-1 focus-visible:ring-ink"
                        />
                      </div>

                      <div>
                        <label
                          htmlFor={`roadmap-kind-${m.index}`}
                          className="block font-mono text-[10px] uppercase tracking-wider text-ink-secondary mb-1"
                        >
                          Action
                        </label>
                        <select
                          id={`roadmap-kind-${m.index}`}
                          value={kindInput}
                          onChange={(e) =>
                            setKindInput(
                              e.target.value as "hours" | "finished"
                            )
                          }
                          className="px-2 py-1.5 rounded border border-border-subtle bg-canvas text-ink font-mono text-xs focus:outline-none focus-visible:ring-1 focus-visible:ring-ink"
                        >
                          <option value="hours">Log hours</option>
                          <option value="finished">Mark finished</option>
                        </select>
                      </div>
                    </div>
                  </div>

                  <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
                    <input
                      type="text"
                      placeholder="Optional note (what you covered or built)..."
                      value={noteInput}
                      onChange={(e) => setNoteInput(e.target.value)}
                      className="flex-1 min-w-0 px-2.5 py-1.5 rounded border border-border-subtle bg-canvas text-ink text-xs focus:outline-none focus-visible:ring-1 focus-visible:ring-ink"
                    />
                    <button
                      type="submit"
                      disabled={isSubmitting}
                      className="px-4 py-1.5 rounded bg-ink text-canvas hover:opacity-90 text-xs font-medium transition-opacity cursor-pointer disabled:opacity-40 self-start sm:self-auto"
                    >
                      {isSubmitting ? "Saving..." : "Submit log"}
                    </button>
                  </div>
                </form>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}
