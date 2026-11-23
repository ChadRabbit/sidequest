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
