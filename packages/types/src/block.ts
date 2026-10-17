/**
 * Blocks, Method Cards and paper intake — implementation_plan.md §2–§3.
 * Python mirror (source of truth for the intake API): services/common/are_types/{block,intake}.py
 */

import type { DataTypeName } from './data';

// ─── Block contract (plugin manifest v3, kind: "block") ──────────────────────

export interface PortSpec {
  name: string;
  type: DataTypeName;
  /** Metadata the input must satisfy, e.g. { modality: "CT", spacing_mm: [1.5,1.5,1.5] } */
  constraints?: Record<string, unknown>;
  doc?: string;
  optional?: boolean;
}

export interface ParamSpec {
  name: string;
  type: 'int' | 'float' | 'bool' | 'string' | 'enum';
  default?: unknown;
  range?: [number, number];
  choices?: string[];
  doc?: string;
  /** Where the parameter / default came from, e.g. "paper §4.2" or "infer.py:31" */
  evidence?: string;
}

export type TrustLevel = 'reproduced' | 'example' | 'smoke' | 'reimplemented' | 'modified' | 'unverified';

export type RuntimeTier = 'container' | 'wasm' | 'e2b' | 'core';

export interface BlockRuntime {
  tier: RuntimeTier;
  image?: string;
  gpu?: { min_vram_gb?: number };
  cpu_fallback?: boolean;
  /** Run phase is always network-off (implementation_plan.md §7) */
  network: 'none';
}

export interface BlockSource {
  paper?: { arxiv?: string; doi?: string; title?: string };
  repo?: { url: string; commit: string };
  /** weight files in the image, fingerprinted when the block was wrapped (file under /opt/block/weights, bytes as text) */
  weights?: { uri?: string; file?: string; bytes?: string; sha256?: string; license?: string }[];
}

export interface BlockLicense {
  code?: string;
  weights?: string;
  commercial_use?: boolean | null;
}

export interface BlockManifest {
  kind: 'block';
  id: string;
  name: string;
  version: string;
  source: BlockSource;
  inputs: PortSpec[];
  outputs: PortSpec[];
  params: ParamSpec[];
  runtime: BlockRuntime;
  trust: { level: TrustLevel; report?: string; adapter?: string; summary?: string; verified_at?: string; edited_at?: string };
  license: BlockLicense;
  method_card?: string;
}

/** One verification level of a block (S5): L0 synthetic smoke test, L1 the repository's own example. */
export interface VerificationLevel {
  level: 'L0' | 'L1' | 'L2';
  status: 'pass' | 'fail' | 'ran' | 'skipped';
  detail: string;
  seconds: number;
  /** L1 against the repository's ground truth: Dice per ground-truth file (null when no output matched it), or precision, recall and box counts for detections. */
  measured?: Record<string, number | null>;
}

/** verification.json of a registered block (services/blocks/wrap.py). */
export interface BlockVerification {
  levels?: VerificationLevel[];
  trust?: TrustLevel;
  image?: string;
  commit?: string;
  adapter?: string;
  backend?: string;
  notes?: string[];
  example?: { inputs: Record<string, string>; expected: Record<string, string> } | null;
  verified_at?: string;
  /** further checks on the user's data: L2, domain shift, spot-check (shape in components/library/BlockChecks.tsx) */
  checks?: Record<string, unknown>;
}

/** A stage of a build or wrap job (services/blocks/stages.py); times are seconds since the epoch. */
export interface JobStage {
  key: string; label: string; state: 'pending' | 'running' | 'done' | 'failed' | 'skipped'; detail: string | null;
  started: number | null; finished: number | null;
}

/** Wrapping a built image as a verified block, or re-verifying one (Python: are_types/block.py WrapJob). */
export interface WrapJob {
  id: string;
  mode: 'wrap' | 'verify' | 'check';
  /** mode 'check': a further check on the user's data (services/blocks/checks.py) */
  check?: { kind: 'l2' | 'shift' | 'spot'; folder: string | null; truth: string | null; reported: string | null; files: number | null } | null;
  image: string;
  intake_job_id: string | null;
  build_id: string | null;
  block_id: string | null;
  status: 'queued' | 'running' | 'done' | 'failed';
  stage: 'queued' | 'inspecting' | 'writing' | 'verifying' | 'repairing' | 'registering' | 'done' | 'failed';
  attempts: number;
  backend: string;
  trust: TrustLevel | null;
  verification: BlockVerification | null;
  log: { t: number; text: string }[];
  /** absent on jobs from before stages were recorded */
  stages?: JobStage[];
  error: string | null;
  created_at: string;
  updated_at: string;
}

// ─── Evidence ────────────────────────────────────────────────────────────────

export type EvidenceSource = 'paper' | 'readme' | 'code' | 'model_card' | 'metadata';

export interface Evidence {
  source: EvidenceSource;
  /** "p.4", "README.md:30", "infer.py:88", "arXiv API" */
  loc: string;
  quote: string;
  /** True only if the quote was found verbatim (whitespace-normalised) in the source text */
  verified: boolean;
}

export type Confidence = 'high' | 'medium' | 'low' | 'unknown';

export interface Evidenced<T> {
  /** null when no verified evidence supports a value — never a silent guess */
  value: T | null;
  evidence: Evidence[];
  confidence: Confidence;
  /** What the extractor proposed when its evidence could not be verified */
  unverified_value?: T | null;
}

