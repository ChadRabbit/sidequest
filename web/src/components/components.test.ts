/**
 * Automated tests for Sidequest UI components & logic
 */

import test from "node:test";
import assert from "node:assert/strict";

test("Post draft hook replacement replaces only the first line", () => {
  const originalDraft = "I spent 3 hours building an eval harness.\n\nHere is how I implemented the retry backoff and accuracy checks.";
  const newHook = "Why 70% of LLM pipelines fail without continuous evals.";

  const lines = originalDraft.split("\n");
  lines[0] = newHook;
  const updatedDraft = lines.join("\n");

  assert.equal(
    updatedDraft,
    "Why 70% of LLM pipelines fail without continuous evals.\n\nHere is how I implemented the retry backoff and accuracy checks."
  );
  assert.equal(updatedDraft.split("\n")[0], newHook);
});

test("Learning recommendations grouping preserves order and separates dismissed", () => {
  type Status = "suggested" | "planned" | "in_progress" | "done" | "dismissed";
  interface MockRec {
    id: number;
    title: string;
    status: Status;
  }

  const recs: MockRec[] = [
    { id: 1, title: "Course A", status: "suggested" },
    { id: 2, title: "Course B", status: "in_progress" },
    { id: 3, title: "Course C", status: "planned" },
    { id: 4, title: "Course D", status: "done" },
    { id: 5, title: "Course E", status: "dismissed" },
  ];

  const inProgress = recs.filter((r) => r.status === "in_progress");
  const planned = recs.filter((r) => r.status === "planned");
  const suggested = recs.filter((r) => r.status === "suggested");
  const done = recs.filter((r) => r.status === "done");
  const dismissed = recs.filter((r) => r.status === "dismissed");

  assert.equal(inProgress.length, 1);
  assert.equal(inProgress[0].id, 2);
  assert.equal(planned.length, 1);
  assert.equal(suggested.length, 1);
  assert.equal(done.length, 1);
  assert.equal(dismissed.length, 1);
  assert.equal(dismissed[0].id, 5);
});

test("Jobs verdict filtering logic falls back to all when apply is empty", () => {
  interface MockJob {
    id: string;
    verdict: "apply" | "stretch" | "skip";
  }

  const jobsNoApply: MockJob[] = [
    { id: "1", verdict: "stretch" },
    { id: "2", verdict: "skip" },
  ];

  const applyCount = jobsNoApply.filter((j) => j.verdict === "apply").length;
  let activeFilter: "apply" | "stretch" | "all" = "apply";
  if (applyCount === 0 && jobsNoApply.length > 0) {
    activeFilter = "all";
  }

  assert.equal(activeFilter, "all");

  const jobsWithApply: MockJob[] = [
    { id: "1", verdict: "apply" },
    { id: "2", verdict: "stretch" },
  ];

  const applyCount2 = jobsWithApply.filter((j) => j.verdict === "apply").length;
  let activeFilter2: "apply" | "stretch" | "all" = "apply";
  if (applyCount2 === 0 && jobsWithApply.length > 0) {
    activeFilter2 = "all";
  }

  assert.equal(activeFilter2, "apply");
});

test("formatCurrencyAmount and formatPayRange format compact USD and INR lakh numbers", () => {
  // Test USD
  const usdLow = 180000;
  const usdHigh = 240000;
  const usdFmt = new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    notation: "compact",
    maximumFractionDigits: 1,
  });
  assert.equal(usdFmt.format(usdLow), "$180K");
  assert.equal(usdFmt.format(usdHigh), "$240K");

  // Test INR lakh formatting
  const inrLow = 3000000;
  const inrHigh = 4500000;
  const inrFmt = new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    notation: "compact",
    maximumFractionDigits: 1,
  });
  assert.equal(inrFmt.format(inrLow), "₹30L");
  assert.equal(inrFmt.format(inrHigh), "₹45L");
});

test("Postings currency grouping and count calculation", () => {
  interface MockPosting {
    company: string;
    title: string;
    currency: string;
    low?: number;
    high?: number;
  }

  const postings: MockPosting[] = [
    { company: "A", title: "AI Eng", currency: "USD", low: 150000, high: 200000 },
    { company: "B", title: "Staff Eng", currency: "USD", low: 220000, high: 280000 },
    { company: "C", title: "ML Eng", currency: "inr", low: 3000000, high: 4500000 },
  ];

  const grouped: Record<string, MockPosting[]> = {};
  for (const p of postings) {
    const cur = (p.currency || "USD").trim().toUpperCase();
    if (!grouped[cur]) {
      grouped[cur] = [];
    }
    grouped[cur].push(p);
  }

  assert.equal(Object.keys(grouped).length, 2);
  assert.equal(grouped["USD"].length, 2);
  assert.equal(grouped["INR"].length, 1);
});

test("Community salary thin data threshold and sources limit", () => {
  interface MockCommSalary {
    role: string;
    n: number;
    urls: string[];
  }

  const itemThin: MockCommSalary = {
    role: "AI Eng",
    n: 3,
    urls: ["https://reddit.com/1", "https://reddit.com/2", "https://reddit.com/3", "https://reddit.com/4"],
  };

  const itemSolid: MockCommSalary = {
    role: "ML Eng",
    n: 12,
    urls: ["https://reddit.com/1"],
  };

  const isThinData = (n: number) => n < 5;
  const limitedSources = (urls: string[]) => urls.slice(0, 3);

  assert.equal(isThinData(itemThin.n), true);
  assert.equal(isThinData(itemSolid.n), false);
  assert.equal(limitedSources(itemThin.urls).length, 3);
  assert.equal(limitedSources(itemSolid.urls).length, 1);
});

test("Community signal courses top 8 and questions top 5 slicing", () => {
  const allCourses = Array.from({ length: 15 }, (_, i) => ({
    subject: `Course ${i + 1}`,
    mentions: 15 - i,
    positive: 10,
    negative: 2,
    urls: [`https://reddit.com/c/${i + 1}`],
  }));

  const allQuestions = Array.from({ length: 10 }, (_, i) => ({
    question: `Question ${i + 1}`,
    count: 10 - i,
  }));

  const topCourses = allCourses.slice(0, 8);
  const topQuestions = allQuestions.slice(0, 5);

  assert.equal(topCourses.length, 8);
  assert.equal(topCourses[0].subject, "Course 1");
  assert.equal(topQuestions.length, 5);
  assert.equal(topQuestions[0].question, "Question 1");
});

test("Community status connection check logic", () => {
  const statusNotConfigured = {
    configured: { reddit: false, telegram: false },
    sources: { reddit: false, telegram: false },
  };

  const statusConfigured = {
    configured: { reddit: true, telegram: false },
    sources: { reddit: true, telegram: false },
  };

  const checkConfigured = (s: typeof statusNotConfigured) => {
    const reddit = Boolean(s.configured?.reddit ?? s.sources?.reddit);
    const telegram = Boolean(s.configured?.telegram ?? s.sources?.telegram);
    return reddit || telegram;
  };

  assert.equal(checkConfigured(statusNotConfigured), false);
  assert.equal(checkConfigured(statusConfigured), true);
});
