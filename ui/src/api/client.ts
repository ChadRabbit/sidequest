import { useCallback, useEffect, useRef, useState } from 'react';
import type {
  AddResourceRequest,
  AppState,
  Block,
  BlockHelpResponse,
  Job,
  Level,
  OnboardingRequest,
  Plan,
  PlanAdjustRequest,
  PlanResponse,
  ProbeResult,
  ProofResponse,
  ProviderConfig,
  Resource,
  ResumeUploadResponse,
  SkillState,
  TodayCard,
  TodayMinutes,
} from './types';

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

async function extractErrorMessage(res: Response): Promise<string> {
  const fallback = `Request failed (${res.status}${res.statusText ? ` ${res.statusText}` : ''})`;
  const contentType = res.headers.get('content-type') ?? '';
  try {
    if (contentType.includes('application/json')) {
      const body: unknown = await res.json();
      if (body && typeof body === 'object') {
        const record = body as Record<string, unknown>;
        if (typeof record.detail === 'string' && record.detail.trim()) {
          return record.detail;
        }
        if (Array.isArray(record.detail) && record.detail.length > 0) {
          const first = record.detail[0] as Record<string, unknown>;
          if (typeof first?.msg === 'string') {
            return first.msg;
          }
        }
        if (typeof record.error === 'string' && record.error.trim()) {
          return record.error;
        }
        if (typeof record.message === 'string' && record.message.trim()) {
          return record.message;
        }
      }
    } else {
      const text = (await res.text()).trim();
      if (text) return text.slice(0, 300);
    }
  } catch {
    // Ignore parse error and use fallback message.
  }
  return fallback;
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  if (!headers.has('Accept')) {
    headers.set('Accept', 'application/json');
  }

  let res: Response;
  try {
    res = await fetch(path, {
      ...init,
      headers,
      credentials: 'same-origin',
    });
  } catch (err) {
    const msg = err instanceof Error ? err.message : 'Network error';
    throw new ApiError(`Could not reach the local Sidequest server (${msg}).`, 0);
  }

  if (!res.ok) {
    throw new ApiError(await extractErrorMessage(res), res.status);
  }

  if (res.status === 204) {
    return undefined as T;
  }

  return (await res.json()) as T;
}

export function getErrorMessage(err: unknown): string {
  if (err instanceof Error && err.message) {
    return err.message;
  }
  return 'Something went wrong. Please try again.';
}

// ---------- State & Providers ----------

export function getState(): Promise<AppState> {
  return requestJson<AppState>('/api/state');
}

export function getProviders(): Promise<ProbeResult[]> {
  return requestJson<ProbeResult[]>('/api/providers');
}

export function selectProvider(config: ProviderConfig): Promise<ProviderConfig> {
  return requestJson<ProviderConfig>('/api/providers/select', {
    method: 'POST',
    body: JSON.stringify(config),
  });
}

// ---------- Resume & Onboarding ----------

export function uploadResume(file: File): Promise<ResumeUploadResponse> {
  const form = new FormData();
  form.append('file', file);
  return requestJson<ResumeUploadResponse>('/api/resume', {
    method: 'POST',
    body: form,
  });
}

