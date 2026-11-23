"use client";
import { safeHref } from "@/lib/safeHref";

import React, { useState, useEffect, useCallback } from "react";
import ReactMarkdown from "react-markdown";
import {
  api,
  JobPosting,
  JobApplication,
  ApplicationKitRow,
  CommunityInterviewNote,
  ApiError,
} from "@/lib/api";
import { Tag } from "./Tag";
import { PayRanges } from "./PayRanges";

export function JobsView() {
  const [jobs, setJobs] = useState<JobPosting[]>([]);
  const [applications, setApplications] = useState<JobApplication[]>([]);
  const [loading, setLoading] = useState(true);
  const [hidden, setHidden] = useState(false);
  const [activeFilter, setActiveFilter] = useState<"apply" | "stretch" | "all">("apply");
  const [expandedId, setExpandedId] = useState<string | null>(null);

  // Application kit state
  const [kits, setKits] = useState<Record<string, ApplicationKitRow>>({});
  const [preparingKitId, setPreparingKitId] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  // Status update state
  const [statusUpdatingId, setStatusUpdatingId] = useState<string | null>(null);

  // Scoring state
  const [isScoring, setIsScoring] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  // Community interview notes cache & loading state (keyed by lowercase company)
  const [interviewNotes, setInterviewNotes] = useState<Record<string, CommunityInterviewNote[]>>({});
  const [fetchingInterviewCompanies, setFetchingInterviewCompanies] = useState<Record<string, boolean>>({});

  const loadData = useCallback(async () => {
    try {
      setLoading(true);
      const [fetchedJobs, fetchedApps] = await Promise.all([
        api.getJobs("all", 100),
        api.getApplications(),
      ]);
      setJobs(fetchedJobs || []);
      setApplications(fetchedApps || []);

      // If apply is empty, fall back to all
      const applyCount = (fetchedJobs || []).filter((j) => j.verdict === "apply").length;
      if (applyCount === 0 && (fetchedJobs || []).length > 0) {
        setActiveFilter("all");
      }

      setHidden(false);
    } catch {
      // If endpoint returns 404 or fails, hide silently
      setHidden(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // Lazily fetch community interview notes when a job row expands
  useEffect(() => {
    if (!expandedId) return;
    const job = jobs.find((j) => j.posting_id === expandedId);
    if (!job || !job.company) return;

    const companyKey = job.company.toLowerCase().trim();
    if (interviewNotes[companyKey] !== undefined || fetchingInterviewCompanies[companyKey]) {
      return;
    }

    setFetchingInterviewCompanies((prev) => ({ ...prev, [companyKey]: true }));
    api
      .getCommunityInterviews(job.company)
      .then((res) => {
        setInterviewNotes((prev) => ({
          ...prev,
          [companyKey]: Array.isArray(res) ? res : [],
        }));
      })
      .catch(() => {
        setInterviewNotes((prev) => ({ ...prev, [companyKey]: [] }));
      })
      .finally(() => {
        setFetchingInterviewCompanies((prev) => ({ ...prev, [companyKey]: false }));
      });
  }, [expandedId, jobs, interviewNotes, fetchingInterviewCompanies]);

  const handleScoreJobs = async () => {
    setActionError(null);
    setIsScoring(true);
    try {
      await api.scoreJobs();
      await loadData();
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to score jobs.");
      }
    } finally {
      setIsScoring(false);
    }
  };

  const handlePrepareKit = async (postingId: string) => {
    setActionError(null);
    setPreparingKitId(postingId);
    try {
      const kit = await api.prepareKit(postingId);
      setKits((prev) => ({ ...prev, [postingId]: kit }));
      // Also update application status on job
      setJobs((prev) =>
        prev.map((j) =>
          j.posting_id === postingId
            ? { ...j, application_status: kit.status }
            : j
        )
      );
      // Reload applications list
      const apps = await api.getApplications();
      setApplications(apps || []);
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to prepare application kit.");
      }
    } finally {
      setPreparingKitId(null);
    }
  };

  const handleStatusChange = async (postingId: string, status: string) => {
    setActionError(null);
    setStatusUpdatingId(postingId);
    try {
      const updated = await api.setApplicationStatus(postingId, status);
      setJobs((prev) =>
        prev.map((j) =>
          j.posting_id === postingId
            ? { ...j, application_status: updated.status }
            : j
        )
      );
      const apps = await api.getApplications();
      setApplications(apps || []);
    } catch (err) {
      if (err instanceof ApiError) {
        setActionError(err.detail);
      } else {
        setActionError("Failed to update application status.");
      }
    } finally {
      setStatusUpdatingId(null);
    }
  };

  const copyToClipboard = (key: string, text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => {
      setCopiedKey(null);
    }, 2000);
  };

  if (hidden) {
    return null;
  }

  if (loading) {
    return (
      <div className="py-8">
        <p className="font-mono text-xs text-ink-secondary">
          Loading matched jobs...
        </p>
      </div>
    );
  }

  // Filter jobs
  const filteredJobs = jobs.filter((j) => {
    if (activeFilter === "apply") return j.verdict === "apply";
    if (activeFilter === "stretch") return j.verdict === "stretch";
    return true;
  });

  const applyCount = jobs.filter((j) => j.verdict === "apply").length;
  const stretchCount = jobs.filter((j) => j.verdict === "stretch").length;

  return (
    <div className="tab-fade space-y-10">
      {/* Header & Intro line */}
      <section className="space-y-2">
        <h2 className="font-serif text-2xl font-normal text-ink tracking-tight">
          Jobs
        </h2>
        <p className="text-sm text-ink-secondary">
          Matched from public job boards and your career-site scraper. Sidequest never applies for you.
        </p>
      </section>

      {actionError && (
        <div className="p-3 rounded bg-[#FDEBEC] dark:bg-[rgba(159,47,45,0.22)] border border-[#FACFD2] dark:border-[rgba(159,47,45,0.35)] text-xs text-[#9F2F2D] dark:text-[#FFA8A8]">
          {actionError}
        </div>
      )}

      {/* Filter pills & Score new jobs */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-border-subtle pb-3">
        <div className="flex items-center gap-2">
          {(
            [
              { key: "apply", label: `Apply (${applyCount})` },
              { key: "stretch", label: `Stretch (${stretchCount})` },
              { key: "all", label: `All (${jobs.length})` },
            ] as const
          ).map((opt) => (
            <button
              key={opt.key}
              type="button"
              onClick={() => setActiveFilter(opt.key)}
              className={`px-3 py-1 rounded-full text-xs font-mono transition-colors cursor-pointer ${
                activeFilter === opt.key
                  ? "bg-ink text-canvas font-medium"
                  : "bg-canvas-card border border-border-subtle text-ink-secondary hover:text-ink"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <button
          type="button"
          onClick={handleScoreJobs}
          disabled={isScoring}
          className="text-xs text-ink-secondary hover:text-ink transition-colors cursor-pointer disabled:opacity-40 self-start sm:self-auto"
        >
          {isScoring ? "Scoring jobs..." : "Score new jobs"}
        </button>
      </div>

      {/* Job rows */}
      <section className="space-y-4">
        {filteredJobs.length === 0 ? (
          <p className="text-xs text-ink-secondary italic py-2">
            No jobs found for this filter.
          </p>
        ) : (
          <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden">
            {filteredJobs.map((job) => {
              const isExpanded = expandedId === job.posting_id;
              const kit = kits[job.posting_id];
              const isKitPreparing = preparingKitId === job.posting_id;
              const isUpdatingStatus = statusUpdatingId === job.posting_id;

              return (
                <div key={job.posting_id} className="transition-colors hover:bg-canvas/30">
                  {/* Clickable Row Header */}
                  <div
                    onClick={() =>
                      setExpandedId(isExpanded ? null : job.posting_id)
                    }
                    className="p-4 cursor-pointer focus:outline-none"
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setExpandedId(isExpanded ? null : job.posting_id);
                      }
                    }}
                    aria-expanded={isExpanded}
                  >
                    <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2">
                      <div className="space-y-1 min-w-0 flex-1">
                        <h3 className="font-serif text-lg font-normal text-ink leading-snug">
                          {job.title}
                        </h3>
                        <p className="font-mono text-xs text-ink-secondary">
                          {job.company} {job.location ? `· ${job.location}` : ""}
                        </p>
                      </div>

                      <div className="flex items-center gap-2 shrink-0 self-start sm:self-auto">
                        <span className="font-mono text-xs text-ink-secondary">
                          {Math.round(job.fit * 100)}% fit
                        </span>
                        <Tag label={job.verdict} variant={job.verdict} />
                        {job.application_status && (
                          <Tag
                            label={job.application_status}
                            variant={job.application_status}
                          />
                        )}
                        <span className="text-ink-secondary text-xs pl-1">
                          {isExpanded ? "−" : "+"}
                        </span>
                      </div>
                    </div>
                  </div>

                  {/* Expanded Content */}
                  {isExpanded && (
                    <div className="px-4 pb-4 pt-1 border-t border-border-subtle/60 bg-canvas/40 space-y-4 text-xs">
                      {/* Reasons */}
                      {job.reasons && job.reasons.length > 0 && (
                        <div className="space-y-1">
                          <span className="font-mono text-[11px] uppercase tracking-wider text-ink-secondary block">
                            Why it matches
                          </span>
                          <ul className="list-disc list-inside space-y-0.5 text-ink-muted">
                            {job.reasons.map((r, i) => (
                              <li key={i}>{r}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {/* Missing skills */}
                      {job.missing && job.missing.length > 0 && (
                        <div className="space-y-1.5">
                          <span className="font-mono text-[11px] uppercase tracking-wider text-ink-secondary block">
                            Missing:
                          </span>
                          <div className="flex flex-wrap gap-1.5">
                            {job.missing.map((m, i) => (
                              <Tag
                                key={i}
                                label={m}
                                variant="failed"
                                className="text-[10px]"
                              />
                            ))}
                          </div>
                        </div>
                      )}

                      {/* Actions toolbar */}
                      <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-border-subtle">
                        <div className="flex flex-wrap items-center gap-3">
                          <a
                            href={safeHref(job.url)}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-ink underline hover:opacity-80 font-medium inline-flex items-center gap-1"
                          >
                            Open listing ↗
                          </a>

                          <span className="text-border-subtle select-none">·</span>

                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              handlePrepareKit(job.posting_id);
                            }}
                            disabled={isKitPreparing}
                            className="px-3 py-1 rounded border border-border-subtle bg-canvas-card hover:bg-canvas text-ink text-xs font-medium transition-colors disabled:opacity-40 cursor-pointer"
                          >
                            {isKitPreparing
                              ? "Preparing kit..."
                              : kit
                              ? "Re-prepare kit"
                              : "Prepare application kit"}
                          </button>
                        </div>

                        {/* Status Select */}
                        <div className="flex items-center gap-2">
                          <label
                            htmlFor={`status-select-${job.posting_id}`}
                            className="font-mono text-[11px] text-ink-secondary"
                          >
                            Status:
                          </label>
                          <select
                            id={`status-select-${job.posting_id}`}
                            aria-label="Application status"
                            value={job.application_status || ""}
                            onChange={(e) => {
                              const val = e.target.value;
                              if (val) {
                                handleStatusChange(job.posting_id, val);
                              }
                            }}
                            disabled={isUpdatingStatus}
                            className="px-2 py-1 rounded border border-border-subtle bg-canvas-card text-ink text-xs font-mono focus:outline-none focus-visible:ring-1 focus-visible:ring-ink"
                          >
                            <option value="">Set status...</option>
                            <option value="saved">Saved</option>
                            <option value="preparing">Preparing</option>
                            <option value="applied">Applied</option>
                            <option value="interview">Interview</option>
                            <option value="offer">Offer</option>
                            <option value="rejected">Rejected</option>
                            <option value="withdrawn">Withdrawn</option>
                          </select>
                        </div>
                      </div>

                      {/* Community Interview Notes */}
                      {(() => {
                        const companyKey = (job.company || "").toLowerCase().trim();
                        const notes = interviewNotes[companyKey] || [];
                        if (notes.length === 0) return null;

                        return (
                          <div className="space-y-2 pt-3 border-t border-border-subtle">
                            <span className="font-mono text-[11px] uppercase tracking-wider text-ink-secondary block">
                              Interview notes from the community
                            </span>
                            <div className="space-y-2">
                              {notes.slice(0, 3).map((note, nIdx) => {
                                const noteHref = safeHref(note.url);
                                const sentimentVariant =
                                  (note.sentiment || "").toLowerCase() === "positive"
                                    ? "verified"
                                    : (note.sentiment || "").toLowerCase() === "negative"
                                    ? "failed"
                                    : "neutral";

                                return (
                                  <div
                                    key={note.id || nIdx}
                                    className="p-3 rounded border border-border-subtle bg-canvas-card space-y-1.5"
                                  >
                                    <div className="flex items-start justify-between gap-2">
                                      <p className="text-xs text-ink leading-relaxed flex-1 break-words">
                                        {note.detail || note.subject || "Interview experience reported"}
                                      </p>
                                      {note.sentiment && (
                                        <Tag
                                          label={note.sentiment}
                                          variant={sentimentVariant}
                                          className="text-[10px] shrink-0"
                                        />
                                      )}
                                    </div>
                                    {noteHref && (
                                      <div className="pt-0.5">
                                        <a
                                          href={noteHref}
                                          target="_blank"
                                          rel="noopener noreferrer"
                                          className="text-[11px] font-mono text-ink-secondary hover:text-ink underline inline-flex items-center gap-1"
                                        >
                                          Source ↗
                                        </a>
                                      </div>
                                    )}
                                  </div>
                                );
                              })}
                            </div>
                          </div>
                        );
                      })()}

                      {/* Prepared Application Kit blocks */}
                      {kit && (
                        <div className="space-y-4 pt-3 border-t border-border-subtle">
                          <span className="font-mono text-[11px] uppercase tracking-wider text-ink-secondary block">
                            Application Kit
                          </span>

                          {/* Block 1: Resume bullets */}
                          {kit.resume_bullets_md && (
                            <div className="p-3 rounded border border-border-subtle bg-canvas-card space-y-2">
                              <div className="flex items-center justify-between">
                                <span className="font-mono text-[11px] text-ink-secondary uppercase">
                                  Resume Bullets
                                </span>
                                <button
                                  type="button"
                                  onClick={() =>
                                    copyToClipboard(
                                      `${job.posting_id}-resume`,
                                      kit.resume_bullets_md || ""
                                    )
                                  }
                                  className="text-[11px] font-mono text-ink-secondary hover:text-ink cursor-pointer"
                                >
                                  {copiedKey === `${job.posting_id}-resume`
                                    ? "Copied!"
                                    : "Copy"}
                                </button>
                              </div>
                              <div className="prose-minimal text-xs text-ink-muted">
                                <ReactMarkdown>{kit.resume_bullets_md}</ReactMarkdown>
                              </div>
                            </div>
                          )}

                          {/* Block 2: Cover note */}
                          {kit.cover_note_md && (
                            <div className="p-3 rounded border border-border-subtle bg-canvas-card space-y-2">
                              <div className="flex items-center justify-between">
                                <span className="font-mono text-[11px] text-ink-secondary uppercase">
                                  Cover Note
                                </span>
                                <button
                                  type="button"
                                  onClick={() =>
                                    copyToClipboard(
                                      `${job.posting_id}-cover`,
                                      kit.cover_note_md || ""
                                    )
                                  }
                                  className="text-[11px] font-mono text-ink-secondary hover:text-ink cursor-pointer"
                                >
                                  {copiedKey === `${job.posting_id}-cover`
                                    ? "Copied!"
                                    : "Copy"}
                                </button>
                              </div>
                              <div className="prose-minimal text-xs text-ink-muted">
                                <ReactMarkdown>{kit.cover_note_md}</ReactMarkdown>
                              </div>
                            </div>
                          )}

                          {/* Block 3: Talking points */}
                          {kit.talking_points_md && (
                            <div className="p-3 rounded border border-border-subtle bg-canvas-card space-y-2">
                              <div className="flex items-center justify-between">
                                <span className="font-mono text-[11px] text-ink-secondary uppercase">
                                  Talking Points
                                </span>
                                <button
                                  type="button"
                                  onClick={() =>
                                    copyToClipboard(
                                      `${job.posting_id}-talking`,
                                      kit.talking_points_md || ""
                                    )
                                  }
                                  className="text-[11px] font-mono text-ink-secondary hover:text-ink cursor-pointer"
                                >
                                  {copiedKey === `${job.posting_id}-talking`
                                    ? "Copied!"
                                    : "Copy"}
                                </button>
                              </div>
                              <div className="prose-minimal text-xs text-ink-muted">
                                <ReactMarkdown>{kit.talking_points_md}</ReactMarkdown>
                              </div>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Pay ranges: Stated in postings & Reported by people */}
      <PayRanges />

      {/* Section: Your applications */}
      {applications.length > 0 && (
        <section className="space-y-4 pt-6 border-t border-border-subtle">
          <div className="flex items-baseline justify-between">
            <h3 className="font-serif text-xl font-normal text-ink">
              Your applications
            </h3>
            <span className="font-mono text-xs text-ink-secondary">
              {applications.length} tracked
            </span>
          </div>

          <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden">
            {applications.map((app) => (
              <div
                key={app.id || app.posting_id}
                className="p-3 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2 hover:bg-canvas/50 transition-colors"
              >
                <div className="flex items-center gap-2 min-w-0 flex-wrap">
                  {app.url ? (
                    <a
                      href={safeHref(app.url)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="font-medium text-ink hover:underline break-words"
                    >
                      {app.title || app.posting_id} ↗
                    </a>
                  ) : (
                    <span className="font-medium text-ink break-words">
                      {app.title || app.posting_id}
                    </span>
                  )}
                  {app.company && (
                    <span className="text-ink-secondary font-mono text-[11px]">
                      {app.company}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-3 shrink-0">
                  <Tag label={app.status} variant={app.status} className="text-[10px]" />
                  <span className="font-mono text-[11px] text-ink-secondary">
                    {(app.applied_at || app.updated_at || app.created_at || "").slice(0, 10)}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
