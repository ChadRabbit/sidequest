"use client";
import { safeHref } from "@/lib/safeHref";

import React, { useState, useEffect, useCallback } from "react";
import { api, LearningData, LearningRec, ApiError } from "@/lib/api";
import { Tag } from "./Tag";
import { CommunitySignal } from "./CommunitySignal";

export function LearningPlan() {
  const [data, setData] = useState<LearningData | null>(null);
  const [loading, setLoading] = useState(true);
  const [hidden, setHidden] = useState(false);
  const [showDismissed, setShowDismissed] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [updatingId, setUpdatingId] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const loadLearning = useCallback(async () => {
    try {
      setLoading(true);
      const res = await api.getLearning();
      setData(res);
      setHidden(false);
    } catch {
      // If endpoint returns 404 or fails, hide section silently
      setHidden(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadLearning();
  }, [loadLearning]);

  const handleRefresh = async () => {
    setActionError(null);
    setIsRefreshing(true);
    try {
      const res = await api.refreshLearning();
      setData(res);
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to refresh learning recommendations.");
      }
    } finally {
      setIsRefreshing(false);
    }
  };

  const handleStatusChange = async (id: number, newStatus: string) => {
    setActionError(null);
    setUpdatingId(id);
    try {
      const updated = await api.updateLearningStatus(id, newStatus);
      setData((prev) => {
        if (!prev) return null;
        return {
          ...prev,
          recs: prev.recs.map((r) => (r.id === id ? updated : r)),
        };
      });
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to update status.");
      }
    } finally {
      setUpdatingId(null);
    }
  };

  if (hidden) {
    return <CommunitySignal />;
  }

  if (loading) {
    return (
      <div className="py-2">
        <p className="font-mono text-xs text-ink-secondary">
          Loading learning plan...
        </p>
      </div>
    );
  }

  if (!data) {
    return <CommunitySignal />;
  }

  const recs = data.recs || [];
  const inProgressRecs = recs.filter((r) => r.status === "in_progress");
  const plannedRecs = recs.filter((r) => r.status === "planned");
  const suggestedRecs = recs.filter((r) => r.status === "suggested");
  const doneRecs = recs.filter((r) => r.status === "done");
  const dismissedRecs = recs.filter((r) => r.status === "dismissed");

  const groups = [
    { title: "In Progress", recs: inProgressRecs },
    { title: "Planned", recs: plannedRecs },
    { title: "Suggested", recs: suggestedRecs },
    { title: "Done", recs: doneRecs },
  ];

  const renderRecRow = (rec: LearningRec) => {
    const isUpdating = updatingId === rec.id;
    const isVerifiedUrl = rec.url_verified === 1 && Boolean(rec.url);

    return (
      <div
        key={rec.id}
        className="p-3.5 space-y-2 hover:bg-canvas/50 transition-colors"
      >
        <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2">
          <div className="space-y-1 min-w-0 flex-1">
            <div className="flex items-center gap-2 flex-wrap">
              <Tag label={rec.kind} variant="neutral" className="text-[10px]" />
              {isVerifiedUrl ? (
                <a
                  href={safeHref(rec.url)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-medium text-ink hover:underline text-sm break-words"
                >
                  {rec.title} ↗
                </a>
              ) : (
                <span className="font-medium text-ink text-sm break-words">
                  {rec.title}
                </span>
              )}
            </div>
            <div className="flex items-center gap-2 font-mono text-[11px] text-ink-secondary flex-wrap">
              <span>{rec.provider}</span>
              <span>·</span>
              <span>{rec.cost || "Free"}</span>
              <span>·</span>
              <span>~{rec.hours}h</span>
              <span>·</span>
              <span>impact {Math.round(rec.impact * 100)}%</span>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0 self-start sm:self-auto">
            <label htmlFor={`learning-status-${rec.id}`} className="sr-only">
              Status for {rec.title}
            </label>
            <select
              id={`learning-status-${rec.id}`}
              aria-label={`Status for ${rec.title}`}
              value={rec.status}
              disabled={isUpdating}
              onChange={(e) => handleStatusChange(rec.id, e.target.value)}
              className="px-2 py-1 rounded border border-border-subtle bg-canvas-card text-ink text-xs font-mono focus:outline-none focus-visible:ring-1 focus-visible:ring-ink"
            >
              <option value="suggested">Suggested</option>
              <option value="planned">Planned</option>
              <option value="in_progress">In progress</option>
              <option value="done">Done</option>
              <option value="dismissed">Dismissed</option>
            </select>
          </div>
        </div>

        {rec.why && (
          <p className="text-xs text-ink-secondary leading-relaxed">
            {rec.why}
          </p>
        )}
      </div>
    );
  };

  return (
    <section className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-baseline justify-between gap-2 border-b border-border-subtle pb-2">
        <h2 className="font-serif text-xl font-normal text-ink">
          Learning Plan
        </h2>
        <button
          type="button"
          onClick={handleRefresh}
          disabled={isRefreshing}
          className="text-xs text-ink-secondary hover:text-ink transition-colors cursor-pointer disabled:opacity-40 self-start sm:self-auto"
        >
          {isRefreshing ? "Refreshing..." : "Refresh recommendations"}
        </button>
      </div>

      {actionError && (
        <div className="p-3 rounded bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
          {actionError}
        </div>
      )}

      {/* Summary paragraph */}
      {data.summary && (
        <p className="text-xs sm:text-sm text-ink-secondary leading-relaxed">
          {data.summary}
        </p>
      )}

      {/* Groups */}
      <div className="space-y-6">
        {groups.map((g) => {
          if (g.recs.length === 0) return null;
          return (
            <div key={g.title} className="space-y-2">
              <span className="block font-mono text-[11px] uppercase tracking-wider text-ink-secondary">
                {g.title} ({g.recs.length})
              </span>
              <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden">
                {g.recs.map(renderRecRow)}
              </div>
            </div>
          );
        })}

        {/* Dismissed section hidden behind toggle */}
        {dismissedRecs.length > 0 && (
          <div className="space-y-2 pt-2">
            <button
              type="button"
              onClick={() => setShowDismissed(!showDismissed)}
              className="text-xs font-mono text-ink-secondary hover:text-ink transition-colors cursor-pointer"
            >
              {showDismissed
                ? `Hide dismissed (${dismissedRecs.length})`
                : `Show dismissed (${dismissedRecs.length})`}
            </button>

            {showDismissed && (
              <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden">
                {dismissedRecs.map(renderRecRow)}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Community Signal: What practitioners say */}
      <CommunitySignal />
    </section>
  );
}
