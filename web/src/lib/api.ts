/**
 * Sidequest API Client & TypeScript Schema Definitions
 */

/** Links come from third-party feeds, job boards and model output: only render http(s) URLs as links. */
export function safeHref(url: string | null | undefined): string | undefined {
  if (!url) return undefined;
  try {
    const u = new URL(url);
    return u.protocol === "http:" || u.protocol === "https:" ? u.toString() : undefined;
  } catch {
    return undefined;
  }
}

export type Level = "none" | "exposure" | "working" | "strong";

export interface Profile {
  name: string;
  headline: string;
  years_experience: number;
  current_role: string;
  skills: string[];
  projects: string[];
}

export interface Goal {
  target_role: string;
  hours_per_week: number;
  deadline?: string | null;
  notes?: string;
}

export interface QAItem {
  id: number;
  question: string;
  answer: string | null;
}

export interface DailyNote {
  headline: string;
  body_md: string;
  at?: string;
}

export interface PipelineState {
  running: boolean;
  started_at?: string;
  finished_at?: string;
  log?: string[];
}

export type DoneCheckKind =
  | "commits_since_start"
  | "file_exists"
  | "command_passes"
  | "url_live"
  | "self_report";

export interface DoneCheck {
  kind: DoneCheckKind;
  target: string;
  description: string;
  passed?: boolean;
  detail?: string;
}

export type TaskStatus = "todo" | "doing" | "verified" | "skipped";

export interface Task {
  id: number;
  title: string;
  kind: "project" | "course";
  gap_skill: string;
  why_now: string;
  hours: number;
  brief_md: string;
  repo_name: string;
  repo_path?: string | null;
  url?: string | null;
  done_checks: DoneCheck[];
  status: TaskStatus;
  created_at: string;
  started_at?: string | null;
  verified_at?: string | null;
}

export interface Gap {
  skill: string;
  demand: number; // 0..1
  have: Level;
  priority: number;
  why: string;
  updated_at?: string;
}

export interface SkillItem {
  skill: string;
  level: Level;
  evidence: string;
  source_ref: string;
  updated_at: string;
}

export interface RunItem {
  stage: string;
  status: "running" | "ok" | "error";
  detail?: string;
  started_at: string;
  finished_at?: string;
}

export interface AppState {
  onboarded: boolean;
  profile: Profile | null;
  goal: Goal | null;
  questions: QAItem[];
  daily_note: DailyNote | null;
  pipeline: PipelineState;
  active_task: Task | null;
  tasks: Task[];
  gaps: Gap[];
  skills: SkillItem[];
  postings: number;
  runs: RunItem[];
}

export interface TaskEvent {
  kind: string;
  detail?: string;
  at: string;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  at: string;
}

// ----------------- Articles -----------------
export interface ArticleSource {
  title: string;
  url: string;
  why?: string;
  verified: boolean;
}

export interface ArticleItem {
  id: number;
  task_id: number;
  title: string;
  reading_minutes: number;
  body_md: string;
  sources: ArticleSource[];
  created_at: string;
}

// ----------------- Jobs -----------------
export type JobVerdict = "apply" | "stretch" | "skip";

export type ApplicationStatus =
  | "saved"
  | "preparing"
  | "applied"
  | "interview"
  | "offer"
  | "rejected"
  | "withdrawn";

export interface JobPosting {
  posting_id: string;
  board?: string;
  company: string;
  title: string;
  url: string;
  location: string;
  fit: number; // 0..1
  verdict: JobVerdict;
  reasons: string[];
  missing: string[];
  scored_at: string;
  application_status: ApplicationStatus | string | null;
}

export interface ApplicationKitRow {
  id?: number;
  posting_id: string;
  status: ApplicationStatus | string;
  resume_bullets_md?: string;
  cover_note_md?: string;
  talking_points_md?: string;
  notes?: string | null;
  applied_at?: string | null;
  created_at?: string;
  updated_at?: string;
}

