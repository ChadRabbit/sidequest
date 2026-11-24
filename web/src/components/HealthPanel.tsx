"use client";

import React, { useState, useEffect } from "react";
import {
  DoctorHealth,
  DoctorBug,
  CrawlHostStat,
  fetchDoctorHealth,
  fetchDoctorBugs,
  fetchCrawlStats,
} from "@/lib/api";

export interface HealthPanelProps {
  initialData?: {
    health?: DoctorHealth | null;
    bugs?: DoctorBug[] | null;
    crawlStats?: CrawlHostStat[] | null;
  };
}

const GREEN_TAG =
  "inline-flex items-center px-1.5 py-0.5 rounded text-[11px] font-mono border bg-emerald-500/10 text-emerald-800 border-emerald-500/20 dark:bg-[rgba(52,101,56,0.22)] dark:text-[#8CE99A] dark:border-[rgba(52,101,56,0.35)]";

const RED_TAG =
  "inline-flex items-center px-1.5 py-0.5 rounded text-[11px] font-mono border bg-rose-500/10 text-rose-800 border-rose-500/20 dark:bg-[rgba(159,47,45,0.22)] dark:text-[#FFA8A8] dark:border-[rgba(159,47,45,0.35)]";

const MUTED_TAG =
  "inline-flex items-center px-1.5 py-0.5 rounded text-[11px] font-mono border bg-[#F1F1EF] text-[#787774] border-[#E5E5E3] dark:bg-[#252525] dark:text-[#9B9A97] dark:border-[#333333]";

function formatBugTime(dateStr: string): string {
  if (!dateStr) return "";
  if (dateStr.length >= 16 && dateStr.includes("T")) {
    return dateStr.slice(0, 16).replace("T", " ");
  }
  return dateStr;
}

