/**
 * Sidequest v2 TypeScript data contract.
 * Mirrors src/sidequest/models.py and the FastAPI routes in .orchestrator/v2-contract.md.
 */

export type Level = 0 | 1 | 2;

export const LEVEL_LABELS: Record<Level, string> = {
  0: 'New',
  1: 'Familiar',
  2: 'Confident',
};

export type ProofStatus =
  | 'self_assessed'
  | 'self_check'
  | 'defended'
  | 'artifact_backed';

export const PROOF_STATUS_LABELS: Record<ProofStatus, string> = {
  self_assessed: 'Self-assessed',
  self_check: 'Self-check',
  defended: 'Defended',
  artifact_backed: 'Artifact-backed',
};

export type Seniority = 'entry' | 'mid' | 'senior';
export type WorkKind = 'learn' | 'build' | 'apply' | 'interview';
export type TodayMinutes = 20 | 45 | 90;

// ---------- profile and target ----------

export interface Profile {
  background_text: string;
  clean_text: string;
  role: string;
  seniority: Seniority;
  region: string;
  hours_per_week: number;
  deadline: string | null;
  weekly_mix: Record<WorkKind, number>;
  created_at: string | null;
}

export interface Requirement {
  skill_id: string;
  name: string;
  kind: 'must' | 'nice';
  category: 'skill' | 'tool' | 'certification' | 'license' | 'experience' | 'soft';
  quote: string;
}

export interface Posting {
  id: string;
  source: 'pasted' | 'market';
  url: string;
  title: string;
  company: string;
  text: string;
  requirements: Requirement[];
}

export interface Skill {
  id: string;
  name: string;
  aliases: string[];
}

export interface SkillState {
  skill_id: string;
  name: string;
  level: Level;
  status: ProofStatus;
  evidence: string[];
}

export interface Gap {
  skill_id: string;
  name: string;
  current: Level;
  target: Level;
  must: boolean;
  category: string;
  posting_count: number;
  total_postings: number;
}

// ---------- resources, modules, blocks ----------

export interface Section {
  title: string;
  anchor_url: string;
  words: number;
  minutes: number;
  text: string;
}

export type ResourceKind =
  | 'docs'
  | 'course'
  | 'book'
  | 'video'
  | 'exam_guide'
  | 'article'
  | 'practice'
  | 'pdf'
  | 'user_text';

export type ResourceOrigin =
  | 'pack'
  | 'catalog'
  | 'search'
  | 'index'
  | 'user'
  | 'posting_cert';

export interface Resource {
  id: string;
  title: string;
  publisher: string;
  url: string;
  kind: ResourceKind;
  origin: ResourceOrigin;
  live: boolean;
  readable: boolean;
  words: number;
  duration_minutes: number;
  duration_measured: boolean;
  sections: Section[];
  skills: string[];
  region_note: string;
  checked_at: string | null;
}

export interface Criterion {
  id: string;
  text: string;
  must: boolean;
}

export interface Rubric {
  criteria: Criterion[];
  pass_rule: 'all_must';
  version: number;
}

export type BlockStatus = 'todo' | 'in_progress' | 'passed' | 'deferred';
export type EscapeStage = 0 | 1 | 2;

export interface Block {
  id: string;
  module_id: string;
  seq: number;
  title: string;
  url: string;
  minutes: number;
  minutes_measured: boolean;
  concepts: string[];
  prompt: string;
  rubric: Rubric;
  worked_example: string;
  drill_prompt: string;
  grounded: boolean;
  kind: WorkKind;
  status: BlockStatus;
  attempts: number;
  escape_stage: EscapeStage;
}

export type ModuleStatus = 'outline' | 'generating' | 'ready' | 'failed';

export interface Module {
  id: string;
  title: string;
  resource_id: string;
  skills: string[];
  reaches: Level;
  hours: number;
  hours_measured: boolean;
  depends_on: string[];
  must: boolean;
  category?: string;
  posting_count?: number;
  status: ModuleStatus;
  error: string;
}

// ---------- plan ----------

export interface FeasibilityAction {
  choice: 'extend' | 'add_hours' | 'narrow';
  value: string;
  label: string;
}

export interface Feasibility {
  actions?: FeasibilityAction[];
  needed_hours: number;
  available_hours: number;
  fits: boolean;
  options: string[];
}

export interface Sprint {
  index: number;
  start: string;
  end: string;
  module_ids: string[];
  block_ids: string[];
  locked: boolean;
}

export interface Plan {
  version: number;
  created_at: string;
  reason: string;
  module_order: string[];
  sprints: Sprint[];
  feasibility: Feasibility;
  provisional?: boolean;
}

// ---------- proof ----------

export interface CriterionResult {
  text?: string;
  criterion_id: string;
  met: boolean;
  note: string;
}

export interface Attempt {
  block_title?: string;
  id: string;
  block_id: string;
  answer: string;
  results: CriterionResult[];
  passed: boolean;
  feedback: string;
  model: string;
  created_at: string;
}

export interface Weakness {
  skill_name?: string;
  block_title?: string;
  id: string;
  skill_id: string;
  text: string;
  block_id: string;
  open: boolean;
  created_at: string;
}

