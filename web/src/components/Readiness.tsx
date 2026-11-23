"use client";

import React, { useState, useEffect, useCallback } from "react";
import { api, PrepReadiness } from "@/lib/api";
import { Tag } from "./Tag";

interface ReadinessProps {
  initialData?: PrepReadiness | null;
  refreshKey?: number;
}

export function Readiness({ initialData, refreshKey = 0 }: ReadinessProps) {
  const [data, setData] = useState<PrepReadiness | null>(initialData ?? null);
  const [loading, setLoading] = useState(initialData === undefined);
  const [hidden, setHidden] = useState(false);

  const loadReadiness = useCallback(async () => {
    try {
      setLoading(true);
      const res = await api.getPrepReadiness();
      if (!res) {
        setHidden(true);
        setData(null);
      } else {
        setData(res);
        setHidden(false);
      }
    } catch {
      setHidden(true);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (initialData !== undefined && refreshKey === 0) {
      setData(initialData);
      setHidden(initialData === null);
      setLoading(false);
      return;
    }
    loadReadiness();
  }, [initialData, refreshKey, loadReadiness]);

  if (hidden || loading || !data) {
    return null;
  }

  // Normalize score to 0..100
  const rawScore = Number(data.score) || 0;
  const clampedScore = Math.min(100, Math.max(0, rawScore));

  // Compute trend delta from trend array
  const trendPoints = Array.isArray(data.trend)
    ? data.trend.map((n) => Number(n) || 0)
    : [];
  const hasTrend = trendPoints.length >= 2;
  const trendDelta = hasTrend
    ? Math.round((trendPoints[trendPoints.length - 1] - trendPoints[0]) * 10) / 10
    : 0;

  const bySkill = Array.isArray(data.by_skill) ? data.by_skill : [];

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-border-subtle pb-2">
        <h2 className="font-serif text-xl font-normal text-ink">
          Role Readiness
        </h2>
        <span className="font-mono text-xs text-ink-secondary">
          {data.projected_date_80
            ? `target 80% by ${data.projected_date_80.slice(0, 10)}`
            : "target 80%"}
        </span>
      </div>

      <div className="border border-border-subtle rounded-lg p-5 bg-canvas-card space-y-5">
        {/* Top gauge summary row */}
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="space-y-1">
            <span className="block font-mono text-[11px] uppercase tracking-wider text-ink-secondary">
              Overall Readiness
            </span>
            <div className="flex items-baseline gap-3">
              <span className="font-serif text-4xl font-normal text-ink tracking-tight">
                {Math.round(clampedScore * 10) / 10}%
              </span>
              {hasTrend && (
                <span
                  className={`font-mono text-xs px-2 py-0.5 rounded-full border ${
                    trendDelta > 0
                      ? "bg-[#EDF3EC] text-[#346538] border-[#DAE8D8] dark:bg-[rgba(52,101,56,0.22)] dark:text-[#8CE99A] dark:border-[rgba(52,101,56,0.35)]"
                      : trendDelta < 0
                      ? "bg-[#FDEBEC] text-[#9F2F2D] border-[#FACFD2] dark:bg-[rgba(159,47,45,0.22)] dark:text-[#FFA8A8] dark:border-[rgba(159,47,45,0.35)]"
                      : "bg-[#F1F1EF] text-[#787774] border-[#E5E5E3] dark:bg-[#252525] dark:text-[#9B9A97] dark:border-[#333333]"
                  }`}
                >
                  {trendDelta > 0 ? `+${trendDelta}%` : `${trendDelta}%`}
                </span>
              )}
            </div>
          </div>

          {/* Mini sparkline bars for weekly trend history */}
          {trendPoints.length > 0 && (
            <div className="space-y-1 text-right">
              <span className="block font-mono text-[10px] uppercase tracking-wider text-ink-secondary">
                {trendPoints.length}w trend
              </span>
              <div
                className="flex items-end gap-1 h-7"
                aria-label="Readiness score history"
              >
                {trendPoints.map((pt, idx) => {
                  const pct = Math.min(100, Math.max(12, pt));
                  return (
                    <div
                      key={idx}
                      title={`Week ${idx + 1}: ${pt}%`}
                      style={{ height: `${Math.round((pct / 100) * 28)}px` }}
                      className={`w-2 rounded-xs transition-all ${
                        idx === trendPoints.length - 1
                          ? "bg-ink"
                          : "bg-border-subtle"
                      }`}
                    />
                  );
                })}
              </div>
            </div>
          )}
        </div>

        {/* Minimalist monochrome gauge bar with 80% target marker */}
        <div className="space-y-1.5">
          <div className="relative h-2.5 w-full rounded-full bg-border-subtle overflow-hidden">
            <div
              className="h-full bg-ink rounded-full transition-all duration-300"
              style={{ width: `${clampedScore}%` }}
            />
            <div
              title="80% Hireable Threshold"
              className="absolute top-0 bottom-0 w-0.5 bg-ink-secondary/60"
              style={{ left: "80%" }}
            />
          </div>
          <div className="flex items-center justify-between font-mono text-[10px] text-ink-secondary">
            <span>0%</span>
            <span>80% threshold</span>
            <span>100%</span>
          </div>
        </div>

        {/* Per-skill readiness breakdown */}
        {bySkill.length > 0 && (
          <div className="pt-3 border-t border-border-subtle space-y-3">
            <span className="block font-mono text-[11px] uppercase tracking-wider text-ink-secondary">
              Per-Skill Breakdown ({bySkill.length})
            </span>

            <div className="space-y-2.5">
              {bySkill.map((s) => {
                const levelScore = Number(s.level_score) || 0;
                const skillPct = Math.min(
                  100,
                  Math.max(0, Math.round((levelScore / 3) * 100))
                );
                const demandPct = Math.round((Number(s.demand) || 0) * 100);

                return (
                  <div key={s.skill} className="space-y-1">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <div className="flex items-center gap-2 min-w-0 flex-wrap">
                        <span className="font-medium text-ink break-words">
                          {s.skill}
                        </span>
                        <Tag
                          label={s.level}
                          variant={s.level}
                          className="text-[10px]"
                        />
                      </div>
                      <div className="flex items-center gap-2 font-mono text-[11px] text-ink-secondary shrink-0">
                        <span>{demandPct}% demand</span>
                        <span>·</span>
                        <span>+{s.contribution}%</span>
                      </div>
                    </div>

                    <div className="h-1.5 w-full rounded-full bg-border-subtle overflow-hidden">
                      <div
                        className="h-full bg-ink/80 rounded-full transition-all"
                        style={{ width: `${skillPct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
