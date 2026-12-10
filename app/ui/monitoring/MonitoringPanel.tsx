import React, { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { fetchAuditLogs, fetchRuns, fetchStatusDetail } from "../api";
import type { Alert, AuditLogEntry, MetricsSnapshot, ReadinessStatus, RunSummary, SystemStatusDetail } from "../types";

interface MonitoringPanelProps {
  ready: ReadinessStatus | null;
  metrics: MetricsSnapshot | null;
  alerts: Alert[];
  onRefreshParent: () => void;
}

interface Slice {
  label: string;
  value: number;
  color: string;
}

function RingChart({
  title,
  centerMain,
  centerSub,
  slices,
}: {
  title: string;
  centerMain: string;
  centerSub: string;
  slices: Slice[];
}) {
  const total = slices.reduce((s, x) => s + x.value, 0);
  const r = 46;
  const c = 2 * Math.PI * r;
  let offset = 0;

  return (
    <div className="bg-surface border border-line rounded-xl p-5 shadow-sm flex flex-col gap-4">
      <div className="text-sm font-semibold text-ink">{title}</div>
      <div className="flex items-center gap-6">
        <div className="relative w-32 h-32 shrink-0">
          <svg viewBox="0 0 120 120" className="w-32 h-32 -rotate-90">
            <circle cx="60" cy="60" r={r} fill="none" stroke="#e2e8f0" strokeWidth="14" />
            {total > 0 &&
              slices
                .filter((s) => s.value > 0)
                .map((s) => {
                  const len = (s.value / total) * c;
                  const seg = (
                    <circle
                      key={s.label}
                      cx="60"
                      cy="60"
                      r={r}
                      fill="none"
                      stroke={s.color}
                      strokeWidth="14"
                      strokeDasharray={`${len} ${c - len}`}
                      strokeDashoffset={-offset}
                    >
                      <title>{`${s.label}: ${s.value}`}</title>
                    </circle>
                  );
                  offset += len;
                  return seg;
                })}
          </svg>
          <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
            <span className="text-xl font-bold font-mono text-ink leading-none">{centerMain}</span>
            <span className="text-[11px] text-muted mt-1">{centerSub}</span>
          </div>
        </div>

        <div className="flex-1 grid grid-cols-1 gap-2">
          {slices.map((s) => (
            <div key={s.label} className="flex items-center justify-between text-xs">
              <span className="flex items-center gap-2 text-ink">
                <span className="w-2.5 h-2.5 rounded-full" style={{ backgroundColor: s.color }} />
                {s.label}
              </span>
              <span className="font-mono font-semibold text-ink tabular-nums">{s.value}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function RunAreaChart({ runs }: { runs: RunSummary[] }) {
  const ordered = [...runs].reverse();
  const w = 520;
  const h = 190;
  const padL = 32;
  const padR = 12;
  const padT = 14;
  const padB = 22;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;
  const maxVal = Math.max(1, ...ordered.map((r) => r.total_events));

  const toX = (i: number) =>
    ordered.length <= 1 ? padL + plotW / 2 : padL + (i / (ordered.length - 1)) * plotW;
  const toY = (v: number) => padT + plotH - (v / maxVal) * plotH;

  const eventPts = ordered.map((r, i) => `${toX(i)},${toY(r.total_events)}`).join(" ");
  const alertPts = ordered.map((r, i) => `${toX(i)},${toY(r.alert_count)}`).join(" ");
  const eventArea =
    ordered.length > 0
      ? `${padL},${padT + plotH} ${eventPts} ${toX(ordered.length - 1)},${padT + plotH}`
      : "";

  return (
    <div className="bg-surface border border-line rounded-xl p-5 shadow-sm flex flex-col gap-3">
      <div className="flex items-center justify-between">
        <span className="text-sm font-semibold text-ink">Traffic & Alerts ({ordered.length} Runs)</span>
        <div className="flex items-center gap-4 text-xs text-muted">
          <span className="flex items-center gap-1.5">
            <span className="w-3 h-1 rounded bg-blue-600 inline-block" /> Events
          </span>
          <span className="flex items-center gap-1.5">
            <span className="w-3 h-1 rounded bg-red-600 inline-block" /> Alerts
          </span>
        </div>
      </div>

      {ordered.length === 0 ? (
        <div className="h-44 flex items-center justify-center text-xs text-muted">No run data</div>
      ) : (
        <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-48">
          {[0, 0.5, 1].map((r) => {
            const v = Math.round(maxVal * r);
            const y = toY(v);
            return (
              <g key={r}>
                <line x1={padL} y1={y} x2={w - padR} y2={y} stroke="#e2e8f0" strokeDasharray="3 3" />
                <text x={padL - 6} y={y + 3} textAnchor="end" fontSize="10" fill="#64748b">
                  {v}
                </text>
              </g>
            );
          })}

          <polygon points={eventArea} fill="#2563eb" fillOpacity="0.08" />
          <polyline fill="none" stroke="#2563eb" strokeWidth="2.5" strokeLinejoin="round" points={eventPts} />
          <polyline fill="none" stroke="#dc2626" strokeWidth="2.5" strokeLinejoin="round" points={alertPts} />

          {ordered.map((r, i) => (
            <g key={r.run_id}>
              <circle cx={toX(i)} cy={toY(r.total_events)} r="3.5" fill="#2563eb">
                <title>{`${r.run_id}: ${r.total_events} events`}</title>
              </circle>
              <circle cx={toX(i)} cy={toY(r.alert_count)} r="3.5" fill="#dc2626">
                <title>{`${r.run_id}: ${r.alert_count} alerts`}</title>
              </circle>
            </g>
          ))}

          <text x={padL} y={h - 4} fontSize="10" fill="#64748b">
            Older
          </text>
          <text x={w - padR} y={h - 4} textAnchor="end" fontSize="10" fill="#64748b">
            Latest
          </text>
        </svg>
      )}
    </div>
  );
}

const CHECK_LABELS: Record<string, string> = {
  database_writable: "Database",
  event_schema_loaded: "Schema",
  credentials_configured: "Auth",
  ml_adapter_loaded: "ML Model",
  brief_workers_running: "Workers",
};

export function MonitoringPanel({ ready, metrics, onRefreshParent }: MonitoringPanelProps) {
  const [statusDetail, setStatusDetail] = useState<SystemStatusDetail | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [audits, setAudits] = useState<AuditLogEntry[]>([]);
  const [showAudit, setShowAudit] = useState(false);
  const [loading, setLoading] = useState(false);

  const loadExtra = async () => {
    setLoading(true);
    try {
      const [statusRes, runsRes, auditRes] = await Promise.all([
        fetchStatusDetail().catch(() => null),
        fetchRuns(12).catch(() => []),
        fetchAuditLogs({ limit: 20 }).catch(() => []),
      ]);
      if (statusRes) setStatusDetail(statusRes);
      setRuns(runsRes);
      setAudits(auditRes);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadExtra();
  }, []);

  const durable = metrics?.durable;
  const eventsTotal = durable?.events_total ?? 0;
  const alertsTotal = durable?.alerts_total ?? 0;
  const priorityMap = durable?.alerts_by_priority ?? {};
  const briefMap = durable?.alerts_by_brief_status ?? {};
  const caseMap = durable?.alerts_by_case_status ?? {};
  const queueDepth = durable?.brief_queue?.depth ?? 0;

  const flagPct = eventsTotal > 0 ? `${((alertsTotal / eventsTotal) * 100).toFixed(1)}%` : "0%";
  const briefReady = briefMap.ready ?? 0;
  const briefReadyPct = alertsTotal > 0 ? `${Math.round((briefReady / alertsTotal) * 100)}%` : "0%";
  const fpCount = caseMap.false_positive ?? 0;
  const fpPct = alertsTotal > 0 ? `${((fpCount / alertsTotal) * 100).toFixed(1)}%` : "0%";

  const callsUsed = statusDetail?.brief_worker?.budget?.calls_used ?? 0;
  const maxCalls = statusDetail?.brief_worker?.budget?.policy?.max_calls ?? 50;
  const budgetPct = maxCalls > 0 ? Math.min(100, Math.round((callsUsed / maxCalls) * 100)) : 0;

  return (
    <div className="space-y-4">
      {/* Compact Health & Controls Strip */}
      <div className="bg-surface border border-line rounded-xl px-4 py-3 shadow-sm flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          {Object.entries(ready?.checks ?? {}).map(([k, ok]) => (
            <span
              key={k}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border ${
                ok ? "bg-good-bg/60 border-good-bd text-good" : "bg-bad-bg border-bad-bd text-bad"
              }`}
            >
              <span className={`w-2 h-2 rounded-full ${ok ? "bg-emerald-500" : "bg-red-500"}`} />
              {CHECK_LABELS[k] ?? k}
            </span>
          ))}
        </div>

        <div className="flex items-center gap-3">
          <div className="hidden sm:flex items-center gap-2 text-xs text-muted">
            <span>LLM</span>
            <div className="w-24 h-2 rounded-full bg-structure overflow-hidden">
              <div className="h-full bg-accent rounded-full" style={{ width: `${budgetPct}%` }} />
            </div>
            <span className="font-mono text-ink">
              {callsUsed}/{maxCalls}
            </span>
          </div>

          <button
            type="button"
            onClick={() => {
              onRefreshParent();
              loadExtra();
            }}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium border border-line rounded-lg bg-page hover:bg-structure disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* 4 Big Visual KPI Tiles */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-surface border border-line rounded-xl p-4 shadow-sm">
          <div className="text-xs text-muted">Events</div>
          <div className="text-3xl font-bold font-mono text-ink mt-1">{eventsTotal}</div>
          <div className="h-1.5 w-full rounded-full bg-blue-100 mt-3 overflow-hidden">
            <div className="h-full bg-blue-600 rounded-full" style={{ width: "100%" }} />
          </div>
        </div>

        <div className="bg-surface border border-line rounded-xl p-4 shadow-sm">
          <div className="text-xs text-muted">Alerts ({flagPct})</div>
          <div className="text-3xl font-bold font-mono text-ink mt-1">{alertsTotal}</div>
          <div className="h-1.5 w-full rounded-full bg-red-100 mt-3 overflow-hidden">
            <div
              className="h-full bg-red-600 rounded-full"
              style={{ width: `${eventsTotal > 0 ? Math.min(100, (alertsTotal / eventsTotal) * 100) : 0}%` }}
            />
          </div>
        </div>

        <div className="bg-surface border border-line rounded-xl p-4 shadow-sm">
          <div className="text-xs text-muted">Brief Ready</div>
          <div className="text-3xl font-bold font-mono text-emerald-700 mt-1">{briefReadyPct}</div>
          <div className="h-1.5 w-full rounded-full bg-emerald-100 mt-3 overflow-hidden">
            <div
              className="h-full bg-emerald-600 rounded-full"
              style={{ width: `${alertsTotal > 0 ? (briefReady / alertsTotal) * 100 : 0}%` }}
            />
          </div>
        </div>

        <div className="bg-surface border border-line rounded-xl p-4 shadow-sm">
          <div className="text-xs text-muted">Queue / False Pos</div>
          <div className="text-3xl font-bold font-mono text-ink mt-1">
            {queueDepth} <span className="text-base font-normal text-muted">/ {fpPct}</span>
          </div>
          <div className="h-1.5 w-full rounded-full bg-rose-100 mt-3 overflow-hidden">
            <div
              className="h-full bg-rose-600 rounded-full"
              style={{ width: `${alertsTotal > 0 ? (fpCount / alertsTotal) * 100 : 0}%` }}
            />
          </div>
        </div>
      </div>

      {/* Main Visual Row: Donut + Line/Area Chart */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <RingChart
          title="Alert Priority"
          centerMain={String(alertsTotal)}
          centerSub="Alerts"
          slices={[
            { label: "Critical", value: priorityMap.Critical ?? 0, color: "#dc2626" },
            { label: "High", value: priorityMap.High ?? 0, color: "#f97316" },
            { label: "Medium", value: priorityMap.Medium ?? 0, color: "#f59e0b" },
            { label: "Low", value: priorityMap.Low ?? 0, color: "#94a3b8" },
            { label: "Unscored", value: priorityMap.Unscored ?? 0, color: "#be123c" },
          ]}
        />

        <RunAreaChart runs={runs} />
      </div>

      {/* Secondary Visual Row: Brief & Case Donuts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <RingChart
          title="LLM Brief Status"
          centerMain={briefReadyPct}
          centerSub="Ready"
          slices={[
            { label: "Ready", value: briefReady, color: "#059669" },
            { label: "Pending", value: briefMap.pending ?? 0, color: "#f59e0b" },
            { label: "Failed", value: briefMap.failed ?? 0, color: "#dc2626" },
            { label: "Skipped", value: briefMap.not_requested ?? 0, color: "#94a3b8" },
          ]}
        />

        <RingChart
          title="Analyst Triage"
          centerMain={fpPct}
          centerSub="False Pos"
          slices={[
            { label: "Open", value: caseMap.open ?? 0, color: "#3b82f6" },
            { label: "Ack", value: caseMap.acknowledged ?? 0, color: "#6366f1" },
            { label: "Escalated", value: caseMap.escalated ?? 0, color: "#f97316" },
            { label: "False Pos", value: fpCount, color: "#e11d48" },
            { label: "Closed", value: caseMap.closed ?? 0, color: "#059669" },
          ]}
        />
      </div>

      {/* Collapsible Audit Log */}
      <div className="bg-surface border border-line rounded-xl shadow-sm overflow-hidden">
        <button
          type="button"
          onClick={() => setShowAudit((v) => !v)}
          className="w-full px-4 py-2.5 text-left text-xs font-medium text-muted hover:text-ink flex items-center justify-between"
        >
          <span>Audit Log ({audits.length})</span>
          <span>{showAudit ? "Hide" : "Show"}</span>
        </button>
        {showAudit && (
          <div className="border-t border-line overflow-x-auto">
            <table className="w-full text-left text-xs">
              <tbody className="divide-y divide-line">
                {audits.map((a, i) => (
                  <tr key={a.audit_id ?? i}>
                    <td className="py-2 px-4 text-muted whitespace-nowrap">
                      {a.timestamp_ms ? new Date(a.timestamp_ms).toLocaleTimeString("vi-VN") : "-"}
                    </td>
                    <td className="py-2 px-4 font-mono text-ink">{a.event_type}</td>
                    <td className="py-2 px-4 font-mono text-accent">{a.entity_id}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
