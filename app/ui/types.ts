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
}

export interface ReadinessStatus {
  ready: boolean;
  checks: Record<string, boolean>;
}

export interface MetricsSnapshot {
  durable?: {
    events_total?: number;
    predictions_by_status?: Record<string, number>;
    ml_errors_by_code?: Record<string, number>;
    alerts_total?: number;
    alerts_by_priority?: Record<string, number>;
    alerts_by_brief_status?: Record<string, number>;
    alerts_by_case_status?: Record<string, number>;
    analyst_actions_by_type?: Record<string, number>;
    audit_by_event_type?: Record<string, number>;
    brief_queue?: {
      depth?: number;
      oldest_active_age_s?: number | null;
      terminal_errors?: Record<string, number>;
      jobs?: Record<string, number>;
    };
  };
  process?: {
    since_ms?: number;
    counters?: Record<string, number>;
  };
}

export interface AuditLogEntry {
  audit_id?: string;
  event_type: string;
  entity_id: string;
  user_id?: string;
  timestamp_ms?: number;
  details?: Record<string, unknown>;
}

export interface SystemStatusDetail extends SystemHealth {
  policy_mode?: string;
  policy_validated?: boolean;
  brief_worker?: {
    mode?: string;
    generator?: string;
    llm_real?: boolean;
    config_error?: string | null;
    prompt_version?: string;
    budget?: {
      calls_used?: number;
      tokens_used?: number;
      cost_used_usd?: number;
      rejected_calls?: number;
      policy?: { max_calls?: number | null };
    };
    queue?: {
      worker_threads_running?: boolean;
      max_attempts?: number;
      lease_s?: number;
      deadline_s?: number;
    };
  };
}

export interface RunSummary {
  run_id: string;
  total_events: number;
  alert_count: number;
  unscored_count: number;
  last_event_at_ms: number;
}

export interface RunEventPrediction {
  status: string;
  score: number | null;
  binary_prediction: number | null;
  model_version: string | null;
  preprocessing_version?: string | null;
  feature_schema_version?: string | null;
  error_code: string | null;
}

export interface RunEventItem {
  seq: number;
  event_id: string;
  received_at_ms: number;
  schema_version: string;
  state: string;
  alert_id: string | null;
  priority: PriorityLevel | null;
  policy_version: string | null;
  prediction: RunEventPrediction | null;
  features: Record<string, unknown>;
}

export interface RunEventsResponse {
  run_id: string;
  items: RunEventItem[];
  next_cursor: string | null;
}