export interface JobApplication extends ApplicationKitRow {
  title?: string;
  company?: string;
  url?: string;
}

// ----------------- Learning -----------------
export type LearningKind = "course" | "certification" | "exam" | "book" | "practice";
export type LearningStatus = "suggested" | "planned" | "in_progress" | "done" | "dismissed";

export interface LearningRec {
  id: number;
  kind: LearningKind;
  title: string;
  provider: string;
  url: string;
  url_verified: number; // 0 | 1
  cost: string;
  hours: number;
  impact: number; // 0..1
  why: string;
  gap_skill: string;
  status: LearningStatus;
  created_at?: string;
  updated_at?: string;
}

export interface LearningData {
  summary: string;
  recs: LearningRec[];
}

// ----------------- News -----------------
export type NewsStatus = "new" | "saved" | "read" | "dismissed";

export interface NewsItem {
  id: string;
  source: string;
  title: string;
  url: string;
  published: string;
  summary: string;
  score: number;
  why: string;
  status: NewsStatus;
}

export interface NewsData {
  items: NewsItem[];
  errors?: unknown[];
  summary?: string;
}

// ----------------- Posts -----------------
export type PostStatus = "draft" | "posted" | "discarded";

export interface PostDraft {
  id: number;
  task_id: number;
  task_title?: string;
  draft_md: string;
  hook_options: string[];
  status: PostStatus;
  created_at: string;
  updated_at: string;
}

// ----------------- Market & Community -----------------
export interface PostingSalary {
  company: string;
  title: string;
  location?: string;
  url?: string;
  low?: number | null;
  high?: number | null;
  currency: string;
  seniority?: string;
}

export interface CommunityStatus {
  sources?: Record<string, boolean>;
  configured?: Record<string, boolean>;
  last_run?: {
    id?: number;
    stage?: string;
    status?: string;
    detail?: string;
    started_at?: string;
    finished_at?: string;
  } | null;
  counts?: {
    raw?: number;
    unprocessed?: number;
    facts?: number;
  };
  [key: string]: unknown;
}

export interface CommunitySalary {
  role: string;
  level?: string;
  location?: string;
  currency: string;
  n: number;
  median_low?: number | null;
  median_high?: number | null;
  median?: number | null;
  min?: number | null;
  max?: number | null;
  urls: string[];
}

export interface CommunityCourse {
  subject: string;
  mentions: number;
  positive: number;
  negative: number;
  score?: number;
  sum_scores?: number;
  urls: string[];
  rank?: number;
}

export interface CommunityInterviewNote {
  id?: number | string;
  raw_id?: string;
  kind?: string;
  company?: string;
  role?: string;
  detail?: string;
  subject?: string;
  sentiment?: string;
  url?: string;
  created_at?: string;
  [key: string]: unknown;
}

export interface CommunityQuestion {
  question: string;
  count: number;
  companies?: string[];
  roles?: string[];
  urls?: string[];
  [key: string]: unknown;
}

// ----------------- Prep Engine -----------------
export interface PrepPick {
  resource_id: number;
  title: string;
  kind: string;
  url?: string;
  verified?: number;
  hours: number;
  cost_inr?: number;
  skills?: Record<string, number>;
  value?: number;
  cert_bonus?: number;
  required_by?: number | null;
}

export interface PrepWeekItem {
  id?: number | string;
  resource_id?: number;
  title: string;
  kind: string;
  skill?: string;
  skills?: Record<string, number> | string[];
  url?: string;
  hours: number;
  logged_hours?: number;
  done?: boolean;
}

export interface PrepWeekBlock {
  week?: number;
  start?: string;
  hours: number;
  items: PrepWeekItem[];
}

export interface PrepMilestone {
  id?: number | string;
  index: number;
  title: string;
  start_week: number;
  end_week: number;
  hours: number;
  items: number[];
  skills?: string[];
  status?: "completed" | "current" | "upcoming" | string;
  check?: {
    kind: string;
    resource_id: number;
    target: string;
  };
  capstone?: {
    task_id?: number;
    title?: string;
    check?: string;
  } | null;
}

