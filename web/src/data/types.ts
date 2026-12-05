// Shapes of the files written by `python -m fg web-export` (fg/web_export.py).
// The site only reads these; it never computes a number of its own.

export type Side = "lifeline" | "rotation" | "poorest_first";
export type Baseline = "rotation" | "poorest_first";
export const BASELINES: Baseline[] = ["rotation", "poorest_first"];

/** 0 lit, 1 trimmed, 2 tripped (own meter), 3 dark (utility) */
export type Status = 0 | 1 | 2 | 3;

export interface Quantiles {
  p10: number;
  p50: number;
  p90: number;
  mean?: number;
}

export interface ScenarioInfo {
  file: string;
  bytes: number;
  gzip_bytes: number;
  shortfall: number;
  pct: number;
  headline_stage: number;
}

export interface StageInfo {
  number: number;
  limit_kw: number;
  words: { en: string; hi: string };
}

export interface Manifest {
  format: number;
  label: string;
  generated: string;
  engine_version: string;
  git_hash: string | null;
  seeds: Record<string, number>;
  demo_event: { meter: string; window_min: number; temp_c: number; start_clock: string; baselines: Baseline[] };
  run_size: Record<"spec" | "tuned", { summers: number; events_per_summer: number; generated: string } | undefined>;
  district: {
    connections: number;
    dts: number;
    low_income_connections: number;
    critical_connections: number;
    feeders: { id: string; name: string; homes: number; shops: number; dts: number; dt_kva: number }[];
  };
  stages: StageInfo[];
  essential_floor_kw: number;
  settings: {
    meter: Record<"spec" | "tuned", { persist_min: number; reconnect_min: number; lockout_min: number; lockout_to_window_end: boolean }>;
    feedback_every_min: number;
    rotation_slot_min: number;
    stagger_min: number;
    soft_landing_min: number;
    soft_limit_kw: number;
    planning_margin: number;
  };
  status_names: Record<string, string>;
  status_meaning: Record<string, string>;
  scenarios: ScenarioInfo[];
}

export interface FeederGeo {
  index: number;
  id: string;
  name: string;
  dt_kva: number;
  bounds: { min_x: number; max_x: number; min_z: number; max_z: number };
  label: [number, number];
  trunk: [number, number][];
  taps: [number, number, number, number][];
}

export interface Layout {
  format: number;
  note: string;
  n_homes: number;
  n_dts: number;
  class_names: string[];
  floor_height: number;
  homes: {
    x: number[];
    z: number[];
    w: number[];
    d: number[];
    rot: number[];
    floors: number[];
    cls: number[];
    feeder: number[];
    dt: number[];
    critical: number[];
  };
  dts: { x: number[]; z: number[]; feeder: number[]; kva: number[] };
  substation: { x: number; z: number };
  feeders: FeederGeo[];
}

export interface Counters {
  lit: number[];
  trimmed: number[];
  tripped: number[];
  dark: number[];
  dark_low_income: number[];
  trimmed_low_income: number[];
}

export interface EventSummary {
  connections_dark_max: number;
  dark_conn_hours: number;
  essential_hours_lost: number;
  low_income_share_of_dark: number;
  target_delivery_blocks: number;
  worst_block_vs_limit: number;
  restart_excess_15min: number;
  dt_over_dt_minutes: number;
  homes_changed_share_by_class: Record<string, number>;
  nuisance_trip_share?: number;
  relay_ops_mean?: number;
}

export interface Appliance {
  group: string;
  words: string;
  rated_kw: number;
  owned: boolean;
  fits_under_limit: boolean;
}

export interface Household {
  home: number;
  class: string;
  feeder: string;
  dt: number;
  critical: boolean;
  usual_evening_kw: number;
  follows_stage_at_start: boolean;
  follows_stage_at_end: boolean;
  stage: number;
  limit_kw: number | null;
  state_names: Record<string, string>;
  events: { minute: number; clock: string; what: string }[];
  trips: number;
  minutes_without_supply: number;
  gave_up_kwh: number;
  rebate_inr: number;
  appliances: Appliance[];
  series: {
    would_draw_kw: number[];
    tries_to_draw_kw: number[];
    draws_kw: number[];
    limit_kw: (number | null)[];
    state: number[];
    meter_display: string[];
  };
  messages: Record<"en" | "hi", { day_before?: string; one_hour_before?: string; receipt: string }>;
  meter_display_same_in_hi: boolean;
}

