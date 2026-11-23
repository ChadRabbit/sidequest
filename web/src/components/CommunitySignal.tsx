"use client";

import React, { useState, useEffect } from "react";
import { safeHref } from "@/lib/safeHref";
import {
  api,
  CommunityStatus,
  CommunityCourse,
  CommunityQuestion,
} from "@/lib/api";

export function CommunitySignal() {
  const [status, setStatus] = useState<CommunityStatus | null>(null);
  const [courses, setCourses] = useState<CommunityCourse[]>([]);
  const [questions, setQuestions] = useState<CommunityQuestion[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;

    async function fetchData() {
      try {
        const [statusRes, coursesRes, questionsRes] = await Promise.allSettled([
          api.getCommunityStatus(),
          api.getCommunityCourses(),
          api.getCommunityQuestions(),
        ]);

        if (cancelled) return;

        if (statusRes.status === "fulfilled" && statusRes.value) {
          setStatus(statusRes.value);
        } else {
          setStatus(null);
        }

        if (coursesRes.status === "fulfilled" && Array.isArray(coursesRes.value)) {
          setCourses(coursesRes.value);
        } else {
          setCourses([]);
        }

        if (questionsRes.status === "fulfilled" && Array.isArray(questionsRes.value)) {
          setQuestions(questionsRes.value);
        } else {
          setQuestions([]);
        }
      } catch {
        if (!cancelled) {
          setStatus(null);
          setCourses([]);
          setQuestions([]);
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    fetchData();

    return () => {
      cancelled = true;
    };
  }, []);

  if (loading) {
    return null;
  }

  // Check if community sources are configured
  const redditConfigured = Boolean(
    status?.configured?.reddit ?? status?.sources?.reddit
  );
  const telegramConfigured = Boolean(
    status?.configured?.telegram ?? status?.sources?.telegram
  );
  const sourcesConfigured = redditConfigured || telegramConfigured;

  const hasCourses = courses.length > 0;
  const hasQuestions = questions.length > 0;
  const hasData = hasCourses || hasQuestions;

  // If status endpoint succeeded and says sources aren't configured, and we have no data:
  // show one quiet line: "Reddit/Telegram not connected yet. See README → Community."
  if (status && !sourcesConfigured && !hasData) {
    return (
      <section className="space-y-3 pt-6 border-t border-border-subtle">
        <h3 className="font-serif text-xl font-normal text-ink">
          What practitioners say
        </h3>
        <p className="text-xs text-ink-secondary font-mono">
          Reddit/Telegram not connected yet. See README → Community.
        </p>
      </section>
    );
  }

  // Every section hides itself on 404/error/empty
  if (!hasData) {
    return null;
  }

  const topCourses = courses.slice(0, 8);
  const topQuestions = questions.slice(0, 5);

  return (
    <section className="space-y-6 pt-6 border-t border-border-subtle">
      {/* Section Header */}
      <div className="space-y-1">
        <div className="flex flex-col sm:flex-row sm:items-baseline justify-between gap-1">
          <h3 className="font-serif text-xl font-normal text-ink">
            What practitioners say
          </h3>
          {/* Status info: render loose keys/values as small mono lines */}
          {status && (
            <div className="font-mono text-[10px] text-ink-secondary flex items-center gap-2 flex-wrap">
              <span>reddit: {redditConfigured ? "connected" : "not connected"}</span>
              <span>·</span>
              <span>telegram: {telegramConfigured ? "connected" : "not connected"}</span>
              {status.counts?.facts != null && (
                <>
                  <span>·</span>
                  <span>{status.counts.facts} facts</span>
                </>
              )}
            </div>
          )}
        </div>
        <p className="text-xs text-ink-secondary">
          Courses, certifications, and questions surfaced from community discussions.
        </p>
      </div>

      {/* Courses / Certifications */}
      {topCourses.length > 0 && (
        <div className="space-y-2">
          <span className="block font-mono text-[11px] uppercase tracking-wider text-ink-secondary">
            Top Courses & Certifications
          </span>

          <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden">
            {topCourses.map((c, idx) => {
              const sources = (c.urls || []).slice(0, 2);

              return (
                <div
                  key={idx}
                  className="p-3 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2 hover:bg-canvas/40 transition-colors"
                >
                  <div className="space-y-1 min-w-0 flex-1">
                    <div className="font-medium text-ink break-words">
                      {c.subject}
                    </div>

                    {sources.length > 0 && (
                      <div className="flex items-center gap-2 flex-wrap font-mono text-[11px] text-ink-secondary">
                        <span>Sources:</span>
                        {sources.map((url, sIdx) => {
                          const href = safeHref(url);
                          return href ? (
                            <a
                              key={sIdx}
                              href={href}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="hover:underline text-ink hover:opacity-80"
                            >
                              [{sIdx + 1}] ↗
                            </a>
                          ) : (
                            <span key={sIdx}>[{sIdx + 1}]</span>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  <div className="flex items-center gap-2.5 shrink-0 self-start sm:self-auto">
                    {/* +P / -N in mono (green/red pastel tags) */}
                    <div className="flex items-center gap-1 font-mono text-[10px]">
                      <span className="px-1.5 py-0.5 rounded-full border bg-[#EDF3EC] text-[#346538] border-[#DAE8D8] dark:bg-[rgba(52,101,56,0.22)] dark:text-[#8CE99A] dark:border-[rgba(52,101,56,0.35)]">
                        +{c.positive}
                      </span>
                      <span className="px-1.5 py-0.5 rounded-full border bg-[#FDEBEC] text-[#9F2F2D] border-[#FACFD2] dark:bg-[rgba(159,47,45,0.22)] dark:text-[#FFA8A8] dark:border-[rgba(159,47,45,0.35)]">
                        −{c.negative}
                      </span>
                    </div>

                    <span className="font-mono text-[11px] text-ink-secondary">
                      {c.mentions} {c.mentions === 1 ? "mention" : "mentions"}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Questions people keep asking */}
      {topQuestions.length > 0 && (
        <div className="space-y-2 pt-2">
          <span className="block font-mono text-[11px] uppercase tracking-wider text-ink-secondary">
            Questions people keep asking
          </span>

          <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden">
            {topQuestions.map((q, idx) => {
              const sources = (q.urls || []).slice(0, 2);

              return (
                <div
                  key={idx}
                  className="p-3 text-xs flex flex-col sm:flex-row sm:items-start justify-between gap-2 hover:bg-canvas/40 transition-colors"
                >
                  <div className="space-y-1 min-w-0 flex-1">
                    <p className="text-ink leading-relaxed break-words font-medium">
                      {q.question}
                    </p>

                    {sources.length > 0 && (
                      <div className="flex items-center gap-2 flex-wrap font-mono text-[11px] text-ink-secondary">
                        <span>Sources:</span>
                        {sources.map((url, sIdx) => {
                          const href = safeHref(url);
                          return href ? (
                            <a
                              key={sIdx}
                              href={href}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="hover:underline text-ink hover:opacity-80"
                            >
                              [{sIdx + 1}] ↗
                            </a>
                          ) : (
                            <span key={sIdx}>[{sIdx + 1}]</span>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  <span className="font-mono text-xs text-ink-secondary shrink-0 self-start sm:self-auto">
                    {q.count} {q.count === 1 ? "time" : "times"}
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}