export interface PrepPlanDetail {
  id?: number;
  version?: number;
  created_at?: string;
  reason?: string;
  rationale_md?: string;
  start_date?: string;
  weeks_to_deadline?: number;
  hours_per_week?: number;
  hours_budget?: number;
  money_budget_inr?: number | null;
  hours_planned?: number;
  cost_planned_inr?: number;
  needs?: Record<string, number>;
  coverage?: number;
  picks?: PrepPick[];
  order?: number[];
  milestones?: PrepMilestone[];
  weekly?: PrepWeekBlock[];
  skipped?: Array<{ resource_id: number; title: string; reason: string }>;
  notes?: string[];
}

export interface PrepPlan extends PrepPlanDetail {
  plan?: PrepPlanDetail | null;
  this_week?: PrepWeekBlock | PrepWeekItem[] | null;
  history?: Array<{
    id: number;
    version: number;
    created_at: string;
    reason: string;
    hours_budget: number;
  }>;
}

export interface PrepSkillReadiness {
  skill: string;
  demand: number; // 0..1
  level: Level | string;
  level_score: number; // 0..3
  contribution: number; // 0..100
}

export interface PrepReadiness {
  score: number; // 0..100
  by_skill: PrepSkillReadiness[];
  trend: number[];
  projected_date_80?: string | null;
}

export interface PrepProgressPayload {
  resource_id?: number;
  item_id?: number | string;
  kind?: "started" | "hours" | "quiz" | "finished" | "certificate" | "dropped" | string;
  skill?: string;
  hours?: number;
  score?: number;
  note?: string;
  done?: boolean;
}

export interface PrepProgressResult {
  id: number;
  [key: string]: unknown;
}

// ----------------- Quizzes & Review Cards -----------------
export interface ReviewCard {
  id: number;
  skill: string;
  question: string;
  answer_key?: string;
  interval_days: number;
  due: string;
  reps: number;
  lapses: number;
  last_result?: string | null;
}

export interface ReviewCardAnswerResult extends ReviewCard {
  score: number;
  passed: boolean;
  feedback: string;
}

export interface QuizQuestion {
  question: string;
  rubric?: string;
  options?: string[];
  answer_key?: string;
}

export interface Quiz {
  id: number;
  subject: string;
  source: string;
  skill: string;
  questions: QuizQuestion[];
  created_at?: string;
}

export interface QuizQuestionGrade {
  score: number;
  feedback: string;
}

export interface QuizAttemptResult {
  id: number;
  quiz_id: number;
  answers: string[];
  scores: number[];
  grades: QuizQuestionGrade[];
  total: number;
  passed: boolean;
  feedback_md: string;
  cards_created: number;
  at: string;
}

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8765";

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const url = `${API_BASE}${path}`;
  const headers = new Headers(options.headers || {});

  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }

  let response: Response;
  try {
    response = await fetch(url, { ...options, headers });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Network error";
    throw new ApiError(0, `Cannot connect to backend (${API_BASE}): ${message}`);
  }

  if (!response.ok) {
    let detail = response.statusText;
    try {
      const data = await response.json();
      if (typeof data.detail === "string") {
        detail = data.detail;
      } else if (Array.isArray(data.detail)) {
        detail = data.detail.map((d: { msg?: string }) => d.msg || JSON.stringify(d)).join("; ");
      } else if (data.message) {
        detail = data.message;
      }
    } catch {
      // Keep statusText fallback
    }
    throw new ApiError(response.status, detail || `Request failed with status ${response.status}`);
  }

  return response.json() as Promise<T>;
}