export function HealthPanel({ initialData }: HealthPanelProps) {
  const [data, setData] = useState<{
    health: DoctorHealth | null;
    bugs: DoctorBug[] | null;
    crawlStats: CrawlHostStat[] | null;
  } | null>(
    initialData
      ? {
          health: initialData.health ?? null,
          bugs: initialData.bugs ?? null,
          crawlStats: initialData.crawlStats ?? null,
        }
      : null
  );

  const [isLoading, setIsLoading] = useState(!initialData);

  useEffect(() => {
    if (initialData) return;
    let mounted = true;

    Promise.all([
      fetchDoctorHealth(),
      fetchDoctorBugs(),
      fetchCrawlStats(),
    ])
      .then(([health, bugs, crawlStats]) => {
        if (mounted) {
          setData({ health, bugs, crawlStats });
          setIsLoading(false);
        }
      })
      .catch(() => {
        if (mounted) {
          setData({ health: null, bugs: null, crawlStats: null });
          setIsLoading(false);
        }
      });

    return () => {
      mounted = false;
    };
  }, [initialData]);

  if (isLoading) return null;

  const health = initialData ? (initialData.health ?? null) : (data?.health ?? null);
  const bugs = initialData ? (initialData.bugs ?? null) : (data?.bugs ?? null);
  const crawlStats = initialData ? (initialData.crawlStats ?? null) : (data?.crawlStats ?? null);

  // If all three endpoints return null (e.g. all 404 or failed), render null cleanly
  if (health === null && bugs === null && crawlStats === null) {
    return null;
  }

  // Determine overall status
  const hasHealthIssue = Boolean(
    health &&
      (health.ok === false ||
        health.providers.some((p) => !p.ok) ||
        health.stages.some((s) => !s.ok) ||
        health.blocked_hosts.length > 0 ||
        health.stale_data.length > 0)
  );

  const hasBugIssue = Boolean(bugs && bugs.length > 0);

  const hasCrawlIssue = Boolean(
    crawlStats && crawlStats.some((s) => s.challenges > 0 || (s.errors !== undefined && s.errors > 0))
  );

  const isAttention = hasHealthIssue || hasBugIssue || hasCrawlIssue;

  return (
    <section className="space-y-2 pt-6 border-t border-border-subtle" aria-label="System health">
      {/* 1. Section Header: Quiet mono label with aggregate badge */}
      <div className="flex items-center justify-between">
        <span className="font-mono text-xs uppercase tracking-wider text-ink-secondary">
          System health
        </span>
        <span className={isAttention ? RED_TAG : GREEN_TAG}>
          {isAttention ? "attention" : "ok"}
        </span>
      </div>

      {/* Main card with subtle border and divide */}
      <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden text-xs font-mono">
        {/* 2. Doctor health (health !== null) */}
        {health !== null && (
          <>
            {/* providers */}
            <div className="p-3 flex flex-wrap items-center gap-2">
              <span className="text-ink-secondary w-20 shrink-0">providers</span>
              <div className="flex flex-wrap items-center gap-1.5 min-w-0 flex-1">
                {health.providers.length === 0 ? (
                  <span className={MUTED_TAG}>none</span>
                ) : (
                  health.providers.map((p) => (
                    <span
                      key={p.name}
                      className={p.ok ? GREEN_TAG : RED_TAG}
                      title={p.detail}
                    >
                      {p.name}
                    </span>
                  ))
                )}
              </div>
            </div>

            {/* stages */}
            <div className="p-3 flex flex-wrap items-center gap-2">
              <span className="text-ink-secondary w-20 shrink-0">stages</span>
              <div className="flex flex-wrap items-center gap-1.5 min-w-0 flex-1">
                {health.stages.length === 0 ? (
                  <span className={MUTED_TAG}>none</span>
                ) : (
                  health.stages.map((s) => (
                    <span
                      key={s.name}
                      className={s.ok ? GREEN_TAG : RED_TAG}
                      title={s.detail ?? s.status}
                    >
                      {s.name}
                    </span>
                  ))
                )}
              </div>
            </div>

            {/* blocked */}
            <div className="p-3 flex flex-wrap items-center gap-2">
              <span className="text-ink-secondary w-20 shrink-0">blocked</span>
              <div className="flex flex-wrap items-center gap-1.5 min-w-0 flex-1">
                {health.blocked_hosts.length === 0 ? (
                  <span className={GREEN_TAG}>0 hosts</span>
                ) : (
                  health.blocked_hosts.map((b) => (
                    <span
                      key={b.host}
                      className={RED_TAG}
                      title={b.blocked_until ? `until ${b.blocked_until}` : undefined}
                    >
                      {b.host}
                    </span>
                  ))
                )}
              </div>
            </div>

            {/* stale */}
            <div className="p-3 flex flex-wrap items-center gap-2">
              <span className="text-ink-secondary w-20 shrink-0">stale</span>
              <div className="flex flex-wrap items-center gap-1.5 min-w-0 flex-1">
                {health.stale_data.length === 0 ? (
                  <span className={GREEN_TAG}>fresh</span>
                ) : (
                  health.stale_data.map((item) => (
                    <span
                      key={item.name}
                      className={RED_TAG}
                      title={item.detail}
                    >
                      {item.name}
                    </span>
                  ))
                )}
              </div>
            </div>
          </>
        )}

        {/* 3. Open bugs (bugs !== null) */}
        {bugs !== null && (
          <>
            <div className="p-3 flex items-center justify-between">
              <span className="text-ink-secondary">bugs</span>
              <span className={bugs.length === 0 ? GREEN_TAG : RED_TAG}>
                {bugs.length === 0 ? "0 open" : `${bugs.length} open`}
              </span>
            </div>
            {bugs.map((bug) => (
              <div
                key={bug.id}
                className="px-3 py-2 flex items-center justify-between gap-2 min-w-0 bg-canvas/30 hover:bg-canvas/50 transition-colors"
              >
                <span
                  className="min-w-0 truncate text-ink font-mono text-xs"
                  title={bug.title}
                >
                  {bug.title}
                </span>
                <div className="shrink-0 flex items-center gap-2 font-mono text-[11px] text-ink-secondary">
                  <span className={RED_TAG}>×{bug.count}</span>
                  {bug.last_seen ? (
                    <span className="text-ink-secondary shrink-0">
                      {formatBugTime(bug.last_seen)}
                    </span>
                  ) : null}
                </div>
              </div>
            ))}
          </>
        )}

        {/* 4. Crawl stats (crawlStats !== null) */}
        {crawlStats !== null && (
          <>
            {crawlStats.length === 0 ? (
              <div className="p-3 flex items-center justify-between">
                <span className="text-ink-secondary">crawl stats</span>
                <span className={MUTED_TAG}>no crawl activity</span>
              </div>
            ) : (
              crawlStats.map((stat) => (
                <div
                  key={stat.host}
                  className="px-3 py-2 flex items-center justify-between gap-2 min-w-0 bg-canvas/30 hover:bg-canvas/50 transition-colors"
                >
                  <span
                    className="min-w-0 truncate text-ink font-mono text-xs"
                    title={stat.host}
                  >
                    {stat.host}
                  </span>
                  <div className="shrink-0 flex items-center gap-2 font-mono text-[11px] text-ink-secondary">
                    <span>{stat.requests} req</span>
                    <span>·</span>
                    <span>{stat.cache_hit_rate}% hit</span>
                    <span>·</span>
                    <span
                      className={stat.challenges === 0 ? GREEN_TAG : RED_TAG}
                    >
                      {stat.challenges} chal
                    </span>
                  </div>
                </div>
              ))
            )}
          </>
        )}
      </div>
    </section>
  );
}
