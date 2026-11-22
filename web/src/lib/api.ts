/**
 * Sidequest API Client & TypeScript Schema Definitions
 */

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
};