export function submitOnboarding(payload: OnboardingRequest): Promise<Job> {
  return requestJson<Job>('/api/onboarding', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function getSkills(): Promise<SkillState[]> {
  return requestJson<SkillState[]>('/api/skills');
}

export function updateSkillLevel(skillId: string, level: Level): Promise<SkillState> {
  return requestJson<SkillState>(`/api/skills/${encodeURIComponent(skillId)}`, {
    method: 'PATCH',
    body: JSON.stringify({ level }),
  });
}

export function buildPlan(): Promise<Job> {
  return requestJson<Job>('/api/plan', {
    method: 'POST',
  });
}

// ---------- Jobs ----------

export function getJob(jobId: string): Promise<Job> {
  return requestJson<Job>(`/api/jobs/${encodeURIComponent(jobId)}`);
}

export function resumeJob(jobId: string): Promise<Job> {
  return requestJson<Job>(`/api/jobs/${encodeURIComponent(jobId)}/resume`, {
    method: 'POST',
  });
}

// ---------- Plan ----------

export function getPlan(): Promise<PlanResponse> {
  return requestJson<PlanResponse>('/api/plan');
}

export function adjustPlan(payload: PlanAdjustRequest): Promise<Job> {
  return requestJson<Job>('/api/plan/adjust', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function rebalancePlan(): Promise<Plan> {
  return requestJson<Plan>('/api/plan/rebalance', {
    method: 'POST',
  });
}

// ---------- Today & Blocks ----------

export function getToday(minutes: TodayMinutes, lowEnergy: boolean): Promise<TodayCard[]> {
  const params = new URLSearchParams({
    minutes: String(minutes),
    low_energy: String(lowEnergy),
  });
  return requestJson<TodayCard[]>(`/api/today?${params.toString()}`);
}

export function startBlock(blockId: string): Promise<Block> {
  return requestJson<Block>(`/api/blocks/${encodeURIComponent(blockId)}/start`, {
    method: 'POST',
  });
}

export function submitBlockAnswer(blockId: string, answer: string): Promise<Job> {
  return requestJson<Job>(`/api/blocks/${encodeURIComponent(blockId)}/answer`, {
    method: 'POST',
    body: JSON.stringify({ answer }),
  });
}

export function deferBlock(blockId: string): Promise<Block> {
  return requestJson<Block>(`/api/blocks/${encodeURIComponent(blockId)}/defer`, {
    method: 'POST',
  });
}

export function getBlockHelp(blockId: string): Promise<BlockHelpResponse> {
  return requestJson<BlockHelpResponse>(`/api/blocks/${encodeURIComponent(blockId)}/help`);
}

// ---------- Proof & User Resources ----------

export function getProof(): Promise<ProofResponse> {
  return requestJson<ProofResponse>('/api/proof');
}

export function addResource(payload: AddResourceRequest): Promise<Resource> {
  return requestJson<Resource>('/api/resources', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

// ---------- useJob Hook (SSE + Polling Fallback) ----------

export interface UseJobResult {
  job: Job | null;
  error: string | null;
  isTerminal: boolean;
  resume: () => Promise<void>;
}

function isTerminalStatus(status: Job['status'] | undefined): boolean {
  return status === 'done' || status === 'failed';
}

export function useJob(jobId: string | null): UseJobResult {
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reconnectTick, setReconnectTick] = useState(0);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (!jobId) {
      setJob(null);
      setError(null);
      return;
    }

    let cancelled = false;
    let source: EventSource | null = null;
    let pollTimer: number | null = null;

    const cleanup = () => {
      if (source) {
        source.close();
        source = null;
      }
      if (pollTimer !== null) {
        window.clearInterval(pollTimer);
        pollTimer = null;
      }
    };

    const applyJob = (next: Job) => {
      if (cancelled || !mountedRef.current) return;
      setJob(next);
      setError(null);
      if (isTerminalStatus(next.status)) {
        cleanup();
      }
    };

    const fetchOnce = async () => {
      try {
        const snapshot = await getJob(jobId);
        applyJob(snapshot);
      } catch (err) {
        if (!cancelled && mountedRef.current) {
          setError(getErrorMessage(err));
        }
      }
    };

    const startPolling = () => {
      if (cancelled || pollTimer !== null) return;
      void fetchOnce();
      pollTimer = window.setInterval(() => {
        void fetchOnce();
      }, 1500);
    };

    // Fetch current snapshot right away so UI updates without waiting for first SSE frame.
    void fetchOnce();

    if (typeof EventSource !== 'undefined') {
      const url = `/api/jobs/${encodeURIComponent(jobId)}/events`;
      const es = new EventSource(url);
      source = es;

      const handlePayload = (event: MessageEvent<string>) => {
        if (!event.data) return;
        try {
          const parsed = JSON.parse(event.data) as Job;
          if (parsed && typeof parsed.id === 'string' && typeof parsed.status === 'string') {
            applyJob(parsed);
          }
        } catch {
          // Ignore non-JSON keepalive comments/messages.
        }
      };

      es.onmessage = handlePayload;
      es.addEventListener('job', handlePayload as EventListener);
      es.addEventListener('update', handlePayload as EventListener);

      es.onerror = () => {
        if (source) {
          source.close();
          source = null;
        }
        startPolling();
      };
    } else {
      startPolling();
    }

    return () => {
      cancelled = true;
      cleanup();
    };
  }, [jobId, reconnectTick]);

  const resume = useCallback(async () => {
    if (!jobId) return;
    setError(null);
    try {
      const updated = await resumeJob(jobId);
      if (mountedRef.current) {
        setJob(updated);
        setReconnectTick((n) => n + 1);
      }
    } catch (err) {
      if (mountedRef.current) {
        setError(getErrorMessage(err));
      }
    }
  }, [jobId]);

  return {
    job,
    error,
    isTerminal: isTerminalStatus(job?.status),
    resume,
  };
}