export interface Cockpit {
  plan_card: {
    shortfall_share: number;
    window: string;
    forecast_demand_kw: number;
    gap_kw: number;
    supply_limit_kw: number;
    merit_order: {
      fix: string;
      shift_kw: number;
      store_kw: number;
      share_target_kw_with_margin: number;
      last_resort_rotation_kw: number;
    };
    dts_per_stage: Record<string, number>;
    headline_stage: number;
    expected_reduction_kw: number;
    homes_never_below_kw: number;
    critical_connections_exempt: number;
  };
  dt_table: {
    dt: number;
    feeder: string;
    feeder_name: string;
    kva: number;
    connections: number;
    usual_evening_kw: number;
    stage_planned: number;
    stage_final: number;
    limit_kw: number | null;
    thermal_tightened: boolean;
  }[];
  commands: { stage: number; dts: number; threshold_kw: number; duration_min: number; signature: string }[];
  headend_results: { accepted: boolean; command_id: string; meters?: number; reason?: string }[];
  dlms_preview: Record<string, unknown>[];
  live: {
    limit_kw: number;
    adjustments: { minute: number; action: string; dts: number; load_vs_limit: number; clock: string }[];
  };
  outcome: EventSummary;
}

export interface Scenario {
  format: number;
  label: string;
  shortfall: number;
  pct: number;
  meter: string;
  minutes: number;
  window: [number, number];
  clock: string[];
  start_clock: string;
  window_min: number;
  limit_kw: number;
  load_kw: Record<Side | "no_event", number[]>;
  status: Record<Side, string>;
  counters: Record<Side, Counters>;
  dt_loading_pct: Record<Side, string>;
  dt_stage: string;
  dt_stage_codes: Record<string, string>;
  stage_by_dt_planned: number[];
  stage_by_dt_final: number[];
  headline_stage: number;
  dark_max_in_event: Record<Side, number>;
  summary: Record<Side, EventSummary>;
  titles: Record<Side, string>;
  cockpit: Cockpit;
  households: Record<string, Household>;
}

export interface Target {
  target: string;
  metric: string;
  quantile: string;
  value: number;
  goal: string;
  met: boolean;
}

export interface MeterResults {
  generated: string;
  runtime_s: number;
  summers: number;
  events_per_summer: number;
  metrics: Record<string, Quantiles>;
  by_shortfall_depth: Record<string, number>[];
  targets: Target[];
}

export interface Results {
  format: number;
  label: string;
  meters: Partial<Record<"spec" | "tuned", MeterResults>>;
}

export interface DepthRow {
  shortfall: number;
  lifeline_dark: number;
  rotation_dark: number;
  poorest_first_dark: number;
  lifeline_low_share: number;
  rotation_low_share: number;
  poorest_first_low_share: number;
  lifeline_worst_block_vs_limit: number;
  lifeline_stages: Record<string, number>;
  lifeline_fallback_kw: number;
}

export interface DepthSweep {
  format: number;
  label: string;
  rows: DepthRow[];
}

export interface FixState {
  hottest_phase_ratio_mean: number;
  hottest_phase_ratio_worst: number;
  neutral_current_a_mean: number;
  loss_kw_mean: number;
  loss_share: number;
  min_voltage_v: number;
  home_steps_below_limit_share: number;
  dt_capacity_usable_share: number;
}

export interface HostingCase {
  R: { homes: number; hosting_kw: number };
  Y: { homes: number; hosting_kw: number };
  B: { homes: number; hosting_kw: number };
  total_kw: number;
  dt_noload_phase_v: number;
  evening_min_voltage_v: number;
  evening_home_steps_below_limit_share: number;
}

export interface Fix {
  format: number;
  label: string;
  dt: { x: number; y: number; kva: number };
  poles: { x: number[]; y: number[]; branch: number[]; parent: number[] };
  homes: {
    x: number[];
    y: number[];
    pole: number[];
    class: string[];
    phase_records: number[];
    phase_true: number[];
    phase_identified: number[];
    phase_after: number[];
    sent_to_lineman: boolean[];
    evening_kw: number[];
  };
  phase_names: string[];
  evening_kw_per_phase: { before: number[]; after: number[] };
  work_order: { home: number; pole: number; from_phase: string; to_phase: string; evening_kw: number }[];
  numbers: {
    homes: number;
    dt_kva: number;
    phase_id_accuracy: number;
    records_accuracy: number;
    sent_to_lineman: number;
    moves: number;
    before: FixState;
    after: FixState;
    change: {
      loss_reduction_share: number;
      neutral_current_reduction_share: number;
      dt_capacity_recovered_share_of_nameplate: number;
      low_voltage_steps_reduction_share: number;
    };
  };
  ageing: {
    dt_kva: number;
    days: number;
    moves: number;
    before: { hours: number; life_hours_used: number; peak_hotspot_c: number; peak_k: number };
    after: { hours: number; life_hours_used: number; peak_hotspot_c: number; peak_k: number };
    ageing_reduction_share: number;
  };
  hosting: {
    today: HostingCase;
    one_tap_lower: HostingCase;
    one_tap_lower_after_rebalancing: HostingCase;
  };
}
