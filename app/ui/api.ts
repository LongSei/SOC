import type { Alert, BriefResult, CaseStatus, PriorityLevel, SystemHealth } from "./types";

const BASE_URL = "";

export async function fetchHealth(): Promise<SystemHealth> {
  const res = await fetch(`${BASE_URL}/health`);
  if (!res.ok) throw new Error("Health check failed");
  return res.json();
}

export async function fetchAlerts(params?: {
  priority?: PriorityLevel;
  case_status?: CaseStatus;
  limit?: number;
}): Promise<Alert[]> {
  const query = new URLSearchParams();
  if (params?.priority) query.set("priority", params.priority);
  if (params?.case_status) query.set("case_status", params.case_status);
  if (params?.limit) query.set("limit", params.limit.toString());

  const res = await fetch(`${BASE_URL}/api/v1/alerts?${query.toString()}`);
  if (!res.ok) throw new Error("Failed to fetch alerts");
  return res.json();
}

export async function fetchAlert(alertId: string): Promise<Alert> {
  const res = await fetch(`${BASE_URL}/api/v1/alerts/${alertId}`);
  if (!res.ok) throw new Error(`Failed to fetch alert ${alertId}`);
  return res.json();
}

export async function fetchAlertBrief(alertId: string): Promise<BriefResult | null> {
  const res = await fetch(`${BASE_URL}/api/v1/alerts/${alertId}/brief`);
  if (res.status === 404) return null;
  if (!res.ok) throw new Error("Failed to fetch brief");
  return res.json();
}

export async function submitAnalystAction(
  alertId: string,
  action: "acknowledge" | "escalate" | "false_positive" | "close",
  reason: string,
  userId: string = "soc-analyst-c"
): Promise<Alert> {
  const res = await fetch(`${BASE_URL}/api/v1/alerts/${alertId}/actions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, reason, user_id: userId }),
  });
  if (!res.ok) throw new Error("Failed to record action");
  return res.json();
}

export async function sendSimulatedEvent(): Promise<Alert> {
  const dummyEvent = {
    run_id: "demo-run-ui",
    event_id: `flow-${Date.now().toString().slice(-4)}`,
    schema_version: "1.0.0",
    replay_timestamp: new Date().toISOString(),
    features: {
      dur: 0.000025,
      proto: "tcp",
      service: "http",
      state: "FIN",
      spkts: 6,
      dpkts: 4,
      sbytes: 680,
      dbytes: 1420,
      sttl: Math.random() > 0.4 ? 254 : 64,
      ct_dst_src_ltm: Math.floor(Math.random() * 40) + 1,
    },
  };

  const res = await fetch(`${BASE_URL}/api/v1/events`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(dummyEvent),
  });
  if (!res.ok) throw new Error("Failed to ingest test event");
  return res.json();
}
