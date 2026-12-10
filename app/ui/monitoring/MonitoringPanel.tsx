import React, { useEffect, useState } from "react";
import { RefreshCw, CheckCircle2, AlertTriangle, Activity, Cpu, MessageSquare, ShieldCheck } from "lucide-react";
import { fetchAuditLogs, fetchStatusDetail } from "../api";
import type { AuditLogEntry, MetricsSnapshot, ReadinessStatus, SystemStatusDetail } from "../types";

interface MonitoringPanelProps {
  ready: ReadinessStatus | null;
  metrics: MetricsSnapshot | null;
  onRefreshParent: () => void;
}

interface Segment {
  key: string;
  label: string;
  count: number;
  colorCls: string;
}

function DistributionBar({ title, segments }: { title: string; segments: Segment[] }) {
  const total = segments.reduce((s, item) => s + item.count, 0);
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between text-xs">
        <span className="font-semibold text-ink">{title}</span>
        <span className="font-mono text-muted">Tổng: {total}</span>
      </div>
      <div className="h-3 w-full rounded-full bg-structure overflow-hidden flex border border-line">
        {total === 0 ? (
          <div className="w-full h-full bg-structure" />
        ) : (
          segments
            .filter((s) => s.count > 0)
            .map((s) => (
              <div
                key={s.key}
                className={s.colorCls}
                style={{ width: `${(s.count / total) * 100}%` }}
                title={`${s.label}: ${s.count} (${((s.count / total) * 100).toFixed(1)}%)`}
              />
            ))
        )}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px]">
        {segments.map((s) => (
          <div key={s.key} className="flex items-center gap-1.5 text-muted">
            <span className={`inline-block w-2.5 h-2.5 rounded-sm ${s.colorCls}`} />
            <span>{s.label}:</span>
            <span className="font-mono font-semibold text-ink">{s.count}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function MonitoringPanel({ ready, metrics, onRefreshParent }: MonitoringPanelProps) {
  const [statusDetail, setStatusDetail] = useState<SystemStatusDetail | null>(null);
  const [audits, setAudits] = useState<AuditLogEntry[]>([]);
  const [auditEntityFilter, setAuditEntityFilter] = useState("");
  const [loading, setLoading] = useState(false);

  const loadExtra = async (entityFilter = auditEntityFilter) => {
    setLoading(true);
    try {
      const [statusRes, auditRes] = await Promise.all([
        fetchStatusDetail().catch(() => null),
        fetchAuditLogs({ entity_id: entityFilter.trim() || undefined, limit: 30 }).catch(() => []),
      ]);
      if (statusRes) setStatusDetail(statusRes);
      setAudits(auditRes);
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

  const budget = statusDetail?.brief_worker?.budget;
  const maxCalls = budget?.policy?.max_calls;
  const callsUsed = budget?.calls_used ?? 0;

  return (
    <div className="space-y-4">
      {/* Top action bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 bg-surface border border-line rounded-xl px-4 py-3 shadow-sm">
        <div className="flex items-center gap-2 text-xs text-muted">
          <Activity className="w-4 h-4 text-accent" />
          <span>
            Giám sát trực tiếp từ <code className="font-mono text-ink">/ready</code>,{" "}
            <code className="font-mono text-ink">/api/v1/status</code>,{" "}
            <code className="font-mono text-ink">/api/v1/metrics</code> và{" "}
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

      {/* 1. Readiness & Active Pipeline Config */}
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
            <span>Cấu hình ML / Policy / LLM đang chạy</span>
          </div>
          <div className="grid grid-cols-2 gap-2 text-xs">
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">ML Adapter / Model</span>
              <span className="font-mono font-semibold text-ink">
                {statusDetail?.ml_adapter ?? "-"} ({statusDetail?.model_version ?? "-"})
              </span>
            </div>
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">Policy Mode</span>
              <span className="font-mono font-semibold text-ink">
                {statusDetail?.policy_mode ?? "-"} ({statusDetail?.policy_version ?? "-"})
              </span>
            </div>
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">LLM Worker</span>
              <span className="font-mono font-semibold text-ink">
                {statusDetail?.brief_worker?.mode ?? "-"} · {statusDetail?.brief_worker?.generator ?? "-"}
              </span>
            </div>
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">Ngân sách LLM (phiên)</span>
              <span className="font-mono font-semibold text-ink">
                {callsUsed}
                {maxCalls ? ` / ${maxCalls} calls` : " calls"}
                {budget?.rejected_calls ? ` (bị chặn: ${budget.rejected_calls})` : ""}
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* 2. ML Funnel & Distributions */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-surface border border-line rounded-xl p-4 shadow-sm space-y-4">
          <div className="text-sm font-semibold text-ink">Luồng xử lý ML (Pipeline Funnel)</div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">Events nhận</span>
              <span className="text-lg font-bold font-mono text-ink">{eventsTotal}</span>
            </div>
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">ML OK / Lỗi</span>
              <span className="text-lg font-bold font-mono text-ink">
                {predOk} / <span className={predErr > 0 ? "text-bad" : ""}>{predErr}</span>
              </span>
            </div>
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">Not Flagged</span>
              <span className="text-lg font-bold font-mono text-sky-700">{notFlagged}</span>
            </div>
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">Tạo Alert</span>
              <span className="text-lg font-bold font-mono text-ink">{alertsTotal}</span>
            </div>
          </div>

          <DistributionBar
            title="Phân bố Priority của Alert"
            segments={[
              { key: "Critical", label: "Critical", count: priorityMap.Critical ?? 0, colorCls: "bg-red-600" },
              { key: "High", label: "High", count: priorityMap.High ?? 0, colorCls: "bg-orange-500" },
              { key: "Medium", label: "Medium", count: priorityMap.Medium ?? 0, colorCls: "bg-amber-400" },
              { key: "Low", label: "Low", count: priorityMap.Low ?? 0, colorCls: "bg-slate-400" },
              { key: "Unscored", label: "Unscored", count: priorityMap.Unscored ?? 0, colorCls: "bg-rose-700" },
            ]}
          />

          {Object.keys(mlErrors).length > 0 && (
            <div className="text-xs bg-bad-bg border border-bad-bd rounded-lg px-3 py-2 text-bad font-mono">
              Lỗi ML theo mã: {JSON.stringify(mlErrors)}
            </div>
          )}
        </div>

        {/* 3. Brief Queue & Analyst Triage */}
        <div className="bg-surface border border-line rounded-xl p-4 shadow-sm space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-ink">
            <MessageSquare className="w-4 h-4 text-accent" />
            <span>Hàng đợi LLM Brief & Phản hồi Analyst</span>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">Queue Depth</span>
              <span className="text-lg font-bold font-mono text-ink">{queue?.depth ?? 0}</span>
            </div>
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">Job lâu nhất</span>
              <span className="text-lg font-bold font-mono text-ink">
                {queue?.oldest_active_age_s != null ? `${queue.oldest_active_age_s}s` : "-"}
              </span>
            </div>
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">Lỗi Queue</span>
              <span className={`text-lg font-bold font-mono ${terminalErrorTotal > 0 ? "text-bad" : "text-ink"}`}>
                {terminalErrorTotal}
              </span>
            </div>
            <div className="bg-page border border-line rounded-lg px-3 py-2">
              <span className="text-muted block">Tỉ lệ False Pos</span>
              <span className="text-lg font-bold font-mono text-ink">{fpRate}%</span>
            </div>
          </div>

          <DistributionBar
            title="Trạng thái Incident Brief"
            segments={[
              { key: "ready", label: "Ready", count: briefMap.ready ?? 0, colorCls: "bg-emerald-600" },
              { key: "pending", label: "Pending", count: briefMap.pending ?? 0, colorCls: "bg-amber-400" },
              { key: "failed", label: "Failed", count: briefMap.failed ?? 0, colorCls: "bg-red-600" },
              { key: "not_requested", label: "Not requested", count: briefMap.not_requested ?? 0, colorCls: "bg-slate-400" },
            ]}
          />

          <DistributionBar
            title="Trạng thái xử lý của Analyst (Case Status)"
            segments={[
              { key: "open", label: "Open", count: caseMap.open ?? 0, colorCls: "bg-blue-500" },
              { key: "acknowledged", label: "Acknowledged", count: caseMap.acknowledged ?? 0, colorCls: "bg-indigo-500" },
              { key: "escalated", label: "Escalated", count: caseMap.escalated ?? 0, colorCls: "bg-orange-500" },
              { key: "false_positive", label: "False Pos", count: caseMap.false_positive ?? 0, colorCls: "bg-rose-500" },
              { key: "closed", label: "Closed", count: caseMap.closed ?? 0, colorCls: "bg-emerald-600" },
            ]}
          />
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
