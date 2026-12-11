import type { DetectorHealth } from "./shell/detectorHealth";

export type PriorityLevel = "Critical" | "High" | "Medium" | "Low" | "Unscored";

export type CaseStatus =
  | "open"
  | "acknowledged"
  | "investigating"
  | "false_positive"
  | "escalated"
  | "closed";

export type BriefStatus = "not_requested" | "pending" | "ready" | "failed";

export interface Alert {
  alert_id: string;
  run_id: string;
  event_id: string;
  priority: PriorityLevel;
  score: number | null;
  policy_version: string;
  case_status: CaseStatus;
  brief_status: BriefStatus;
  created_at_ms: number;
  updated_at_ms: number;
  flow_features?: Record<string, any>;
}

export interface BriefResult {
  job_id: string;
  alert_id: string;
  run_id: string;
  event_id: string;
  status: "success" | "failure";
  schema_version: string;
  summary: string;
  checklist: string[];
  uncertainty?: string;
  source_references: string[];
  error_code?: string;
  model_version?: string;
  prompt_version?: string;
  corpus_version?: string;
  index_version?: string;
  created_at_ms: number;
}

export interface SystemHealth {
  status: string;
  service: string;
  version: string;
  database: string;
  model_version: string;
  policy_version: string;
  policy_mode?: string;
  timestamp_ms: number;
  ml_adapter?: string;
  event_schema_validation?: boolean;
  brief_worker?: { mode?: string; generator?: string; llm_real?: boolean } | string;
  limits?: { max_body_bytes: number; max_batch_events: number; ingest_rate_per_s: number; brief_queue_max: number };
  // F13: trạng thái detector từ monitor-status.v1; ngoài contract catalog, chỉ để hiện banner.
  detector_health?: DetectorHealth;
}

// GET /api/v1/alerts/{id}/feature-deviation: vị trí của flow so với dải p10-p90 của train.
// Không phải đóng góp của model và không phải ngưỡng tấn công.
export type DeviationSide = "below_p10" | "within" | "above_p90";

export interface FeatureDeviationRow {
  feature: string;
  value: number;
  p10: number;
  p50: number | null;
  p90: number;
  scale: number;
  degenerate_band: boolean;
  width_floored: boolean;
  side: DeviationSide;
  deviation: number;
  u_value: number;
  u_p50: number | null;
  u_p90: number;
  clipped: "low" | "high" | null;
}

export interface FeatureDeviation {
  alert_id: string;
  run_id: string;
  event_id: string;
  top: FeatureDeviationRow[];
  axis: { u_min: number; u_max: number; unit: string };
  summary: {
    reference_features: number;
    evaluated: number;
    outside_band: number;
    missing: string[];
    invalid: string[];
  };
  reference: { schema: string; split: string; train_rows: number | null; source_sha256: string };
}