// ─── Paper intake ────────────────────────────────────────────────────────────

export interface PaperMeta {
  title: string;
  authors: string[];
  year?: number | null;
  venue?: string | null;
  abstract?: string | null;
  arxiv_id?: string | null;
  doi?: string | null;
  url?: string | null;
  pdf_url?: string | null;
}

export interface RepoRef {
  url: string;
  owner: string;
  repo: string;
  default_branch?: string | null;
  commit?: string | null;
  license?: string | null;
  stars?: number | null;
  found_via: string;
}

export type WeightHost = 'huggingface' | 'github-release' | 'zenodo' | 'gdrive' | 'dropbox' | 'other';

export interface WeightRef {
  uri: string;
  host: WeightHost;
  license?: string | null;
  gated?: boolean;
  found_via: string;
}

export type AvailabilityStatus = 'found' | 'missing' | 'gated' | 'manual' | 'unknown';

export interface Availability<T> {
  status: AvailabilityStatus;
  items: T[];
  notes: string[];
}

export interface PortContract {
  name: string;
  type?: DataTypeName | null;
  format?: string | null;
  constraints: Record<string, string>;
  preprocessing: string[];
}

export interface MetricClaim {
  name: string;
  value: string;
  dataset?: string | null;
  reference?: string | null;
}

export interface EntryPoint {
  path: string;
  kind: 'cli' | 'function' | 'notebook' | 'docker' | 'console_script';
  symbol?: string | null;
  line?: number | null;
}

export interface HardwareNeeds {
  gpu_required?: boolean | null;
  min_vram_gb?: number | null;
  notes?: string | null;
}

export interface MethodCard {
  paper: PaperMeta;
  task: Evidenced<string>;
  modality: Evidenced<string>;
  inputs: Evidenced<PortContract[]>;
  outputs: Evidenced<PortContract[]>;
  params: Evidenced<ParamSpec[]>;
  reported_metrics: Evidenced<MetricClaim[]>;
  hardware: Evidenced<HardwareNeeds>;
  entry_points: Evidenced<EntryPoint[]>;
  training_data: Evidenced<string>;
  limitations: Evidenced<string[]>;
  extractor: string;
}

export type Verdict = 'ready' | 'partial' | 'blocked';

/** S1b web research suggestion: `verified` = the host found `quote` and `url` on `source_url` itself. */
export interface WebFinding {
  kind: 'code' | 'weights' | 'example_data';
  url: string;
  quote: string;
  source_url: string;
  verified: boolean;
  note?: string | null;
}

export interface ReadinessReport {
  query: string;
  paper?: PaperMeta | null;
  code: Availability<RepoRef>;
  weights: Availability<WeightRef>;
  example_data: Availability<string>;
  licenses: { code?: string | null; weights?: string | null; notes: string[] };
  compute: { framework?: string | null; gpu_likely?: boolean | null; est_vram_gb?: number | null };
  verdict: Verdict;
  blockers: string[];
  notes: string[];
  web_findings: WebFinding[];
  elapsed_s: number;
}

export type IntakeStage = 'resolving' | 'researching' | 'understanding';
export type StageState = 'pending' | 'running' | 'done' | 'failed' | 'skipped';

export interface IntakeJob {
  id: string;
  query: string;
  status: 'queued' | 'running' | 'done' | 'failed';
  stages: { name: IntakeStage; state: StageState; detail?: string | null; elapsed_s?: number | null }[];
  readiness?: ReadinessReport | null;
  method_card?: MethodCard | null;
  error?: string | null;
  created_at: string;
  updated_at: string;
}

// ─── Sandboxed builds (P2; Python source of truth: services/common/are_types/block.py BuildJob) ─

export type BuildStatus = 'queued' | 'running' | 'built' | 'failed' | 'blocked' | 'unavailable';

export interface BuildHost {
  host: string;
  allowed: boolean;
  count: number;
  reason?: string | null;
}

export interface BuildAttempt {
  n: number;
  base_image: string;
  ok: boolean;
  log_tail: string;
  repair?: string;
}

export interface BuildResultPayload {
  status: Exclude<BuildStatus, 'queued' | 'running'>;
  image: string | null;
  env_spec: string | null;
  attempts: BuildAttempt[];
  repairs: string[];
  hosts: BuildHost[];
  lockfile: string;
  weights: { files?: { path: string; url: string; size: number; sha256: string }[]; skipped?: { uri: string; reason: string }[]; error?: string };
  scan: { verdict?: 'safe' | 'review' | 'unsafe' | 'skipped'; files?: { path: string; verdict: string; dangerous: string[]; unknown: string[] }[]; error?: string };
  /** Post-build import check in the run sandbox (no network): core modules that failed to import. */
  smoke?: { modules?: string[]; failed?: Record<string, string>; status?: string };
  notes: string[];
  duration_s: number;
}

export interface BuildJob {
  id: string;
  intake_job_id: string;
  block_id: string;
  status: BuildStatus;
  repo_url: string;
  commit: string;
  weights: string[];
  gpu: boolean;
  result?: BuildResultPayload | null;
  stages?: JobStage[];
  error?: string | null;
  created_at: string;
  updated_at: string;
}

export interface SandboxStatus {
  container_runtime: boolean;
  engine: 'podman' | 'docker' | null;
  running: boolean;
  gpu: boolean;
}