export const api = {
  async getState(): Promise<AppState> {
    return request<AppState>("/api/state");
  },

  async uploadResumeFile(file: File): Promise<{ profile: Profile; questions: QAItem[] }> {
    const formData = new FormData();
    formData.append("file", file);
    return request<{ profile: Profile; questions: QAItem[] }>("/api/onboarding/resume", {
      method: "POST",
      body: formData,
    });
  },

  async uploadResumeText(text: string): Promise<{ profile: Profile; questions: QAItem[] }> {
    const formData = new FormData();
    formData.append("text", text);
    return request<{ profile: Profile; questions: QAItem[] }>("/api/onboarding/resume", {
      method: "POST",
      body: formData,
    });
  },

  async submitAnswers(answers: Record<string | number, string>): Promise<{ ok: boolean }> {
    return request<{ ok: boolean }>("/api/onboarding/answers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answers }),
    });
  },

  async submitGoal(text: string): Promise<{ goal: Goal; pipeline: string }> {
    return request<{ goal: Goal; pipeline: string }>("/api/onboarding/goal", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
  },

  async runDaily(): Promise<{ pipeline: string }> {
    return request<{ pipeline: string }>("/api/run", {
      method: "POST",
    });
  },

  async startTask(taskId: number, repoPath?: string): Promise<Task> {
    return request<Task>(`/api/tasks/${taskId}/start`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ repo_path: repoPath ?? null }),
    });
  },

  async verifyTask(taskId: number, url?: string): Promise<{ passed: boolean; checks: DoneCheck[] }> {
    return request<{ passed: boolean; checks: DoneCheck[] }>(`/api/tasks/${taskId}/verify`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: url ?? null }),
    });
  },

  async selfReportTask(taskId: number, yes: boolean): Promise<{ ok: boolean }> {
    return request<{ ok: boolean }>(`/api/tasks/${taskId}/self_report`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ yes }),
    });
  },

  async skipTask(taskId: number): Promise<{ ok: boolean }> {
    return request<{ ok: boolean }>(`/api/tasks/${taskId}/skip`, {
      method: "POST",
    });
  },

  async getTaskEvents(taskId: number): Promise<TaskEvent[]> {
    return request<TaskEvent[]>(`/api/tasks/${taskId}/events`);
  },

  async getChatHistory(): Promise<ChatMessage[]> {
    return request<ChatMessage[]>("/api/chat");
  },

  async sendChatMessage(message: string): Promise<{ reply: string }> {
    return request<{ reply: string }>("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
    });
  },

  // ----------------- Articles Endpoints -----------------
  async getArticles(taskId?: number): Promise<ArticleItem[]> {
    const query = taskId !== undefined ? `?task_id=${taskId}` : "";
    return request<ArticleItem[]>(`/api/articles${query}`);
  },

  async writePrimerForTask(taskId: number): Promise<ArticleItem> {
    return request<ArticleItem>(`/api/articles/task/${taskId}`, {
      method: "POST",
    });
  },

  async getArticle(articleId: number): Promise<ArticleItem> {
    return request<ArticleItem>(`/api/articles/${articleId}`);
  },

  // ----------------- Jobs Endpoints -----------------
  async getJobs(verdict?: string, limit = 50): Promise<JobPosting[]> {
    const params = new URLSearchParams();
    if (verdict && verdict !== "all") {
      params.set("verdict", verdict);
    }
    params.set("limit", String(limit));
    return request<JobPosting[]>(`/api/jobs?${params.toString()}`);
  },

  async scoreJobs(): Promise<{ scored: number }> {
    return request<{ scored: number }>("/api/jobs/score", {
      method: "POST",
    });
  },

  async prepareKit(postingId: string): Promise<ApplicationKitRow> {
    const encodedId = encodeURIComponent(postingId);
    return request<ApplicationKitRow>(`/api/jobs/${encodedId}/kit`, {
      method: "POST",
    });
  },

  async setApplicationStatus(
    postingId: string,
    status: string,
    notes?: string | null
  ): Promise<ApplicationKitRow> {
    const encodedId = encodeURIComponent(postingId);
    return request<ApplicationKitRow>(`/api/jobs/${encodedId}/application`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status, notes: notes ?? null }),
    });
  },

  async getApplications(): Promise<JobApplication[]> {
    return request<JobApplication[]>("/api/jobs/applications");
  },

  // ----------------- Learning Endpoints -----------------
  async getLearning(): Promise<LearningData> {
    return request<LearningData>("/api/learning");
  },

  async updateLearningStatus(id: number, status: string): Promise<LearningRec> {
    return request<LearningRec>(`/api/learning/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
  },

  async refreshLearning(): Promise<LearningData> {
    return request<LearningData>("/api/learning/refresh", {
      method: "POST",
    });
  },

  // ----------------- News Endpoints -----------------
  async getNews(): Promise<NewsData> {
    return request<NewsData>("/api/news");
  },

  async updateNewsStatus(id: string, status: NewsStatus): Promise<NewsItem> {
    const encodedId = encodeURIComponent(id);
    return request<NewsItem>(`/api/news/${encodedId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
  },

  async refreshNews(): Promise<NewsData> {
    return request<NewsData>("/api/news/refresh", {
      method: "POST",
    });
  },

  // ----------------- Posts Endpoints -----------------
  async getPosts(): Promise<PostDraft[]> {
    return request<PostDraft[]>("/api/posts");
  },

  async updatePost(
    id: number,
    update: { status?: string; draft_md?: string }
  ): Promise<PostDraft> {
    return request<PostDraft>(`/api/posts/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(update),
    });
  },

  async draftPostForTask(taskId: number): Promise<PostDraft> {
    return request<PostDraft>(`/api/posts/task/${taskId}`, {
      method: "POST",
    });
  },

  async getPost(id: number): Promise<PostDraft> {
    return request<PostDraft>(`/api/posts/${id}`);
  },

  // ----------------- Market & Community Endpoints -----------------
  async getPostingSalaries(): Promise<PostingSalary[]> {
    return request<PostingSalary[]>("/api/market/salaries");
  },

  async getCommunityStatus(): Promise<CommunityStatus> {
    return request<CommunityStatus>("/api/community/status");
  },

  async getCommunitySalaries(role?: string): Promise<CommunitySalary[]> {
    const query = role ? `?role=${encodeURIComponent(role)}` : "";
    return request<CommunitySalary[]>(`/api/community/salaries${query}`);
  },

  async getCommunityCourses(): Promise<CommunityCourse[]> {
    return request<CommunityCourse[]>("/api/community/courses");
  },

  async getCommunityInterviews(company?: string): Promise<CommunityInterviewNote[]> {
    const query = company ? `?company=${encodeURIComponent(company)}` : "";
    return request<CommunityInterviewNote[]>(`/api/community/interviews${query}`);
  },

  async getCommunityQuestions(): Promise<CommunityQuestion[]> {
    return request<CommunityQuestion[]>("/api/community/questions");
  },

  // ----------------- Prep Endpoints -----------------
  async getPrepPlan(): Promise<PrepPlan | null> {
    try {
      const raw = await request<PrepPlan>("/api/prep/plan");
      if (!raw) return null;
      const inner = raw.plan ?? null;
      return {
        ...(inner || {}),
        ...raw,
        plan: inner,
        this_week: raw.this_week ?? null,
        milestones: raw.milestones ?? inner?.milestones ?? [],
        picks: raw.picks ?? inner?.picks ?? [],
        weekly: raw.weekly ?? inner?.weekly ?? [],
        rationale_md: raw.rationale_md ?? inner?.rationale_md ?? "",
      };
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        return null;
      }
      throw err;
    }
  },

  async getPrepReadiness(): Promise<PrepReadiness | null> {
    try {
      return await request<PrepReadiness>("/api/prep/readiness");
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        return null;
      }
      throw err;
    }
  },

  async logPrepProgress(payload: PrepProgressPayload): Promise<PrepProgressResult> {
    const rawId = payload.resource_id ?? payload.item_id ?? 0;
    const resource_id = typeof rawId === "number" ? rawId : Number(rawId) || 0;
    const kind = payload.kind ?? (payload.done ? "finished" : "hours");
    const hours =
      payload.hours !== undefined
        ? payload.hours
        : kind === "hours"
        ? 1
        : null;
    const noteParts: string[] = [];
    if (payload.skill && !payload.note?.includes(payload.skill)) {
      noteParts.push(`[${payload.skill}]`);
    }
    if (payload.note) {
      noteParts.push(payload.note);
    }

    return request<PrepProgressResult>("/api/prep/progress", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        resource_id,
        kind,
        hours,
        score: payload.score ?? null,
        note: noteParts.join(" ").trim(),
      }),
    });
  },

  // ----------------- Quiz & Flashcard Endpoints -----------------
  async getDueCards(limit?: number): Promise<ReviewCard[] | null> {
    try {
      const cards = await request<ReviewCard[]>("/api/quiz/cards/due");
      if (!Array.isArray(cards)) return [];
      if (limit !== undefined && limit > 0) {
        return cards.slice(0, limit);
      }
      return cards;
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        return null;
      }
      throw err;
    }
  },

  async answerCard(
    cardId: number | string,
    payload: { quality?: number; rating?: string | number; answer?: string }
  ): Promise<ReviewCardAnswerResult> {
    const encodedId = encodeURIComponent(String(cardId));
    const answer =
      payload.answer ??
      (payload.rating !== undefined ? String(payload.rating) : undefined) ??
      (payload.quality !== undefined ? String(payload.quality) : "");

    return request<ReviewCardAnswerResult>(`/api/quiz/cards/${encodedId}/answer`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...payload,
        answer,
      }),
    });
  },

  async makeQuiz(payload: {
    source?: string;
    skill?: string;
    subject_text?: string;
    count?: number;
  }): Promise<Quiz> {
    const trimmedSkill = payload.skill?.trim() || undefined;
    const source =
      payload.source?.trim() ||
      (trimmedSkill ? `skill:${trimmedSkill}` : "skill:general");

    return request<Quiz>("/api/quiz/make", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source,
        skill: trimmedSkill ?? null,
        subject_text: payload.subject_text ?? null,
      }),
    });
  },

  async getQuiz(quizId: number | string): Promise<Quiz> {
    const encodedId = encodeURIComponent(String(quizId));
    return request<Quiz>(`/api/quiz/${encodedId}`);
  },

  async submitQuizAttempt(
    quizId: number | string,
    payload: { answers: Record<string, unknown> | Array<unknown> }
  ): Promise<QuizAttemptResult> {
    const encodedId = encodeURIComponent(String(quizId));
    let normalizedAnswers: string[] = [];

    if (Array.isArray(payload.answers)) {
      normalizedAnswers = payload.answers.map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object" && "answer" in item) {
          return String((item as { answer?: unknown }).answer ?? "");
        }
        return String(item ?? "");
      });
    } else if (payload.answers && typeof payload.answers === "object") {
      const entries = Object.entries(payload.answers).sort(([a], [b]) => {
        const na = Number(a);
        const nb = Number(b);
        if (!Number.isNaN(na) && !Number.isNaN(nb)) return na - nb;
        return a.localeCompare(b);
      });
      normalizedAnswers = entries.map(([, val]) => String(val ?? ""));
    }

    return request<QuizAttemptResult>(`/api/quiz/${encodedId}/attempt`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answers: normalizedAnswers }),
    });
  },
};

export const getPrepPlan = api.getPrepPlan;
export const getPrepReadiness = api.getPrepReadiness;
export const logPrepProgress = api.logPrepProgress;
export const getDueCards = api.getDueCards;
export const answerCard = api.answerCard;
export const makeQuiz = api.makeQuiz;
export const getQuiz = api.getQuiz;
export const submitQuizAttempt = api.submitQuizAttempt;
