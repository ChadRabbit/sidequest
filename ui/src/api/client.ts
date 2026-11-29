import { useCallback, useEffect, useRef, useState } from 'react';
import type {
  AddPostingRequest,
  AddResourceRequest,
  AddWatchSourceRequest,
  HomeSummary,
  OllamaModels,
  TargetJob,
  Advisory,
  Application,
  AppState,
  Attempt,
  Block,
  BlockHelpResponse,
  CreateApplicationRequest,
  DecodedPosting,
  ExploreRequest,
  ExploreResponse,
  Job,
  Level,
  OnboardingRequest,
  Plan,
  PlanAdjustRequest,
  PlanResponse,
  PositioningKit,
  ProbeResult,
  ProgressPoint,
  ProofResponse,
  Proposal,
  ProposalAction,
  ProviderConfig,
  ProviderRoles,
  Resource,
  ResumeUploadResponse,
  RetrievalCard,
  SkillState,
  StandingResponse,
  TestoutStartResponse,
  TodayCard,
  TodayMinutes,
  UpdateApplicationRequest,
  WatchSetupStatus,
  WatchSource,
  WeeklyBrief,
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

export async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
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

export function extractAttemptFromJob(job: Job): Attempt | null {
  const res = job.result;
  if (!res || typeof res !== 'object') return null;

  const candidate =
    res.attempt && typeof res.attempt === 'object'
      ? (res.attempt as Record<string, unknown>)
      : (res as Record<string, unknown>);

  if (
    Array.isArray(candidate.results) &&
    typeof candidate.passed === 'boolean' &&
    typeof candidate.feedback === 'string'
  ) {
    return candidate as unknown as Attempt;
  }
  return null;
}

export function extractPositioningKitFromJob(job: Job): PositioningKit | null {
  const res = job.result;
  if (!res || typeof res !== 'object') return null;

  const candidate =
    res.kit && typeof res.kit === 'object'
      ? (res.kit as Record<string, unknown>)
      : res.positioning && typeof res.positioning === 'object'
        ? (res.positioning as Record<string, unknown>)
        : (res as Record<string, unknown>);

  if (
    typeof candidate.posting_id === 'string' &&
    Array.isArray(candidate.resume_bullets) &&
    Array.isArray(candidate.talking_points) &&
    Array.isArray(candidate.words_to_use)
  ) {
    return candidate as unknown as PositioningKit;
  }
  return null;
}

export function isJobEnvelope(value: unknown): value is Job {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  const record = value as Record<string, unknown>;
  return (
    typeof record.id === 'string' &&
    typeof record.kind === 'string' &&
    typeof record.status === 'string'
  );
}

// ---------- State & Providers ----------

export function getState(): Promise<AppState> {
  return requestJson<AppState>('/api/state');
}

export function getProviders(refresh = false): Promise<ProbeResult[]> {
  return requestJson<ProbeResult[]>(refresh ? '/api/providers?refresh=true' : '/api/providers');
}

export function selectProvider(config: ProviderConfig): Promise<ProviderConfig> {
  return requestJson<ProviderConfig>('/api/providers/select', {
    method: 'POST',
    body: JSON.stringify(config),
  });
}

/** Per-job AI choice; null for a job means "same as the main AI". */
export function getProviderRoles(): Promise<ProviderRoles> {
  return requestJson<ProviderRoles>('/api/providers/roles');
}

export function saveProviderRoles(roles: ProviderRoles): Promise<ProviderRoles> {
  return requestJson<ProviderRoles>('/api/providers/roles', {
    method: 'PUT',
    body: JSON.stringify(roles),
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

export function startExplore(payload: ExploreRequest): Promise<Job> {
  return requestJson<Job>('/api/explore', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function getExplore(): Promise<ExploreResponse> {
  return requestJson<ExploreResponse>('/api/explore');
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

// ---------- Wave 3: Insight (Decoder, Progress, Test-out, Standing, Retrieval) ----------

export function getDecodedPostings(): Promise<DecodedPosting[]> {
  return requestJson<DecodedPosting[]>('/api/postings/decoded');
}

export function getProgress(): Promise<ProgressPoint[]> {
  return requestJson<ProgressPoint[]>('/api/progress');
}

export function startModuleTestout(moduleId: string): Promise<TestoutStartResponse> {
  return requestJson<TestoutStartResponse>(
    `/api/modules/${encodeURIComponent(moduleId)}/testout`,
    {
      method: 'POST',
    },
  );
}

export function submitModuleTestoutAnswer(moduleId: string, answer: string): Promise<Job> {
  return requestJson<Job>(`/api/modules/${encodeURIComponent(moduleId)}/testout/answer`, {
    method: 'POST',
    body: JSON.stringify({ answer }),
  });
}

export function startStandingCheck(): Promise<StandingResponse> {
  return requestJson<StandingResponse>('/api/standing', {
    method: 'POST',
  });
}

export function getRetrievalCard(): Promise<RetrievalCard | null> {
  return requestJson<RetrievalCard | null>('/api/retrieval');
}

// ---------- Wave 3: Field Watch & Weekly Brief ----------

export function getWatchBrief(): Promise<WeeklyBrief | null> {
  return requestJson<WeeklyBrief | null>('/api/watch/brief');
}

export function runWatch(force = false): Promise<Job> {
  return requestJson<Job>('/api/watch/run', {
    method: 'POST',
    body: JSON.stringify({ force }),
  });
}

export function getWatchSources(): Promise<WatchSource[]> {
  return requestJson<WatchSource[]>('/api/watch/sources');
}

export function addWatchSource(payload: AddWatchSourceRequest): Promise<WatchSource> {
  return requestJson<WatchSource>('/api/watch/sources', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function toggleWatchSource(sourceId: string, enabled: boolean): Promise<WatchSource> {
  return requestJson<WatchSource>(`/api/watch/sources/${encodeURIComponent(sourceId)}`, {
    method: 'PATCH',
    body: JSON.stringify({ enabled }),
  });
}

export function suggestWatchSources(): Promise<Job | WatchSource[]> {
  return requestJson<Job | WatchSource[]>('/api/watch/suggest', {
    method: 'POST',
  });
}

export function actOnProposal(proposalId: string, action: ProposalAction): Promise<Proposal> {
  return requestJson<Proposal>(`/api/proposals/${encodeURIComponent(proposalId)}`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  });
}

export function getWatchSetup(): Promise<WatchSetupStatus> {
  return requestJson<WatchSetupStatus>('/api/watch/setup');
}

// ---------- Wave 3: Jobs, Applications, Advisories, Positioning ----------

export function getApplications(): Promise<Application[]> {
  return requestJson<Application[]>('/api/applications');
}

export function createApplication(payload: CreateApplicationRequest): Promise<Application> {
  return requestJson<Application>('/api/applications', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function updateApplication(
  applicationId: string,
  payload: UpdateApplicationRequest,
): Promise<Application> {
  return requestJson<Application>(`/api/applications/${encodeURIComponent(applicationId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export function getAdvisories(): Promise<Advisory[]> {
  return requestJson<Advisory[]>('/api/advisories');
}

export function dismissAdvisory(advisoryId: string): Promise<Advisory> {
  return requestJson<Advisory>(`/api/advisories/${encodeURIComponent(advisoryId)}/dismiss`, {
    method: 'POST',
  });
}

/** UX v3: returns an 'add_posting' Job (extract requirements, update gaps, propose new skills for next sprint). */
export function addPosting(payload: AddPostingRequest): Promise<Job> {
  return requestJson<Job>('/api/postings', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function generatePositioningKit(postingId: string): Promise<Job> {
  return requestJson<Job>(`/api/postings/${encodeURIComponent(postingId)}/positioning`, {
    method: 'POST',
  });
}

export function getPositioningKit(postingId: string): Promise<PositioningKit | null> {
  return requestJson<PositioningKit | null>(
    `/api/postings/${encodeURIComponent(postingId)}/positioning`,
  );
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

// ---------- UX v3 ----------

export function getHome(): Promise<HomeSummary> {
  return requestJson<HomeSummary>('/api/home');
}

export function getTargets(): Promise<TargetJob[]> {
  return requestJson<TargetJob[]>('/api/targets');
}

export function cancelJob(jobId: string): Promise<Job> {
  return requestJson<Job>(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' });
}

/** Re-runs a failed or cancelled job with the same payload; returns the new Job. */
export function retryJob(jobId: string): Promise<Job> {
  return requestJson<Job>(`/api/jobs/${encodeURIComponent(jobId)}/retry`, { method: 'POST' });
}

export function deleteWatchSource(sourceId: string): Promise<{ ok: boolean }> {
  return requestJson<{ ok: boolean }>(`/api/watch/sources/${encodeURIComponent(sourceId)}`, { method: 'DELETE' });
}

export function getOllamaModels(baseUrl: string): Promise<OllamaModels> {
  return requestJson<OllamaModels>(`/api/providers/ollama-models?base_url=${encodeURIComponent(baseUrl)}`);
}

/** Stores the key in SIDEQUEST_HOME/.env (owner-only) on this machine; the key is never returned or logged. */
export function saveProviderKey(provider: 'anthropic' | 'openai_compat', key: string): Promise<{ ok: boolean; env_name: string }> {
  return requestJson<{ ok: boolean; env_name: string }>('/api/providers/key', {
    method: 'POST',
    body: JSON.stringify({ provider, key }),
  });
}

export interface BrowserAccess { terms_version: number; enabled: boolean; chrome_found: boolean }
export function getBrowserAccess(): Promise<BrowserAccess> {
  return requestJson<BrowserAccess>('/api/browser-access');
}
export function setBrowserAccess(accepted: boolean, terms_version: number): Promise<BrowserAccess> {
  return requestJson<BrowserAccess>('/api/browser-access', { method: 'POST', body: JSON.stringify({ accepted, terms_version }) });
}

export interface MarketCheck {
  role: string;
  postings: number;
  sources: { title: string; company: string; url: string }[];
  added_skills: string[];
}
export function getMarketCheck(): Promise<MarketCheck> {
  return requestJson<MarketCheck>('/api/market');
}
