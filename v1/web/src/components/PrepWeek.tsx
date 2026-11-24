"use client";

import React, { useState, useEffect, useCallback } from "react";
import {
  api,
  safeHref,
  PrepPlan,
  PrepWeekItem,
  PrepPick,
  ApiError,
} from "@/lib/api";
import { Tag } from "./Tag";

interface PrepWeekProps {
  initialPlan?: PrepPlan | null;
  onProgressLogged?: () => void;
}

export function PrepWeek({ initialPlan, onProgressLogged }: PrepWeekProps) {
  const [plan, setPlan] = useState<PrepPlan | null>(initialPlan ?? null);
  const [loading, setLoading] = useState(initialPlan === undefined);
  const [hidden, setHidden] = useState(false);

  // Local tracking for logged hours and completion within the session
  const [loggedByResource, setLoggedByResource] = useState<Record<number, number>>({});
  const [doneResources, setDoneResources] = useState<Set<number>>(new Set());
  const [activeLogId, setActiveLogId] = useState<number | null>(null);
  const [hoursInput, setHoursInput] = useState<string>("1");
  const [noteInput, setNoteInput] = useState<string>("");
  const [submittingId, setSubmittingId] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const loadPlan = useCallback(async () => {
    try {
      setLoading(true);
      const data = await api.getPrepPlan();
      if (!data) {
        setHidden(true);
        setPlan(null);
      } else {
        setPlan(data);
        setHidden(false);
      }
    } catch {
      setHidden(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (initialPlan !== undefined) {
      setPlan(initialPlan);
      setLoading(false);
      setHidden(initialPlan === null);
      return;
    }
    loadPlan();
  }, [initialPlan, loadPlan]);

  if (hidden || loading || !plan) {
    return null;
  }

  // Extract this week's block and items
  const rawThisWeek = plan.this_week;
  const weekItems: PrepWeekItem[] = Array.isArray(rawThisWeek)
    ? rawThisWeek
    : rawThisWeek?.items ?? plan.weekly?.[0]?.items ?? plan.plan?.weekly?.[0]?.items ?? [];

  if (!weekItems || weekItems.length === 0) {
    return null;
  }

  const picks: PrepPick[] = plan.picks ?? plan.plan?.picks ?? [];
  const pickById = new Map<number, PrepPick>();
  for (const p of picks) {
    pickById.set(p.resource_id, p);
  }

  const getPrimarySkill = (item: PrepWeekItem): string | null => {
    if (item.skill) return item.skill;
    if (Array.isArray(item.skills) && item.skills.length > 0) {
      return item.skills[0];
    }
    if (item.skills && typeof item.skills === "object") {
      const entries = Object.entries(item.skills).sort((a, b) => b[1] - a[1]);
      if (entries.length > 0) return entries[0][0];
    }
    if (item.resource_id !== undefined) {
      const pick = pickById.get(item.resource_id);
      if (pick?.skills) {
        const entries = Object.entries(pick.skills).sort((a, b) => b[1] - a[1]);
        if (entries.length > 0) return entries[0][0];
      }
    }
    return null;
  };

  const plannedHours =
    (!Array.isArray(rawThisWeek) && rawThisWeek?.hours) ||
    weekItems.reduce((sum, it) => sum + (Number(it.hours) || 0), 0);

  const loggedHours = weekItems.reduce((sum, it, idx) => {
    const rid = Number(it.resource_id ?? it.id ?? idx);
    const baseLogged = Number(it.logged_hours) || 0;
    const sessionLogged = loggedByResource[rid] || 0;
    const isDone = Boolean(it.done) || doneResources.has(rid);
    const itemTotal = isDone
      ? Math.max(Number(it.hours) || 0, baseLogged + sessionLogged)
      : baseLogged + sessionLogged;
    return sum + itemTotal;
  }, 0);

  const weekNumber =
    (!Array.isArray(rawThisWeek) && rawThisWeek?.week) || 1;

  const handleLogHours = async (item: PrepWeekItem, idx: number) => {
    const rid = Number(item.resource_id ?? item.id ?? idx);
    const parsedHours = parseFloat(hoursInput);
    if (Number.isNaN(parsedHours) || parsedHours <= 0) {
      setActionError("Enter valid hours greater than 0.");
      return;
    }

    setActionError(null);
    setSubmittingId(rid);
    try {
      await api.logPrepProgress({
        resource_id: rid,
        item_id: rid,
        kind: "hours",
        skill: getPrimarySkill(item) ?? undefined,
        hours: parsedHours,
        note: noteInput.trim() || undefined,
      });
      setLoggedByResource((prev) => ({
        ...prev,
        [rid]: roundHours((prev[rid] || 0) + parsedHours),
      }));
      setActiveLogId(null);
      setNoteInput("");
      onProgressLogged?.();
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to log hours.");
      }
    } finally {
      setSubmittingId(null);
    }
  };

  const handleMarkDone = async (item: PrepWeekItem, idx: number) => {
    const rid = Number(item.resource_id ?? item.id ?? idx);
    setActionError(null);
    setSubmittingId(rid);
    try {
      await api.logPrepProgress({
        resource_id: rid,
        item_id: rid,
        kind: "finished",
        skill: getPrimarySkill(item) ?? undefined,
        hours: item.hours,
        done: true,
      });
      setDoneResources((prev) => new Set(prev).add(rid));
      setActiveLogId(null);
      onProgressLogged?.();
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to mark item as finished.");
      }
    } finally {
      setSubmittingId(null);
    }
  };

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-border-subtle pb-2">
        <div className="flex items-baseline gap-2.5">
          <h2 className="font-serif text-xl font-normal text-ink">
            This week
          </h2>
          <span className="font-mono text-[11px] uppercase tracking-wider text-ink-secondary">
            Week {weekNumber}
          </span>
        </div>
        <span className="font-mono text-xs text-ink-secondary">
          {roundHours(loggedHours)}h / {roundHours(plannedHours)}h logged
        </span>
      </div>

      {actionError && (
        <div className="p-3 rounded bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
          {actionError}
        </div>
      )}

      <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden">
        {weekItems.map((item, idx) => {
          const rid = Number(item.resource_id ?? item.id ?? idx);
          const skill = getPrimarySkill(item);
          const href = safeHref(item.url);
          const isDone = Boolean(item.done) || doneResources.has(rid);
          const itemLogged = (Number(item.logged_hours) || 0) + (loggedByResource[rid] || 0);
          const isLogging = activeLogId === rid;
          const isSubmitting = submittingId === rid;

          return (
            <div
              key={`${rid}-${idx}`}
              className="p-3.5 sm:p-4 space-y-2.5 hover:bg-canvas/50 transition-colors"
            >
              <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2">
                <div className="space-y-1.5 min-w-0 flex-1">
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <Tag
                      label={item.kind || "study"}
                      variant={item.kind || "neutral"}
                      className="text-[10px]"
                    />
                    {skill && (
                      <Tag
                        label={skill}
                        variant="neutral"
                        className="text-[10px]"
                      />
                    )}
                    {isDone && (
                      <Tag
                        label="done"
                        variant="verified"
                        className="text-[10px]"
                      />
                    )}
                  </div>

                  <div>
                    {href ? (
                      <a
                        href={href}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="font-medium text-ink hover:underline text-sm break-words"
                      >
                        {item.title} ↗
                      </a>
                    ) : (
                      <span className="font-medium text-ink text-sm break-words">
                        {item.title}
                      </span>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-3 shrink-0 self-start sm:self-auto font-mono text-xs">
                  <span className="text-ink-secondary">
                    {itemLogged > 0
                      ? `${roundHours(itemLogged)}h / ${roundHours(item.hours)}h`
                      : `${roundHours(item.hours)}h`}
                  </span>

                  {!isDone && (
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          if (isLogging) {
                            setActiveLogId(null);
                          } else {
                            setActiveLogId(rid);
                            setHoursInput(String(Math.min(2, item.hours || 1)));
                            setNoteInput("");
                          }
                        }}
                        disabled={isSubmitting}
                        className="px-2.5 py-1 rounded border border-border-subtle bg-canvas hover:bg-canvas-card text-ink text-[11px] font-mono transition-colors cursor-pointer disabled:opacity-40"
                      >
                        {isLogging ? "Cancel" : "Log hours"}
                      </button>

                      <button
                        type="button"
                        onClick={() => handleMarkDone(item, idx)}
                        disabled={isSubmitting}
                        className="px-2.5 py-1 rounded bg-ink text-canvas hover:opacity-90 text-[11px] font-mono transition-opacity cursor-pointer disabled:opacity-40"
                      >
                        {isSubmitting && !isLogging ? "Saving..." : "Done"}
                      </button>
                    </div>
                  )}
                </div>
              </div>

              {isLogging && (
                <div className="pt-2 border-t border-border-subtle/70 flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
                  <div className="flex items-center gap-1.5">
                    <label
                      htmlFor={`prep-week-hours-${rid}`}
                      className="font-mono text-[11px] text-ink-secondary"
                    >
                      Hours:
                    </label>
                    <input
                      id={`prep-week-hours-${rid}`}
                      type="number"
                      min="0.25"
                      step="0.25"
                      value={hoursInput}
                      onChange={(e) => setHoursInput(e.target.value)}
                      className="w-20 px-2 py-1 rounded border border-border-subtle bg-canvas text-ink font-mono text-xs focus:outline-none focus-visible:ring-1 focus-visible:ring-ink"
                    />
                  </div>

                  <input
                    type="text"
                    placeholder="Optional progress note..."
                    value={noteInput}
                    onChange={(e) => setNoteInput(e.target.value)}
                    className="flex-1 min-w-0 px-2.5 py-1 rounded border border-border-subtle bg-canvas text-ink text-xs focus:outline-none focus-visible:ring-1 focus-visible:ring-ink"
                  />

                  <button
                    type="button"
                    onClick={() => handleLogHours(item, idx)}
                    disabled={isSubmitting}
                    className="px-3 py-1 rounded bg-ink text-canvas hover:opacity-90 text-xs font-medium transition-opacity cursor-pointer disabled:opacity-40 self-start sm:self-auto"
                  >
                    {isSubmitting ? "Logging..." : "Save"}
                  </button>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}

function roundHours(n: number): number {
  return Math.round(n * 100) / 100;
}
