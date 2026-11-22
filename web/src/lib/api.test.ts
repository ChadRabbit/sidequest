/**
 * Automated tests for Sidequest API client (web/src/lib/api.ts)
 */

import test from "node:test";
import assert from "node:assert/strict";
import { api, ApiError } from "./api.ts";
import type { AppState } from "./api.ts";

test("ApiError class correctly sets properties", () => {
  const err = new ApiError(404, "Task not found");
  assert.equal(err.status, 404);
  assert.equal(err.detail, "Task not found");
  assert.equal(err.message, "Task not found");
  assert.equal(err.name, "ApiError");
  assert.ok(err instanceof Error);
});

test("api.getState parses state correctly on 200 OK", async () => {
  const originalFetch = globalThis.fetch;
  try {
    const mockState: AppState = {
      onboarded: true,
      profile: {
        name: "Devansh",
        headline: "Systems Engineer",
        years_experience: 6,
        current_role: "Software Engineer",
        skills: ["Python", "Docker"],
        projects: ["Agent Orchestrator"],
      },
      goal: {
        target_role: "AI Engineer",
        hours_per_week: 8,
        deadline: "2027-06-01",
        notes: "",
      },
      questions: [],
      daily_note: {
        headline: "Optimize prompt evaluation pipeline",
        body_md: "Today, write the eval metrics check.",
        at: "2026-11-23T01:00:00Z",
      },
      pipeline: { running: false },
      active_task: {
        id: 1,
        title: "Build LLM Judge",
        kind: "project",
        gap_skill: "LLM Evals",
        why_now: "Addresses high-priority gap",
        hours: 6,
        brief_md: "## Goal\nImplement LLM judge",
        repo_name: "llm-judge",
        repo_path: "/tmp/llm-judge",
        url: null,
        done_checks: [
          {
            kind: "file_exists",
            target: "judge.py",
            description: "judge.py exists",
            passed: true,
            detail: "found",
          },
        ],
        status: "doing",
        created_at: "2026-11-23T00:00:00Z",
        started_at: "2026-11-23T00:30:00Z",
        verified_at: null,
      },
      tasks: [],
      gaps: [
        {
          skill: "LLM Evals",
          demand: 0.65,
          have: "exposure",
          priority: 1.3,
          why: "Requested in 65% of AI engineer postings",
        },
      ],
      skills: [
        {
          skill: "Python",
          level: "strong",
          evidence: "Built production backend services",
          source_ref: "onboarding",
          updated_at: "2026-11-23T00:00:00Z",
        },
      ],
      postings: 42,
      runs: [],
    };

    globalThis.fetch = async (input: RequestInfo | URL) => {
      const urlStr = String(input);
      assert.ok(urlStr.endsWith("/api/state"));
      return new Response(JSON.stringify(mockState), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    };

    const result = await api.getState();
    assert.equal(result.onboarded, true);
    assert.equal(result.profile?.name, "Devansh");
    assert.equal(result.active_task?.title, "Build LLM Judge");
    assert.equal(result.gaps[0].demand, 0.65);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("api methods handle FastAPI error responses", async () => {
  const originalFetch = globalThis.fetch;
  try {
    globalThis.fetch = async () => {
      return new Response(
        JSON.stringify({ detail: "resume text is empty; upload a PDF/text file or paste it" }),
        {
          status: 400,
          headers: { "Content-Type": "application/json" },
        }
      );
    };

    await assert.rejects(
      async () => {
        await api.uploadResumeText("");
      },
      (err: unknown) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.status, 400);
        assert.equal(err.detail, "resume text is empty; upload a PDF/text file or paste it");
        return true;
      }
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("api.startTask and verifyTask send correct endpoints and bodies", async () => {
  const originalFetch = globalThis.fetch;
  try {
    let lastUrl = "";
    let lastBody = "";

    globalThis.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
      lastUrl = String(input);
      lastBody = String(init?.body || "");
      if (lastUrl.includes("/start")) {
        return new Response(
          JSON.stringify({ id: 10, status: "doing", repo_path: "~/workplace/task10" }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      if (lastUrl.includes("/verify")) {
        return new Response(
          JSON.stringify({ passed: true, checks: [] }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      return new Response("{}", { status: 200 });
    };

    const task = await api.startTask(10, "~/workplace/task10");
    assert.ok(lastUrl.endsWith("/api/tasks/10/start"));
    assert.ok(lastBody.includes("~/workplace/task10"));
    assert.equal(task.id, 10);
    assert.equal(task.status, "doing");

    const verifyRes = await api.verifyTask(10, "https://sidequest.dev");
    assert.ok(lastUrl.endsWith("/api/tasks/10/verify"));
    assert.ok(lastBody.includes("https://sidequest.dev"));
    assert.equal(verifyRes.passed, true);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("api.sendChatMessage formats request and returns assistant reply", async () => {
  const originalFetch = globalThis.fetch;
  try {
    globalThis.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
      assert.ok(String(input).endsWith("/api/chat"));
      assert.equal(init?.method, "POST");
      const parsedBody = JSON.parse(String(init?.body));
      assert.equal(parsedBody.message, "Should I focus on docker or evals?");
      return new Response(
        JSON.stringify({ reply: "Focus on LLM evaluation first as it directly closes your gap." }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    };

    const res = await api.sendChatMessage("Should I focus on docker or evals?");
    assert.equal(res.reply, "Focus on LLM evaluation first as it directly closes your gap.");
  } finally {
    globalThis.fetch = originalFetch;
  }
});
