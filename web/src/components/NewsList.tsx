"use client";
import { safeHref } from "@/lib/safeHref";

import React, { useState, useEffect, useCallback } from "react";
import { api, NewsItem, ApiError } from "@/lib/api";

export function NewsList() {
  const [items, setItems] = useState<NewsItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [hidden, setHidden] = useState(false);
  const [pendingIds, setPendingIds] = useState<Set<string>>(new Set());
  const [actionError, setActionError] = useState<string | null>(null);

  const loadNews = useCallback(async () => {
    try {
      setLoading(true);
      const data = await api.getNews();
      const newsItems = data?.items || [];
      // Filter out dismissed items
      const active = newsItems.filter((it) => it.status !== "dismissed");
      setItems(active.slice(0, 5));
      setHidden(false);
    } catch {
      // If endpoint returns 404 or fails, hide silently
      setHidden(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadNews();
  }, [loadNews]);

  const handleUpdateStatus = async (
    id: string,
    status: "saved" | "dismissed"
  ) => {
    setActionError(null);
    setPendingIds((prev) => new Set(prev).add(id));
    try {
      await api.updateNewsStatus(id, status);
      if (status === "dismissed") {
        setItems((prev) => prev.filter((it) => it.id !== id));
      } else {
        setItems((prev) =>
          prev.map((it) => (it.id === id ? { ...it, status } : it))
        );
      }
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to update news item.");
      }
    } finally {
      setPendingIds((prev) => {
        const next = new Set(prev);
        next.delete(id);
        return next;
      });
    }
  };

  if (hidden) {
    return null;
  }

  if (loading) {
    return (
      <div className="py-2">
        <p className="font-mono text-xs text-ink-secondary">
          Loading today&apos;s reading...
        </p>
      </div>
    );
  }

  if (items.length === 0) {
    return null;
  }

  return (
    <section className="space-y-4">
      <div className="flex items-baseline justify-between border-b border-border-subtle pb-2">
        <h2 className="font-serif text-xl font-normal text-ink">
          For you today
        </h2>
        <span className="font-mono text-xs text-ink-secondary">
          {items.length} curated
        </span>
      </div>

      {actionError && (
        <div className="p-3 rounded bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
          {actionError}
        </div>
      )}

      <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden">
        {items.map((item) => {
          const isPending = pendingIds.has(item.id);
          const isSaved = item.status === "saved";

          return (
            <div
              key={item.id}
              className="p-3.5 space-y-2 hover:bg-canvas/50 transition-colors"
            >
              <div className="flex flex-col sm:flex-row sm:items-baseline justify-between gap-1.5">
                <a
                  href={safeHref(item.url)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-medium text-ink hover:underline text-xs sm:text-sm break-words"
                >
                  {item.title} ↗
                </a>
                <div className="flex items-center gap-2 font-mono text-[11px] text-ink-secondary shrink-0">
                  <span>{item.source}</span>
                  {item.published && (
                    <>
                      <span>·</span>
                      <span>{item.published.slice(0, 10)}</span>
                    </>
                  )}
                </div>
              </div>

              {item.why && (
                <p className="text-xs text-ink-secondary leading-relaxed">
                  {item.why}
                </p>
              )}

              <div className="flex items-center gap-3 pt-1 text-xs">
                <button
                  type="button"
                  onClick={() => handleUpdateStatus(item.id, "saved")}
                  disabled={isPending || isSaved}
                  className={`transition-colors cursor-pointer disabled:opacity-40 ${
                    isSaved
                      ? "text-ink font-medium"
                      : "text-ink-secondary hover:text-ink"
                  }`}
                >
                  {isPending && !isSaved ? "Saving..." : isSaved ? "Saved" : "Save"}
                </button>
                <span className="text-border-subtle select-none">·</span>
                <button
                  type="button"
                  onClick={() => handleUpdateStatus(item.id, "dismissed")}
                  disabled={isPending}
                  className="text-ink-secondary hover:text-ink transition-colors cursor-pointer disabled:opacity-40"
                >
                  {isPending ? "Dismissing..." : "Dismiss"}
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