// ---------- background jobs and UI views ----------

export type JobKind =
  | 'add_posting'
  | 'onboard'
  | 'explore'
  | 'plan'
  | 'plan_rest'
  | 'generate_module'
  | 'grade'
  | 'hint'
  | 'testout'
  | 'watch'
  | 'positioning';

export type JobStatus = 'queued' | 'running' | 'paused' | 'done' | 'failed' | 'cancelled';

export interface Job {
  id: string;
  kind: JobKind;
  status: JobStatus;
  step: string;
  progress: number;
  error: string;
  payload: Record<string, unknown>;
  result: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export type ProviderName =
  | 'claude_cli'
  | 'gemini_cli'
  | 'openai_compat'
  | 'codex_cli'
  | 'agy'
  | 'anthropic';

export type ProbeStatus = 'ready' | 'needs_setup' | 'not_installed' | 'blocked';

export interface ProbeResult {
  status?: ProbeStatus;
  label?: string;
  hint?: string;
  name: ProviderName;
  installed: boolean;
  version: string;
  isolation_ok: boolean;
  detail: string;
}

export interface ProviderConfig {
  name: ProviderName;
  model: string;
  base_url: string;
  api_key_env: string;
}

/** Per-job AI overrides. null means "use the main AI". */
export interface ProviderRoles {
  research: ProviderConfig | null;
  assess: ProviderConfig | null;
}

export interface TodayCard {
  block: Block;
  module_title: string;
  resource_title: string;
  why: string;
  done_when: string;
  proof_label: ProofStatus;
}

export interface SearchHit {
  title: string;
  url: string;
  snippet: string;
}

// ---------- v2.5: posting decoder, progress, retrieval ----------

export type GapType = 'met' | 'studyable' | 'unproven_claim' | 'gate';

export const GAP_TYPE_LABELS: Record<GapType, string> = {
  met: 'Met',
  studyable: 'Studyable',
  unproven_claim: 'Not proven yet',
  gate: 'Gate',
};

export interface DecodedRequirement {
  requirement: Requirement;
  quote_verified: boolean;
  level: Level;
  proof: ProofStatus;
  gap_type: GapType;
  module_ids: string[];
  mirror_phrase: string;
}

export interface DecodedPosting {
  posting_id: string;
  title: string;
  company: string;
  match_line: string;
  must_total: number;
  must_defended: number;
  must_in_plan: number;
  gates: string[];
  items: DecodedRequirement[];
}

export interface ProgressPoint {
  week_start: string;
  blocks_passed: number;
  hours: number;
  skills_by_proof: Record<string, number>;
  posting_fit: Record<string, number>;
}

export interface RetrievalCard {
  block_id: string;
  module_id: string;
  module_title: string;
  title: string;
  prompt: string;
  drill_prompt: string;
  source: 'weakness' | 'spaced' | string;
  passed_on?: string;
  weakness_id?: string | null;
  weakness_text?: string;
  skill_id?: string;
  url?: string;
}

export interface TestoutStartResponse {
  block?: Block;
  job?: Job;
}

export interface StandingResponse {
  module_ids: string[];
}

// ---------- v2.5: field watch ----------

export type SourceKind =
  | 'page_diff'
  | 'github_releases'
  | 'registry'
  | 'vendor_rss'
  | 'saved_posting'
  | 'hn'
  | 'reddit'
  | 'telegram_public'
  | 'telegram_login'
  | 'rss'
  | 'youtube';

export type WatchTier = 'official' | 'community';

export interface WatchSource {
  id: string;
  kind: SourceKind;
  tier: WatchTier;
  target: string;
  label: string;
  plan_entity: string;
  enabled: boolean;
  proposed_by: 'system' | 'user';
  last_checked: string | null;
  state: Record<string, unknown>;
}

export interface WatchItem {
  id: string;
  source_id: string;
  platform: string;
  author: string;
  url: string;
  canonical_url: string;
  title: string;
  text: string;
  score: number;
  simhash: string;
  published_at: string | null;
  fetched_at: string;
}

export type SignalTargetKind = 'module' | 'resource' | 'tool' | 'cert' | 'skill';

export type SignalEvent =
  | 'new_requirement'
  | 'retired'
  | 'deprecated'
  | 'major_release'
  | 'minor_release'
  | 'superseded'
  | 'endorsement'
  | 'warning'
  | 'posting_closed'
  | 'dead_link';

export interface Signal {
  id: string;
  item_ids: string[];
  target_kind: SignalTargetKind;
  target_id: string;
  event: SignalEvent;
  tier: WatchTier;
  independent_sources: number;
  platforms: string[];
  first_seen: string;
  last_seen: string;
  agree: number;
  disagree: number;
  summary: string;
  alternative_resource_id: string;
}

export type ProposalImpact = 'hard' | 'replaces' | 'integrates' | 'fyi';
export type ProposalStatus = 'open' | 'accepted' | 'declined' | 'snoozed';
export type ProposalAction = 'accept' | 'decline' | 'snooze';

export interface Proposal {
  id: string;
  signal_id: string;
  impact: ProposalImpact;
  title: string;
  plan_effect: string;
  status: ProposalStatus;
  available_from: string;
  created_at: string;
  // Optional enrichment fields if provided by the brief endpoint
  tier?: WatchTier;
  independent_sources?: number;
  signal?: Signal;
}

export interface WeeklyBrief {
  week_start: string;
  items: Proposal[];
  radar: Signal[];
  message: string;
  llm_calls: number;
  signals?: Record<string, Signal>;
}

export interface WatchSetupStatus {
  reddit_configured: boolean;
  telegram_login_available: boolean;
  telegram_session_present: boolean;
}

export interface AddWatchSourceRequest {
  kind: SourceKind;
  target: string;
  label?: string;
  tier?: WatchTier;
  plan_entity?: string;
  enabled?: boolean;
}

// ---------- Increment 1: jobs and outcomes ----------

export type ApplicationStatus =
  | 'saved'
  | 'applied'
  | 'screen'
  | 'interview'
  | 'offer'
  | 'rejected'
  | 'withdrawn';

export const APPLICATION_STATUS_LABELS: Record<ApplicationStatus, string> = {
  saved: 'Saved',
  applied: 'Applied',
  screen: 'Screen',
  interview: 'Interview',
  offer: 'Offer',
  rejected: 'Rejected',
  withdrawn: 'Withdrawn',
};

export interface Application {
  id: string;
  posting_id: string;
  status: ApplicationStatus;
  applied_on: string | null;
  updated_on: string | null;
  notes: string;
  topics: string[];
}

export type AdvisoryAction =
  | 'swap_blocks_to_positioning'
  | 'add_interview_prep'
  | 'review_targets'
  | 'none';

export interface Advisory {
  id: string;
  text: string;
  action: AdvisoryAction;
  created_at: string;
  dismissed: boolean;
}

export interface PositioningKit {
  posting_id: string;
  resume_bullets: string[];
  talking_points: string[];
  words_to_use: string[];
}

export interface AddPostingRequest {
  text?: string;
  url?: string;
  title?: string;
  company?: string;
}

export interface CreateApplicationRequest {
  posting_id: string;
  status?: ApplicationStatus;
  applied_on?: string | null;
  notes?: string;
  topics?: string[];
}

export interface UpdateApplicationRequest {
  status?: ApplicationStatus;
  applied_on?: string | null;
  updated_on?: string | null;
  notes?: string;
  topics?: string[];
}

// ---------- API route request/response envelopes ----------

export interface AppState {
  setup_done: boolean;
  provider: ProviderConfig | null;
  has_profile: boolean;
  plan_version: number | null;
  active_job: Job | null;
}

export interface ResumeUploadResponse {
  text: string;
}

export interface OnboardingPostingInput {
  title?: string;
  text?: string;
  url?: string;
}

// ---------- explore (not sure yet) ----------

export interface Direction {
  role: string;
  seniority: Seniority;
  why_it_fits: string;
  day_to_day: string;
  typical_skills: string[];
  sample_posting: string;
}

export interface ExploreRequest {
  background_text: string;
  region: string;
  interests: string;
}

export interface ExploreResponse {
  directions: Direction[];
}

export interface OnboardingRequest {
  background_text: string;
  role: string;
  seniority: Seniority;
  region: string;
  hours_per_week: number;
  deadline?: string | null;
  postings: OnboardingPostingInput[];
}

export interface PlanResponse {
  plan: Plan | null;
  modules: Module[];
  resources: Resource[];
  gaps: Gap[];
  blocks?: Block[];
  profile?: Profile | null;
  covered?: { skill_id: string; name: string; level: string; status: string }[];
}

export type PlanAdjustChoice = 'extend' | 'add_hours' | 'narrow';

export interface PlanAdjustRequest {
  choice: PlanAdjustChoice;
  value?: string | number;
}

export interface BlockHelpResponse {
  worked_example?: string;
  drill_prompt?: string;
}

export interface ProofResponse {
  skills: SkillState[];
  attempts: Attempt[];
  weaknesses: Weakness[];
}

export interface AddResourceRequest {
  skill_id: string;
  url?: string;
  text?: string;
  title?: string;
}

// ---------- UX v3 ----------
export interface UpNext {
  block_id: string;
  title: string;
  module_title: string;
  minutes: number;
}

export interface WeekStrip {
  sprint_index: number;
  sprint_count: number;
  start: string;
  end: string;
  blocks_done: number;
  blocks_total: number;
  minutes_done: number;
  minutes_planned: number;
  next_boundary: string;
}

export interface HomeSummary {
  goal: string;
  provider_label: string;
  week: WeekStrip | null;
  must_proven: number;
  must_total: number;
  open_updates: number;
  queued_updates: number;
  preparing: number;
  up_next: UpNext[];
  streak_days: number;
}

export interface TargetJob {
  posting_id: string;
  title: string;
  company: string;
  url: string;
  status: 'decoding' | 'ready' | 'failed';
  decoded: DecodedPosting | null;
  application: Application | null;
  has_kit: boolean;
  added_at: string | null;
}

export interface OllamaModels {
  models: string[];
  reachable: boolean;
}
