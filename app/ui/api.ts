import type {
  Alert,
  AuditLogEntry,
  BriefResult,
  CaseStatus,
  MetricsSnapshot,
  PriorityLevel,
  ReadinessStatus,
  RunEventsResponse,
  RunSummary,
  SystemHealth,
  SystemStatusDetail,
} from "./types";

const BASE_URL = "";

// Không có key trong bundle: dashboard dùng cookie phiên HttpOnly do server đặt (POST /api/v1/session).
export class AuthRequiredError extends Error {
  constructor() {
    super("AUTH_REQUIRED");
  }
}

function ensureAuthorized(res: Response): Response {
  if (res.status === 401) throw new AuthRequiredError();
  if (res.status === 403) throw new Error("Tài khoản không có quyền cho thao tác này");
  return res;
}

export interface SessionInfo {
  user_id: string;
  roles: string[];
  auth_mode: string;
}

export async function fetchSession(): Promise<SessionInfo> {
  const res = ensureAuthorized(await fetch(`${BASE_URL}/api/v1/session`));
  if (!res.ok) throw new Error("Session check failed");
  return res.json();
}

export async function login(token: string): Promise<SessionInfo> {
  const res = await fetch(`${BASE_URL}/api/v1/session`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token }),
  });
  if (res.status === 401) throw new Error("Token không hợp lệ");
  if (res.status === 403) throw new Error("Token không có quyền reader/analyst");
  if (!res.ok) throw new Error("Đăng nhập thất bại");
  return res.json();
}

export async function logout(): Promise<void> {
  await fetch(`${BASE_URL}/api/v1/session`, { method: "DELETE" });
}

// /health chỉ còn liveness công khai; trạng thái chi tiết cần quyền reader (issue #36).
export async function fetchHealth(): Promise<SystemHealth> {
  const res = ensureAuthorized(await fetch(`${BASE_URL}/api/v1/status`));
  if (!res.ok) throw new Error("Health check failed");
  return res.json();
}

export async function fetchReady(): Promise<ReadinessStatus> {
  const res = await fetch(`${BASE_URL}/ready`);
  return res.json();
}

export async function fetchMetrics(): Promise<MetricsSnapshot> {
  const res = ensureAuthorized(await fetch(`${BASE_URL}/api/v1/metrics`));
  if (!res.ok) throw new Error("Metrics fetch failed");
  return res.json();
}

export interface AlertQuery {
  priority?: PriorityLevel;
  case_status?: CaseStatus;
  limit?: number;
  offset?: number;
}

function alertQueryString(params?: AlertQuery): string {
  const query = new URLSearchParams();
  if (params?.priority) query.set("priority", params.priority);
  if (params?.case_status) query.set("case_status", params.case_status);
  if (params?.limit) query.set("limit", params.limit.toString());
  if (params?.offset) query.set("offset", params.offset.toString());
  return query.toString();
}

export async function fetchAlerts(params?: AlertQuery): Promise<Alert[]> {
  return (await fetchAlertsPage(params)).items;
}

// Một trang alert kèm tổng số khớp bộ lọc (header X-Total-Count) để UI biết danh sách bị cắt.
export async function fetchAlertsPage(
  params?: AlertQuery
): Promise<{ items: Alert[]; total: number | null }> {
  const res = ensureAuthorized(await fetch(`${BASE_URL}/api/v1/alerts?${alertQueryString(params)}`));
  if (!res.ok) throw new Error("Failed to fetch alerts");
  const header = res.headers.get("X-Total-Count");
  const parsed = header === null ? NaN : Number.parseInt(header, 10);
  return { items: await res.json(), total: Number.isFinite(parsed) ? parsed : null };
}

export interface AlertCounts {
  total: number;
  by_priority: Record<string, number>;
  by_case_status: Record<string, number>;
  by_brief_status: Record<string, number>;
}

// Số đếm thật từ backend cho thẻ tổng số (không dùng độ dài một trang danh sách).
export async function fetchAlertCounts(): Promise<AlertCounts> {
  const res = ensureAuthorized(await fetch(`${BASE_URL}/api/v1/alerts/count`));
  if (!res.ok) throw new Error("Failed to fetch alert counts");
  return res.json();
}

export async function fetchAlert(alertId: string): Promise<Alert> {
  const res = ensureAuthorized(await fetch(`${BASE_URL}/api/v1/alerts/${alertId}`));
  if (!res.ok) throw new Error(`Failed to fetch alert ${alertId}`);
  return res.json();
}

export async function fetchAlertBrief(alertId: string): Promise<BriefResult | null> {
  const res = ensureAuthorized(await fetch(`${BASE_URL}/api/v1/alerts/${alertId}/brief`));
  if (res.status === 404) return null;
  if (!res.ok) throw new Error("Failed to fetch brief");
  return res.json();
}

export async function submitAnalystAction(
  alertId: string,
  action: "acknowledge" | "escalate" | "false_positive" | "close",
  reason: string
): Promise<Alert> {
  // user_id không gửi: server ghi audit theo identity của phiên đăng nhập.
  const res = ensureAuthorized(
    await fetch(`${BASE_URL}/api/v1/alerts/${alertId}/actions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, reason }),
    })
  );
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
  ensureAuthorized(res);
  if (!res.ok) throw new Error("Failed to ingest test event");
  return res.json();
}

export async function fetchRuns(limit = 50): Promise<RunSummary[]> {
  const res = ensureAuthorized(await fetch(`${BASE_URL}/api/v1/runs?limit=${limit}`));
  if (!res.ok) throw new Error("Failed to fetch runs");
  const data = await res.json();
  return Array.isArray(data?.items) ? data.items : [];
}

export async function fetchRunEvents(
  runId: string,
  params?: { limit?: number; cursor?: string | null }
): Promise<RunEventsResponse> {
  const qs = new URLSearchParams();
  qs.set("limit", String(params?.limit ?? 100));
  if (params?.cursor) qs.set("cursor", params.cursor);
  const res = ensureAuthorized(
    await fetch(`${BASE_URL}/api/v1/runs/${encodeURIComponent(runId)}/events?${qs.toString()}`)
  );
  if (!res.ok) throw new Error(`Failed to fetch events for run ${runId}`);
  return res.json();
}

export async function fetchStatusDetail(): Promise<SystemStatusDetail> {
  const res = ensureAuthorized(await fetch(`${BASE_URL}/api/v1/status`));
  if (!res.ok) throw new Error("Failed to fetch system status");
  return res.json();
}

export async function fetchAuditLogs(params?: {
  entity_id?: string;
  limit?: number;
}): Promise<AuditLogEntry[]> {
  const qs = new URLSearchParams();
  qs.set("limit", String(params?.limit ?? 30));
  if (params?.entity_id) qs.set("entity_id", params.entity_id);
  const res = ensureAuthorized(await fetch(`${BASE_URL}/api/v1/audit?${qs.toString()}`));
  if (!res.ok) throw new Error("Failed to fetch audit logs");
  return res.json();
}
