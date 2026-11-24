"use client";

import React, { useState, useEffect } from "react";
import { safeHref } from "@/lib/safeHref";
import { api, PostingSalary, CommunitySalary } from "@/lib/api";
import { Tag } from "./Tag";

export function formatCurrencyAmount(amount: number, currency = "USD"): string {
  const cur = currency.trim().toUpperCase() || "USD";
  const locale = cur === "INR" ? "en-IN" : "en-US";
  try {
    return new Intl.NumberFormat(locale, {
      style: "currency",
      currency: cur,
      notation: "compact",
      maximumFractionDigits: 1,
    }).format(amount);
  } catch {
    try {
      const num = new Intl.NumberFormat(locale, {
        notation: "compact",
        maximumFractionDigits: 1,
      }).format(amount);
      return `${cur} ${num}`;
    } catch {
      return `${cur} ${amount}`;
    }
  }
}

export function formatPayRange(
  low: number | null | undefined,
  high: number | null | undefined,
  currency = "USD"
): string {
  if (low != null && high != null && low !== high) {
    return `${formatCurrencyAmount(low, currency)}–${formatCurrencyAmount(high, currency)}`;
  }
  if (low != null) {
    return formatCurrencyAmount(low, currency);
  }
  if (high != null) {
    return formatCurrencyAmount(high, currency);
  }
  return "–";
}

export function PayRanges() {
  const [postings, setPostings] = useState<PostingSalary[]>([]);
  const [community, setCommunity] = useState<CommunitySalary[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;

    async function fetchData() {
      try {
        const [postingsRes, communityRes] = await Promise.allSettled([
          api.getPostingSalaries(),
          api.getCommunitySalaries(),
        ]);

        if (cancelled) return;

        if (postingsRes.status === "fulfilled" && Array.isArray(postingsRes.value)) {
          setPostings(postingsRes.value);
        } else {
          setPostings([]);
        }

        if (communityRes.status === "fulfilled" && Array.isArray(communityRes.value)) {
          setCommunity(communityRes.value);
        } else {
          setCommunity([]);
        }
      } catch {
        if (!cancelled) {
          setPostings([]);
          setCommunity([]);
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

  const hasPostings = postings.length > 0;
  const hasCommunity = community.length > 0;

  // Every section hides itself on 404/error/empty
  if (!hasPostings && !hasCommunity) {
    return null;
  }

  // Group postings by currency
  const groupedByCurrency: Record<string, PostingSalary[]> = {};
  for (const p of postings) {
    const cur = (p.currency || "USD").trim().toUpperCase();
    if (!groupedByCurrency[cur]) {
      groupedByCurrency[cur] = [];
    }
    groupedByCurrency[cur].push(p);
  }

  return (
    <section className="space-y-6 pt-6 border-t border-border-subtle">
      <div className="space-y-1">
        <h3 className="font-serif text-xl font-normal text-ink">
          Pay Ranges
        </h3>
        <p className="text-xs text-ink-secondary">
          Market compensation stated in postings and reported by community members.
        </p>
      </div>

      {/* Part 1: Stated in postings */}
      {hasPostings && (
        <div className="space-y-4">
          <span className="block font-mono text-[11px] uppercase tracking-wider text-ink-secondary">
            Stated in postings
          </span>

          <div className="space-y-4">
            {Object.entries(groupedByCurrency).map(([currency, items]) => (
              <div key={currency} className="space-y-2">
                <div className="flex items-center justify-between font-mono text-xs text-ink-secondary px-0.5">
                  <span className="font-medium text-ink uppercase">{currency}</span>
                  <span>
                    {items.length} {items.length === 1 ? "posting" : "postings"}
                  </span>
                </div>

                <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden">
                  {items.map((item, idx) => {
                    const href = safeHref(item.url);
                    return (
                      <div
                        key={idx}
                        className="p-3 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2 hover:bg-canvas/40 transition-colors"
                      >
                        <div className="flex items-center gap-2 flex-wrap min-w-0 flex-1">
                          <span className="font-medium text-ink break-words">
                            {item.company}
                          </span>
                          <span className="text-ink-secondary select-none">·</span>
                          {href ? (
                            <a
                              href={href}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="text-ink hover:underline break-words"
                            >
                              {item.title} ↗
                            </a>
                          ) : (
                            <span className="text-ink break-words">{item.title}</span>
                          )}
                          {item.seniority && (
                            <Tag
                              label={item.seniority}
                              variant="neutral"
                              className="text-[10px]"
                            />
                          )}
                          {item.location && (
                            <span className="font-mono text-[11px] text-ink-secondary">
                              · {item.location}
                            </span>
                          )}
                        </div>

                        <div className="shrink-0 self-start sm:self-auto font-mono text-xs text-ink font-medium">
                          {formatPayRange(item.low, item.high, item.currency)}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Part 2: Reported by people */}
      {hasCommunity && (
        <div className="space-y-2 pt-2">
          <span className="block font-mono text-[11px] uppercase tracking-wider text-ink-secondary">
            Reported by people
          </span>

          <div className="border border-border-subtle rounded-lg divide-y divide-border-subtle bg-canvas-card overflow-hidden">
            {community.map((item, idx) => {
              const roleMeta = [item.role, item.level, item.location]
                .filter(Boolean)
                .join(" · ");
              const medianRange = formatPayRange(
                item.median_low ?? item.median,
                item.median_high ?? item.median,
                item.currency
              );
              const sources = (item.urls || []).slice(0, 3);

              return (
                <div
                  key={idx}
                  className="p-3 text-xs space-y-1.5 hover:bg-canvas/40 transition-colors"
                >
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                    <div className="font-medium text-ink min-w-0 flex-1 break-words">
                      {roleMeta || "Role"}
                    </div>

                    <div className="flex items-center gap-2.5 shrink-0 self-start sm:self-auto">
                      <span className="font-mono text-xs text-ink font-medium">
                        {medianRange}
                      </span>
                      <span className="font-mono text-[11px] text-ink-secondary">
                        n={item.n}
                      </span>
                      {item.n < 5 && (
                        <Tag
                          label="thin data"
                          variant="neutral"
                          className="text-[10px]"
                        />
                      )}
                    </div>
                  </div>

                  {sources.length > 0 && (
                    <div className="flex items-center gap-2 flex-wrap font-mono text-[11px] text-ink-secondary">
                      <span>Sources:</span>
                      {sources.map((url, sIdx) => {
                        const sHref = safeHref(url);
                        return sHref ? (
                          <a
                            key={sIdx}
                            href={sHref}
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
              );
            })}
          </div>
        </div>
      )}

      {/* Footnote in secondary text */}
      <p className="text-[11px] text-ink-secondary leading-relaxed">
        Postings list base pay where the law requires it; community numbers are self-reported.
      </p>
    </section>
  );
}
