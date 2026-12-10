import React, { useEffect, useState } from "react";
import { RefreshCw, CheckCircle2, AlertTriangle, Activity, Cpu, ShieldCheck } from "lucide-react";
import { fetchAuditLogs, fetchRuns, fetchStatusDetail } from "../api";
import type { Alert, AuditLogEntry, MetricsSnapshot, ReadinessStatus, RunSummary, SystemStatusDetail } from "../types";

interface MonitoringPanelProps {
  ready: ReadinessStatus | null;
  metrics: MetricsSnapshot | null;
  alerts: Alert[];
  onRefreshParent: () => void;
}

interface Segment {
  key: string;
  label: string;
  count: number;
  stroke: string;
  dotCls: string;
}

function DonutCard({
  title,
  centerValue,
  centerSub,
  segments,
}: {
  title: string;
  centerValue: string;
  centerSub: string;
  segments: Segment[];
}) {
  const total = segments.reduce((s, item) => s + item.count, 0);
  const r = 36;
  const c = 2 * Math.PI * r;
  let offset = 0;

  return (
    <div className="bg-surface border border-line rounded-xl p-4 shadow-sm flex flex-col justify-between gap-3">
      <div className="flex items-center justify-between">
        <span className="text-sm font-semibold text-ink">{title}</span>
        <span className="text-xs font-mono text-muted">Tổng: {total}</span>
      </div>

      <div className="flex items-center gap-4">
        <div className="relative w-24 h-24 shrink-0">
          <svg viewBox="0 0 96 96" className="w-24 h-24 -rotate-90">
            <circle cx="48" cy="48" r={r} fill="none" stroke="#e2e8f0" strokeWidth="10" />
            {total > 0 &&
              segments
                .filter((s) => s.count > 0)
                .map((s) => {
                  const len = (s.count / total) * c;
                  const dashArray = `${len} ${c - len}`;
                  const dashOffset = -offset;
                  offset += len;
                  return (
                    <circle
                      key={s.key}
                      cx="48"
                      cy="48"
                      r={r}
                      fill="none"
                      stroke={s.stroke}
                      strokeWidth="10"
                      strokeDasharray={dashArray}
                      strokeDashoffset={dashOffset}
                    >
                      <title>{`${s.label}: ${s.count} (${((s.count / total) * 100).toFixed(1)}%)`}</title>
                    </circle>
                  );
                })}
          </svg>
          <div className="absolute inset-0 flex flex-col items-center justify-center text-center pointer-events-none">
            <span className="text-base font-bold font-mono text-ink leading-tight">{centerValue}</span>
            <span className="text-[10px] text-muted">{centerSub}</span>
          </div>
        </div>

        <div className="flex-1 space-y-1 text-xs">
          {segments.map((s) => (
            <div key={s.key} className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-muted truncate">
                <span className={`inline-block w-2.5 h-2.5 rounded-full shrink-0 ${s.dotCls}`} />
                <span className="truncate">{s.label}</span>
              </div>
              <span className="font-mono font-semibold text-ink tabular-nums">{s.count}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

interface LineSeries {
  label: string;
  color: string;
  values: number[];
}

function LineChartCard({
  title,
  subtitle,
  xLabels,
  series,
  yMax,
  yFormatter = (v) => String(v),
  thresholds = [],
}: {
  title: string;
  subtitle: string;
  xLabels: string[];
  series: LineSeries[];
  yMax: number;
  yFormatter?: (v: number) => string;
  thresholds?: Array<{ value: number; label: string; color: string }>;
}) {
  const width = 440;
  const height = 150;
  const padL = 34;
  const padR = 12;
  const padT = 12;
  const padB = 22;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const safeMax = yMax > 0 ? yMax : 1;

  const toY = (val: number) => padT + plotH - (Math.min(Math.max(val, 0), safeMax) / safeMax) * plotH;
  const toX = (idx: number, len: number) =>
    len <= 1 ? padL + plotW / 2 : padL + (idx / (len - 1)) * plotW;

  return (
    <div className="bg-surface border border-line rounded-xl p-4 shadow-sm space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <div className="text-sm font-semibold text-ink">{title}</div>
          <div className="text-[11px] text-muted">{subtitle}</div>
        </div>
        <div className="flex items-center gap-3 text-[11px]">
          {series.map((s) => (
            <div key={s.label} className="flex items-center gap-1.5 text-muted">
              <span className="inline-block w-3 h-0.5 rounded" style={{ backgroundColor: s.color }} />
              <span>{s.label}</span>
            </div>
          ))}
        </div>
      </div>

      {xLabels.length === 0 ? (
        <div className="h-36 flex items-center justify-center text-xs text-muted">Chưa có dữ liệu.</div>
      ) : (
        <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-40 overflow-visible">
          {/* Grid lines */}
          {[0, 0.5, 1].map((ratio) => {
            const v = safeMax * ratio;
            const y = toY(v);
            return (
              <g key={ratio}>
                <line x1={padL} y1={y} x2={width - padR} y2={y} stroke="#e2e8f0" strokeWidth="1" />
                <text x={padL - 5} y={y + 3} textAnchor="end" fontSize="9" fill="#64748b">
                  {yFormatter(v)}
                </text>
              </g>
            );
          })}

          {/* Threshold reference lines */}
          {thresholds.map((t) => {
            const y = toY(t.value);
            return (
              <g key={t.label}>
                <line
                  x1={padL}
                  y1={y}
                  x2={width - padR}
                  y2={y}
                  stroke={t.color}
                  strokeWidth="1"
                  strokeDasharray="4 3"
                />
                <text x={width - padR} y={y - 3} textAnchor="end" fontSize="8.5" fill={t.color}>
                  {t.label}
                </text>
              </g>
            );
          })}

          {/* Series polylines & dots */}
          {series.map((s) => {
            const pts = s.values.map((v, i) => `${toX(i, s.values.length)},${toY(v)}`).join(" ");
            return (
              <g key={s.label}>
                <polyline fill="none" stroke={s.color} strokeWidth="2" points={pts} />
                {s.values.map((v, i) => (
                  <circle
                    key={`${s.label}-${i}`}
                    cx={toX(i, s.values.length)}
                    cy={toY(v)}
                    r="2.8"
                    fill={s.color}
                  >
                    <title>{`${xLabels[i] ?? i}: ${s.label} = ${yFormatter(v)}`}</title>
                  </circle>
                ))}
              </g>
            );
          })}

          {/* First & last x-axis labels */}
          <text x={padL} y={height - 4} textAnchor="start" fontSize="9" fill="#64748b">
            {xLabels[0]}
          </text>
          {xLabels.length > 1 && (
            <text x={width - padR} y={height - 4} textAnchor="end" fontSize="9" fill="#64748b">
              {xLabels[xLabels.length - 1]}
            </text>
          )}
        </svg>
      )}
    </div>
  );
}

export function MonitoringPanel({ ready, metrics, alerts, onRefreshParent }: MonitoringPanelProps) {
  const [statusDetail, setStatusDetail] = useState<SystemStatusDetail | null>(null);
  const [audits, setAudits] = useState<AuditLogEntry[]>([]);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [auditEntityFilter, setAuditEntityFilter] = useState("");
  const [loading, setLoading] = useState(false);

  const loadExtra = async (entityFilter = auditEntityFilter) => {
    setLoading(true);
    try {
      const [statusRes, auditRes, runsRes] = await Promise.all([
        fetchStatusDetail().catch(() => null),
        fetchAuditLogs({ entity_id: entityFilter.trim() || undefined, limit: 30 }).catch(() => []),
        fetchRuns(12).catch(() => []),
      ]);
      if (statusRes) setStatusDetail(statusRes);
      setAudits(auditRes);
      setRuns(runsRes);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadExtra("");
  }, []);

  const durable = metrics?.durable;
  const predByStatus = durable?.predictions_by_status ?? {};
  const priorityMap = durable?.alerts_by_priority ?? {};
  const briefMap = durable?.alerts_by_brief_status ?? {};
  const caseMap = durable?.alerts_by_case_status ?? {};
  const auditMap = durable?.audit_by_event_type ?? {};
  const mlErrors = durable?.ml_errors_by_code ?? {};
  const queue = durable?.brief_queue;
  const terminalErrors = queue?.terminal_errors ?? {};
  const terminalErrorTotal = Object.values(terminalErrors).reduce((s, v) => s + v, 0);
  const processCounters = metrics?.process?.counters ?? {};

  const eventsTotal = durable?.events_total ?? 0;
  const predOk = predByStatus.success ?? 0;
  const predErr = predByStatus.error ?? 0;
  const alertsTotal = durable?.alerts_total ?? 0;
  const notFlagged = auditMap.EVENT_NOT_FLAGGED ?? 0;
  const fpCount = caseMap.false_positive ?? 0;
  const fpRate = alertsTotal > 0 ? ((fpCount / alertsTotal) * 100).toFixed(1) : "0.0";
  const briefReadyCount = briefMap.ready ?? 0;
  const briefReadyPct = alertsTotal > 0 ? `${Math.round((briefReadyCount / alertsTotal) * 100)}%` : "0%";
  const criticalHighCount = (priorityMap.Critical ?? 0) + (priorityMap.High ?? 0);

  const budget = statusDetail?.brief_worker?.budget;
  const maxCalls = budget?.policy?.max_calls;
  const callsUsed = budget?.calls_used ?? 0;

  // Line chart 1: Runs trend (oldest -> newest)
  const orderedRuns = [...runs].reverse();
  const runXLabels = orderedRuns.map((r) => (r.run_id.length > 14 ? `${r.run_id.slice(0, 14)}…` : r.run_id));
  const runEventsSeries = orderedRuns.map((r) => r.total_events);
  const runAlertsSeries = orderedRuns.map((r) => r.alert_count);
  const maxRunY = Math.max(1, ...runEventsSeries, ...runAlertsSeries);

  // Line chart 2: Top-50 ML Score curve
  const scoredTop50 = alerts
    .slice(0, 50)
    .filter((a) => a.score !== null)
    .map((a, idx) => ({ label: `#${idx + 1} (${a.alert_id})`, score: a.score as number }));

  return (
    <div className="space-y-4">
      {/* Top action bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 bg-surface border border-line rounded-xl px-4 py-3 shadow-sm">
        <div className="flex items-center gap-2 text-xs text-muted">
          <Activity className="w-4 h-4 text-accent" />
          <span>
            Giám sát trực tiếp từ <code className="font-mono text-ink">/ready</code>,{" "}
            <code className="font-mono text-ink">/api/v1/status</code>,{" "}
            <code className="font-mono text-ink">/api/v1/metrics</code>,{" "}
            <code className="font-mono text-ink">/api/v1/runs</code> và{" "}
            <code className="font-mono text-ink">/api/v1/audit</code>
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
          Cập nhật số liệu
        </button>
      </div>

      {/* 1. Circle-based Donut Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <DonutCard
          title="Phân bố Priority"
          centerValue={String(criticalHighCount)}
          centerSub="Crit + High"
          segments={[
            { key: "Critical", label: "Critical", count: priorityMap.Critical ?? 0, stroke: "#dc2626", dotCls: "bg-red-600" },
            { key: "High", label: "High", count: priorityMap.High ?? 0, stroke: "#f97316", dotCls: "bg-orange-500" },
            { key: "Medium", label: "Medium", count: priorityMap.Medium ?? 0, stroke: "#f59e0b", dotCls: "bg-amber-500" },
            { key: "Low", label: "Low", count: priorityMap.Low ?? 0, stroke: "#94a3b8", dotCls: "bg-slate-400" },
            { key: "Unscored", label: "Unscored", count: priorityMap.Unscored ?? 0, stroke: "#be123c", dotCls: "bg-rose-700" },
          ]}
        />

        <DonutCard
          title="Trạng thái Incident Brief"
          centerValue={briefReadyPct}
          centerSub="Ready"
          segments={[
            { key: "ready", label: "Ready", count: briefReadyCount, stroke: "#059669", dotCls: "bg-emerald-600" },
            { key: "pending", label: "Pending", count: briefMap.pending ?? 0, stroke: "#f59e0b", dotCls: "bg-amber-500" },
            { key: "failed", label: "Failed", count: briefMap.failed ?? 0, stroke: "#dc2626", dotCls: "bg-red-600" },
            { key: "not_requested", label: "Not requested", count: briefMap.not_requested ?? 0, stroke: "#94a3b8", dotCls: "bg-slate-400" },
          ]}
        />

        <DonutCard
          title="Phản hồi Analyst (Case)"
          centerValue={`${fpRate}%`}
          centerSub="False Pos"
          segments={[
            { key: "open", label: "Open", count: caseMap.open ?? 0, stroke: "#3b82f6", dotCls: "bg-blue-500" },
            { key: "acknowledged", label: "Acknowledged", count: caseMap.acknowledged ?? 0, stroke: "#6366f1", dotCls: "bg-indigo-500" },
            { key: "escalated", label: "Escalated", count: caseMap.escalated ?? 0, stroke: "#f97316", dotCls: "bg-orange-500" },
            { key: "false_positive", label: "False Pos", count: fpCount, stroke: "#e11d48", dotCls: "bg-rose-600" },
            { key: "closed", label: "Closed", count: caseMap.closed ?? 0, stroke: "#059669", dotCls: "bg-emerald-600" },
          ]}
        />
      </div>

      {/* 2. Line-based Trend & Score Curve Cards */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <LineChartCard
          title="Lưu lượng Events & Alerts theo Run"
          subtitle={`${orderedRuns.length} run gần nhất (trái → phải theo thời gian)`}
          xLabels={runXLabels}
          yMax={maxRunY}
          yFormatter={(v) => String(Math.round(v))}
          series={[
            { label: "Tổng Events", color: "#2563eb", values: runEventsSeries },
            { label: "Tạo Alert", color: "#dc2626", values: runAlertsSeries },
          ]}
        />

        <LineChartCard
          title="Đường cong ML Score (Top 50 Alert)"
          subtitle="Xếp hạng từ #1 → #50 kèm ngưỡng calibrated-bands"
          xLabels={scoredTop50.map((d) => d.label)}
          yMax={1}
          yFormatter={(v) => v.toFixed(2)}
          series={[{ label: "ML Score", color: "#0f172a", values: scoredTop50.map((d) => d.score) }]}
          thresholds={[
            { value: 0.98, label: "Crit 0.98", color: "#dc2626" },
            { value: 0.92, label: "High 0.92", color: "#f97316" },
            { value: 0.85, label: "Med 0.85", color: "#d97706" },
          ]}
        />
      </div>

      {/* 3. Readiness & Active Pipeline Config */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-surface border border-line rounded-xl p-4 shadow-sm space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-ink">
              <ShieldCheck className="w-4 h-4 text-accent" />
              <span>Sức khỏe & Readiness Checks</span>
            </div>
            <span
              className={`px-2 py-0.5 text-xs font-mono rounded-full border ${
                ready?.ready
                  ? "bg-good-bg text-good border-good-bd"
                  : "bg-bad-bg text-bad border-bad-bd"
              }`}
            >
              {ready?.ready ? "READY" : "DEGRADED"}
            </span>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {Object.entries(ready?.checks ?? {}).map(([name, ok]) => (
              <div
                key={name}
                className={`flex items-center justify-between px-3 py-2 rounded-lg border text-xs font-mono ${
                  ok ? "bg-good-bg/40 border-good-bd text-ink" : "bg-bad-bg border-bad-bd text-bad"
                }`}
              >
                <span>{name}</span>
                {ok ? <CheckCircle2 className="w-4 h-4 text-good" /> : <AlertTriangle className="w-4 h-4 text-bad" />}
              </div>
            ))}
          </div>
        </div>

        <div className="bg-surface border border-line rounded-xl p-4 shadow-sm space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-ink">
            <Cpu className="w-4 h-4 text-accent" />
            <span>Cấu hình & Pipeline Counters</span>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-xs">
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">Model ML</span>
              <span className="font-mono font-semibold text-ink">{statusDetail?.model_version ?? "-"}</span>
            </div>
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">Policy Mode</span>
              <span className="font-mono font-semibold text-ink">{statusDetail?.policy_mode ?? "-"}</span>
            </div>
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">LLM Budget</span>
              <span className="font-mono font-semibold text-ink">
                {callsUsed}
                {maxCalls ? ` / ${maxCalls}` : ""}
              </span>
            </div>
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">Events / Not Flagged</span>
              <span className="font-mono font-semibold text-ink">
                {eventsTotal} / {notFlagged}
              </span>
            </div>
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">ML OK / Lỗi</span>
              <span className="font-mono font-semibold text-ink">
                {predOk} / <span className={predErr > 0 ? "text-bad" : ""}>{predErr}</span>
              </span>
            </div>
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">Queue Depth / Lỗi</span>
              <span className="font-mono font-semibold text-ink">
                {queue?.depth ?? 0} / <span className={terminalErrorTotal > 0 ? "text-bad" : ""}>{terminalErrorTotal}</span>
              </span>
            </div>
          </div>
          {Object.keys(mlErrors).length > 0 && (
            <div className="text-xs bg-bad-bg border border-bad-bd rounded-lg px-3 py-2 text-bad font-mono">
              Lỗi ML theo mã: {JSON.stringify(mlErrors)}
            </div>
          )}
        </div>
      </div>

      {/* 4. Process HTTP Counters & Recent Audit Logs */}
      <div className="bg-surface border border-line rounded-xl p-4 shadow-sm space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <div className="text-sm font-semibold text-ink">Bộ đếm lỗi Process & Audit Log gần nhất</div>
            <div className="text-[11px] text-muted font-mono mt-0.5">
              {Object.keys(processCounters).length === 0
                ? "Chưa ghi nhận lỗi HTTP ingest/process nào từ lúc khởi động."
                : Object.entries(processCounters)
                    .map(([k, v]) => `${k}: ${v}`)
                    .join(" · ")}
            </div>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              loadExtra(auditEntityFilter);
            }}
            className="flex items-center gap-2"
          >
            <input
              type="text"
              value={auditEntityFilter}
              onChange={(e) => setAuditEntityFilter(e.target.value)}
              placeholder="Lọc theo Alert / Event ID..."
              className="px-3 py-1.5 bg-page border border-line rounded-lg text-xs text-ink w-48"
            />
            <button
              type="submit"
              className="px-3 py-1.5 text-xs font-medium bg-ink text-white rounded-lg hover:opacity-90"
            >
              Lọc
            </button>
          </form>
        </div>

        <div className="overflow-x-auto border border-line rounded-lg">
          <table className="w-full text-left text-xs">
            <thead className="bg-structure text-structure-ink text-[11px] uppercase border-b border-line">
              <tr>
                <th className="py-2 px-3">Thời gian</th>
                <th className="py-2 px-3">Loại sự kiện</th>
                <th className="py-2 px-3">Entity ID</th>
                <th className="py-2 px-3">Người / Dịch vụ</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {audits.length === 0 ? (
                <tr>
                  <td colSpan={4} className="py-6 text-center text-muted">
                    Không có bản ghi audit nào.
                  </td>
                </tr>
              ) : (
                audits.map((a, idx) => (
                  <tr key={a.audit_id ?? `${a.event_type}-${a.entity_id}-${idx}`} className="hover:bg-page/50">
                    <td className="py-2 px-3 text-muted whitespace-nowrap">
                      {a.timestamp_ms ? new Date(a.timestamp_ms).toLocaleString("vi-VN") : "-"}
                    </td>
                    <td className="py-2 px-3 font-mono font-semibold text-ink">{a.event_type}</td>
                    <td className="py-2 px-3 font-mono text-accent">{a.entity_id}</td>
                    <td className="py-2 px-3 font-mono text-muted">{a.user_id ?? "-"}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
