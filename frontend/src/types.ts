export interface MissionInfo {
  mission_id: string;
  target: string;
}

export interface GeometrySeries {
  mission_id: string;
  timestamps: string[];
  positions_au: Record<string, [number, number, number][]>;
  sep_angle_deg: number[];
  light_time_s: number[];
  occluded: boolean[];
  station_visible: boolean[] | Record<string, boolean[]>;
  conjunction_windows: Array<{ start: string; end: string } | [string, string]>;
}

export interface TrackPoint {
  t_h: number;
  time: string;
  r_p05_au: number;
  r_p50_au: number;
  r_p95_au: number;
}

export interface EnsembleTrack {
  ensemble_id: string;
  cme_id: string;
  target: string;
  launch_time: string;
  direction: {
    lon_deg: number | null;
    lat_deg: number | null;
    half_angle_deg: number | null;
  };
  step_h: number;
  track: TrackPoint[];
}

export interface EnsemblePoint {
  index: number;
  arrival_hours: number;
  arrival_time: string;
  arrival_speed_kms: number;
  v0_kms: number;
  w_kms: number;
  gamma_1_per_km: number;
  cme_lon_deg: number;
  cme_lat_deg: number;
  half_angle_deg: number;
  is_hit: boolean;
  is_flank: boolean;
}

export interface EnsembleSummary {
  ensemble_id: string;
  cme_id: string;
  target: string;
  as_of: string;
  n: number;
  seed: number;
  hit_prob: number;
  flank_prob: number;
  quantiles_arrival: Record<string, string>;
  quantiles_speed_kms: Record<string, number>;
  ess: number | null;
  prior_ref: string | null;
  config_version: string;
}

export interface RiskSeries {
  mission_id: string;
  as_of: string;
  config_version: string;
  hours: string[];
  r_total: number[];
  p_geom: number[];
  p_los_cme: number[];
  p_local: number[];
  p_ground: number[];
  r_total_p05?: number[];
  r_total_p95?: number[];
}

export interface JobAssignment {
  job_id: string;
  action: string;
  window_start: string | null;
  window_end: string | null;
  loss_prob: number | null;
  risk_value: number | null;
  high_risk_fallback?: boolean;
}

export interface AcceptedRisk {
  id: string;
  job_id: string;
  scenario: string;
  loss_fraction_min: number;
  ceiling: number;
  extension_hours_needed: number | string;
}

export interface PlanRecord {
  plan_id: string;
  mission_id: string;
  as_of: string;
  status: string;
  created_at: string;
  updated_at: string;
  plan_json: {
    schedule_plan: {
      plan_id: string;
      mission_id: string;
      as_of: string;
      assignments: JobAssignment[];
      total_utility?: number;
    };
    source_tool_call_ids: string[];
    ensemble_ids: string[];
    frozen_plan_id?: string | null;
    accepted_risks?: AcceptedRisk[];
  };
}

export interface RedTeamMatrixRow {
  scenario: string;
  role?: string;
  job_loss_fractions?: Record<string, number>;
  failed_jobs?: string[];
  feasibility?: Record<string, string>;
  alternative_feasible_window?: Record<string, string>;
}

export interface RunEvent {
  run_id: string;
  seq: number;
  agent: string;
  state: string;
  input_hash: string;
  output: Record<string, unknown>;
  tool_call_ids: string[];
  duration_ms: number;
  created_at: string;
}

export interface RunPayload {
  run_id: string;
  status: string;
  result: {
    status: string;
    plan_id?: string;
    rendered_brief?: string;
    raw_brief?: string;
    accepted_risks?: AcceptedRisk[];
    why_no_revision_helped?: string;
    redteam?: {
      passed: boolean;
      only_unavoidable?: boolean;
      failures?: string[];
      failures_summary?: string;
      accepted_risks?: AcceptedRisk[];
      matrix?: RedTeamMatrixRow[];
    };
    verifier?: {
      passed: boolean;
      violations?: string[];
    };
  };
  events: RunEvent[];
}

export interface ToolCallRecord {
  tool_call_id: string;
  plan_id: string | null;
  tool_name: string;
  as_of: string;
  inputs: Record<string, unknown>;
  outputs: Record<string, unknown>;
  output_hash: string;
  status: string;
  duration_ms: number;
  created_at: string;
}

export interface PlanDiffEntry {
  action?: string | null;
  window_start?: string | null;
  window_end?: string | null;
  loss_prob?: number | null;
  risk_value?: number | null;
}

export interface PlanDiffResult {
  plan_id: string;
  against: string;
  changed_jobs: Array<{
    job_id: string;
    before: PlanDiffEntry;
    after: PlanDiffEntry;
  }>;
  added_jobs: string[];
  removed_jobs: string[];
  newly_infeasible: string[];
}

export interface ResultsPayload {
  has_final_2024: boolean;
  message: string;
  files: Array<{ filename: string; format: string; content: unknown }>;
  limitations: string[];
}

export interface ObservedShock {
  id: string;
  location: string;
  event_time: string;
  submission_time: string;
}

export interface BodyStateEntry {
  position_au: [number, number, number];
  distance_sun_au: number;
  speed_kms: number;
}

export interface BodiesStatePayload {
  as_of: string;
  bodies: Record<string, BodyStateEntry>;
  earth_mars_distance_au: number;
  earth_mars_light_time_s: number;
}

export interface CmeItem {
  activity_id: string;
  start_time: string;
  submission_time: string | null;
  latest_analysis?: {
    speed?: number | null;
    half_angle?: number | null;
    longitude?: number | null;
    latitude?: number | null;
  } | null;
  enlil_estimates?: Array<{
    estimated_shock_arrival_time?: string | null;
    impact_list?: Array<{ location?: string; arrivalTime?: string }>;
  }>;
  linked_shocks?: Array<{
    activity_id: string;
    location: string;
    event_time: string;
    submission_time?: string | null;
  }>;
}

export interface ClockBundle {
  clock: string;
  obs_mode: string;
  obs_latency_h: number;
  bodies_state?: BodiesStatePayload;
  cmes: { obs_mode: string; cmes: CmeItem[]; count: number };
  ensemble: EnsembleSummary;
  track: EnsembleTrack;
  points: { ensemble_id: string; count: number; total_members: number; points: EnsemblePoint[] };
  risk: Record<string, { risk: RiskSeries }>;
  plan: PlanRecord;
  diff_vs_prior?: PlanDiffResult;
  run: RunPayload;
}

export interface DemoManifest {
  cme_id: string;
  session_id: string;
  obs_mode: string;
  obs_latency_h: number;
  clocks: Array<{ id: string; clock: string; label: string }>;
  observed_shocks: ObservedShock[];
  prior_ensemble_id: string;
  posterior_ensemble_id: string;
}
