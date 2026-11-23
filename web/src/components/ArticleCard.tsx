"use client";
import { safeHref } from "@/lib/safeHref";

import React, { useState, useEffect, useCallback } from "react";
import ReactMarkdown from "react-markdown";
import { api, ArticleItem, ApiError } from "@/lib/api";

interface ArticleCardProps {
  taskId: number;
}

export function ArticleCard({ taskId }: ArticleCardProps) {
  const [article, setArticle] = useState<ArticleItem | null>(null);
  const [loading, setLoading] = useState(true);
  const [hidden, setHidden] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [isGenerating, setIsGenerating] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const loadArticle = useCallback(async () => {
    try {
      setLoading(true);
      const items = await api.getArticles(taskId);
      if (Array.isArray(items) && items.length > 0) {
        setArticle(items[0]);
      } else {
        setArticle(null);
      }
      setHidden(false);
    } catch {
      // If endpoint returns 404 or fails, hide section silently
      setHidden(true);
    } finally {
      setLoading(false);
    }
  }, [taskId]);

  useEffect(() => {
    loadArticle();
  }, [loadArticle]);

  const handleWritePrimer = async () => {
    setActionError(null);
    setIsGenerating(true);
    try {
      const created = await api.writePrimerForTask(taskId);
      setArticle(created);
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to write technical primer.");
      }
    } finally {
      setIsGenerating(false);
    }
  };

  if (hidden) {
    return null;
  }

  if (loading) {
    return (
      <div className="py-2">
        <p className="font-mono text-xs text-ink-secondary">
          Checking for task primer...
        </p>
      </div>
    );
  }

  return (
    <section className="space-y-3">
      {actionError && (
        <div className="p-3 rounded bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
          {actionError}
        </div>
      )}

      {article ? (
        <div className="border border-border-subtle rounded-lg p-5 sm:p-6 bg-canvas-card space-y-4">
          <div className="space-y-1.5">
            <span className="font-mono text-[11px] uppercase tracking-wider text-ink-secondary block">
              READ FIRST · {article.reading_minutes} MIN
            </span>
            <h3 className="font-serif text-xl sm:text-2xl font-normal text-ink tracking-tight leading-snug">
              {article.title}
            </h3>
          </div>

          {!expanded ? (
            <div className="space-y-3">
              <div className="prose-minimal text-ink-muted text-sm line-clamp-3">
                <ReactMarkdown>{article.body_md}</ReactMarkdown>
              </div>
              <button
                type="button"
                onClick={() => setExpanded(true)}
                className="text-xs text-ink font-medium underline underline-offset-4 hover:opacity-80 cursor-pointer"
              >
                Read
              </button>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="prose-minimal text-ink-muted text-sm space-y-3">
                <ReactMarkdown>{article.body_md}</ReactMarkdown>
              </div>

              <button
                type="button"
                onClick={() => setExpanded(false)}
                className="text-xs text-ink-secondary hover:text-ink cursor-pointer"
              >
                Show less
              </button>

              {article.sources && article.sources.length > 0 && (
                <div className="pt-4 border-t border-border-subtle space-y-2">
                  <span className="font-mono text-[11px] uppercase tracking-wider text-ink-secondary block">
                    Sources
                  </span>
                  <ul className="space-y-1.5 text-xs">
                    {article.sources.map((s, idx) => (
                      <li key={idx} className="flex flex-wrap items-baseline gap-2">
                        <a
                          href={safeHref(s.url)}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="text-ink hover:underline font-medium break-all"
                        >
                          {s.title || s.url} ↗
                        </a>
                        {s.verified && (
                          <span className="font-mono text-[10px] text-[#346538] dark:text-[#8CE99A] bg-[#EDF3EC] dark:bg-[rgba(52,101,56,0.22)] border border-[#DAE8D8] dark:border-[rgba(52,101,56,0.35)] px-1.5 py-0.2 rounded-full uppercase tracking-wider">
                            checked
                          </span>
                        )}
                        {s.why && (
                          <span className="text-ink-secondary text-[11px]">
                            — {s.why}
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </div>
      ) : (
        <div className="border border-border-subtle rounded-lg p-4 sm:p-5 bg-canvas-card flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="space-y-0.5">
            <span className="font-mono text-[11px] uppercase tracking-wider text-ink-secondary block">
              Read First
            </span>
            <p className="text-xs text-ink-secondary">
              Write a practical technical primer for this task before coding.
            </p>
          </div>
          <button
            type="button"
            onClick={handleWritePrimer}
            disabled={isGenerating}
            className="px-3.5 py-1.5 rounded border border-border-subtle bg-canvas hover:bg-canvas-card text-xs text-ink font-medium transition-colors disabled:opacity-40 cursor-pointer shrink-0 self-start sm:self-auto"
          >
            {isGenerating ? "Writing primer..." : "Write a primer for this task"}
          </button>
        </div>
      )}
    </section>
  );
}
