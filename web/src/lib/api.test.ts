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

// ==================== v0.2 New Endpoints Tests ====================

test("api articles: getArticles and writePrimerForTask", async () => {
  const originalFetch = globalThis.fetch;
  try {
    let calledUrl = "";
    let calledMethod = "";

    globalThis.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
      calledUrl = String(input);
      calledMethod = init?.method || "GET";

      if (calledUrl.includes("/api/articles?task_id=42")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              task_id: 42,
              title: "Primer on LLM Evals",
              reading_minutes: 8,
              body_md: "## Overview\nEvaluation metrics.",
              sources: [{ title: "Docs", url: "https://evals.dev", why: "Canonical", verified: true }],
              created_at: "2026-11-23T01:00:00Z",
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      if (calledUrl.includes("/api/articles/task/42")) {
        return new Response(
          JSON.stringify({
            id: 2,
            task_id: 42,
            title: "Generated Primer",
            reading_minutes: 10,
            body_md: "## Steps",
            sources: [],
            created_at: "2026-11-23T01:05:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      return new Response("[]", { status: 200 });
    };

    const list = await api.getArticles(42);
    assert.ok(calledUrl.endsWith("/api/articles?task_id=42"));
    assert.equal(list.length, 1);
    assert.equal(list[0].title, "Primer on LLM Evals");
    assert.equal(list[0].sources[0].verified, true);

    const generated = await api.writePrimerForTask(42);
    assert.ok(calledUrl.endsWith("/api/articles/task/42"));
    assert.equal(calledMethod, "POST");
    assert.equal(generated.title, "Generated Primer");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("api jobs: getJobs, scoreJobs, prepareKit, setApplicationStatus, getApplications", async () => {
  const originalFetch = globalThis.fetch;
  try {
    const complexPostingId = "acme/ai-eng#42?src=board";
    let lastUrl = "";
    let lastMethod = "";
    let lastBody = "";

    globalThis.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
      lastUrl = String(input);
      lastMethod = init?.method || "GET";
      lastBody = String(init?.body || "");

      if (lastUrl.includes("/api/jobs/score")) {
        return new Response(JSON.stringify({ scored: 12 }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      if (lastUrl.includes("/api/jobs/applications")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              posting_id: "job-1",
              title: "Senior AI Engineer",
              company: "Acme AI",
              status: "applied",
              applied_at: "2026-11-23T01:00:00Z",
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      if (lastUrl.includes("/kit")) {
        // Verify encodeURIComponent was applied
        assert.ok(lastUrl.includes(encodeURIComponent(complexPostingId)));
        return new Response(
          JSON.stringify({
            posting_id: complexPostingId,
            status: "preparing",
            resume_bullets_md: "- Bullet 1",
            cover_note_md: "Note",
            talking_points_md: "- Point 1",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      if (lastUrl.includes("/application")) {
        assert.ok(lastUrl.includes(encodeURIComponent(complexPostingId)));
        return new Response(
          JSON.stringify({
            posting_id: complexPostingId,
            status: "applied",
            notes: "Direct contact",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      if (lastUrl.includes("/api/jobs")) {
        return new Response(
          JSON.stringify([
            {
              posting_id: "p1",
              board: "hn",
              company: "Anthropic",
              title: "Member of Technical Staff",
              url: "https://anthropic.com",
              location: "SF / Remote",
              fit: 0.85,
              verdict: "apply",
              reasons: ["Strong Python"],
              missing: ["Evals"],
              scored_at: "2026-11-23",
              application_status: null,
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      return new Response("{}", { status: 200 });
    };

    // 1. getJobs
    const jobs = await api.getJobs("apply", 25);
    assert.ok(lastUrl.includes("verdict=apply"));
    assert.ok(lastUrl.includes("limit=25"));
    assert.equal(jobs.length, 1);
    assert.equal(jobs[0].company, "Anthropic");

    // 2. scoreJobs
    const scoreRes = await api.scoreJobs();
    assert.equal(scoreRes.scored, 12);
    assert.equal(lastMethod, "POST");

    // 3. prepareKit with URL encoding
    const kit = await api.prepareKit(complexPostingId);
    assert.equal(kit.posting_id, complexPostingId);
    assert.equal(kit.status, "preparing");

    // 4. setApplicationStatus
    const statusRes = await api.setApplicationStatus(complexPostingId, "applied", "Direct contact");
    assert.equal(lastMethod, "PATCH");
    assert.ok(lastBody.includes('"applied"'));
    assert.equal(statusRes.status, "applied");

    // 5. getApplications
    const apps = await api.getApplications();
    assert.equal(apps.length, 1);
    assert.equal(apps[0].company, "Acme AI");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("api learning: getLearning, updateLearningStatus, refreshLearning", async () => {
  const originalFetch = globalThis.fetch;
  try {
    let lastUrl = "";
    let lastMethod = "";
    let lastBody = "";

    globalThis.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
      lastUrl = String(input);
      lastMethod = init?.method || "GET";
      lastBody = String(init?.body || "");

      if (lastUrl.includes("/refresh")) {
        return new Response(
          JSON.stringify({ summary: "Refreshed summary", recs: [] }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      if (lastMethod === "PATCH") {
        return new Response(
          JSON.stringify({
            id: 99,
            kind: "course",
            title: "DeepLearning.AI Evals",
            provider: "Coursera",
            url: "https://coursera.org",
            url_verified: 1,
            cost: "Free",
            hours: 4,
            impact: 0.8,
            why: "Directly addresses eval gap",
            gap_skill: "evals",
            status: "in_progress",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      return new Response(
        JSON.stringify({
          summary: "Focus on LLM Evals and production RAG.",
          recs: [
            {
              id: 99,
              kind: "course",
              title: "DeepLearning.AI Evals",
              provider: "Coursera",
              url: "https://coursera.org",
              url_verified: 1,
              cost: "Free",
              hours: 4,
              impact: 0.8,
              why: "Directly addresses eval gap",
              gap_skill: "evals",
              status: "suggested",
            },
          ],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    };

    const learning = await api.getLearning();
    assert.ok(lastUrl.endsWith("/api/learning"));
    assert.equal(learning.summary, "Focus on LLM Evals and production RAG.");
    assert.equal(learning.recs[0].id, 99);

    const updated = await api.updateLearningStatus(99, "in_progress");
    assert.equal(lastMethod, "PATCH");
    assert.ok(lastUrl.endsWith("/api/learning/99"));
    assert.ok(lastBody.includes('"in_progress"'));
    assert.equal(updated.status, "in_progress");

    const refreshed = await api.refreshLearning();
    assert.equal(lastMethod, "POST");
    assert.ok(lastUrl.endsWith("/api/learning/refresh"));
    assert.equal(refreshed.summary, "Refreshed summary");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("api news: getNews, updateNewsStatus, refreshNews", async () => {
  const originalFetch = globalThis.fetch;
  try {
    let lastUrl = "";
    let lastMethod = "";
    let lastBody = "";

    globalThis.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
      lastUrl = String(input);
      lastMethod = init?.method || "GET";
      lastBody = String(init?.body || "");

      if (lastUrl.includes("/refresh")) {
        return new Response(
          JSON.stringify({ items: [], errors: [] }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      if (lastMethod === "PATCH") {
        return new Response(
          JSON.stringify({
            id: "item-1",
            source: "Simon Willison",
            title: "LLM release",
            url: "https://simonwillison.net",
            published: "2026-11-23",
            summary: "summary",
            score: 0.9,
            why: "evals",
            status: "saved",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      return new Response(
        JSON.stringify({
          items: [
            {
              id: "item-1",
              source: "Simon Willison",
              title: "LLM release",
              url: "https://simonwillison.net",
              published: "2026-11-23",
              summary: "summary",
              score: 0.9,
              why: "evals",
              status: "new",
            },
          ],
          errors: [],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    };

    const news = await api.getNews();
    assert.equal(news.items.length, 1);
    assert.equal(news.items[0].source, "Simon Willison");

    const patched = await api.updateNewsStatus("item-1", "saved");
    assert.equal(lastMethod, "PATCH");
    assert.ok(lastUrl.endsWith("/api/news/item-1"));
    assert.ok(lastBody.includes('"saved"'));
    assert.equal(patched.status, "saved");

    const refreshed = await api.refreshNews();
    assert.equal(lastMethod, "POST");
    assert.ok(lastUrl.endsWith("/api/news/refresh"));
    assert.equal(Array.isArray(refreshed.items), true);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("api posts: getPosts, updatePost, draftPostForTask", async () => {
  const originalFetch = globalThis.fetch;
  try {
    let lastUrl = "";
    let lastMethod = "";
    let lastBody = "";

    globalThis.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
      lastUrl = String(input);
      lastMethod = init?.method || "GET";
      lastBody = String(init?.body || "");

      if (lastUrl.includes("/api/posts/task/5")) {
        return new Response(
          JSON.stringify({
            id: 1,
            task_id: 5,
            task_title: "Implement RAG pipeline",
            draft_md: "Here is what I built.",
            hook_options: ["Hook 1", "Hook 2"],
            status: "draft",
            created_at: "2026-11-23",
            updated_at: "2026-11-23",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      if (lastMethod === "PATCH") {
        return new Response(
          JSON.stringify({
            id: 1,
            task_id: 5,
            task_title: "Implement RAG pipeline",
            draft_md: "Updated draft content",
            hook_options: ["Hook 1", "Hook 2"],
            status: "posted",
            created_at: "2026-11-23",
            updated_at: "2026-11-23",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      return new Response(
        JSON.stringify([
          {
            id: 1,
            task_id: 5,
            task_title: "Implement RAG pipeline",
            draft_md: "Here is what I built.",
            hook_options: ["Hook 1", "Hook 2"],
            status: "draft",
            created_at: "2026-11-23",
            updated_at: "2026-11-23",
          },
        ]),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    };

    const posts = await api.getPosts();
    assert.equal(posts.length, 1);
    assert.equal(posts[0].task_title, "Implement RAG pipeline");
    assert.equal(posts[0].hook_options.length, 2);

    const updated = await api.updatePost(1, { status: "posted", draft_md: "Updated draft content" });
    assert.equal(lastMethod, "PATCH");
    assert.ok(lastUrl.endsWith("/api/posts/1"));
    assert.ok(lastBody.includes('"posted"'));
    assert.equal(updated.status, "posted");

    const drafted = await api.draftPostForTask(5);
    assert.equal(lastMethod, "POST");
    assert.ok(lastUrl.endsWith("/api/posts/task/5"));
    assert.equal(drafted.task_id, 5);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("api market & community: getPostingSalaries, getCommunityStatus, getCommunitySalaries, getCommunityCourses, getCommunityInterviews, getCommunityQuestions", async () => {
  const originalFetch = globalThis.fetch;
  try {
    const urlsCalled: string[] = [];

    globalThis.fetch = async (input: RequestInfo | URL) => {
      const url = String(input);
      urlsCalled.push(url);

      if (url.endsWith("/api/market/salaries")) {
        return new Response(
          JSON.stringify([
            {
              company: "Acme",
              title: "Senior AI Engineer",
              location: "Remote, US",
              url: "https://acme.com/jobs/1",
              low: 180000,
              high: 240000,
              currency: "USD",
              seniority: "senior",
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      if (url.endsWith("/api/community/status")) {
        return new Response(
          JSON.stringify({
            sources: { reddit: true, telegram: false },
            configured: { reddit: true, telegram: false },
            counts: { raw: 10, unprocessed: 2, facts: 8 },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      if (url.includes("/api/community/salaries")) {
        return new Response(
          JSON.stringify([
            {
              role: "AI Engineer",
              level: "Senior",
              location: "US",
              currency: "USD",
              n: 4,
              median_low: 190000,
              median_high: 220000,
              median: 205000,
              min: 180000,
              max: 230000,
              urls: ["https://reddit.com/r/cscareerquestions/1"],
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      if (url.endsWith("/api/community/courses")) {
        return new Response(
          JSON.stringify([
            {
              subject: "DeepLearning.AI",
              mentions: 12,
              positive: 10,
              negative: 1,
              score: 25,
              urls: ["https://reddit.com/r/MachineLearning/1"],
              rank: 9.5,
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      if (url.includes("/api/community/interviews")) {
        return new Response(
          JSON.stringify([
            {
              id: 1,
              company: "Acme",
              role: "AI Engineer",
              detail: "System design asked about vector index scaling",
              sentiment: "positive",
              url: "https://reddit.com/r/interviews/1",
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      if (url.endsWith("/api/community/questions")) {
        return new Response(
          JSON.stringify([
            {
              question: "How to evaluate agent workflows?",
              count: 7,
              urls: ["https://t.me/c/1"],
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }

      return new Response(JSON.stringify({ error: "not found" }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      });
    };

    const postings = await api.getPostingSalaries();
    assert.equal(postings.length, 1);
    assert.equal(postings[0].company, "Acme");
    assert.equal(postings[0].low, 180000);

    const status = await api.getCommunityStatus();
    assert.equal(status.configured?.reddit, true);
    assert.equal(status.counts?.facts, 8);

    const commSalaries = await api.getCommunitySalaries("AI Engineer");
    assert.equal(commSalaries.length, 1);
    assert.equal(commSalaries[0].n, 4);
    assert.ok(urlsCalled.some((u) => u.includes("role=AI%20Engineer")));

    const courses = await api.getCommunityCourses();
    assert.equal(courses.length, 1);
    assert.equal(courses[0].subject, "DeepLearning.AI");
    assert.equal(courses[0].positive, 10);

    const interviews = await api.getCommunityInterviews("Acme");
    assert.equal(interviews.length, 1);
    assert.equal(interviews[0].company, "Acme");
    assert.ok(urlsCalled.some((u) => u.includes("company=Acme")));

    const questions = await api.getCommunityQuestions();
    assert.equal(questions.length, 1);
    assert.equal(questions[0].count, 7);
  } finally {
    globalThis.fetch = originalFetch;
  }
});
