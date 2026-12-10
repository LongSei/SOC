import React from "react";
import { AlertTriangle, HeartPulse, Activity, ShieldCheck } from "lucide-react";
import type { Alert, MetricsSnapshot, ReadinessStatus } from "../types";

interface StatCardsProps {
  alerts: Alert[];
  ready?: ReadinessStatus | null;
  metrics?: MetricsSnapshot | null;
}

export const StatCards: React.FC<StatCardsProps> = ({ alerts, ready, metrics }) => {
  const total = alerts.length;
  const unscored = alerts.filter((a) => a.priority === "Unscored").length;
  const readyBriefs = alerts.filter((a) => a.brief_status === "ready").length;

  const queue = metrics?.durable?.brief_queue;
  const queueDepth = queue?.depth ?? 0;
  const oldestAge = queue?.oldest_active_age_s;
  const terminalErrors = Object.values(queue?.terminal_errors ?? {}).reduce((sum, n) => sum + n, 0);
  const mlLoaded = ready?.checks?.ml_adapter_loaded ?? true;
  const isDegraded = (ready ? !ready.ready : false) || terminalErrors > 0;

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5 mb-5">
      {/* Total Alerts Card */}
      <div className="rounded-card border border-line bg-structure p-[3px] shadow-card">
        <div className="rounded-inner border border-line bg-surface p-3.5 h-full flex flex-col justify-between">
          <div className="flex items-center justify-between text-muted mb-1.5">
            <span className="text-[11px] font-semibold uppercase tracking-[0.06em]">Tổng Cảnh Báo</span>
            <Activity className="w-4 h-4 text-accent" />
          </div>
          <div className="text-2xl font-bold font-mono text-ink tabular-nums">{total}</div>
          <div className="text-[11px] text-muted mt-1">Xếp hạng theo priority &amp; score</div>
        </div>
      </div>

      {/* Unscored Alerts Card */}
      <div className="rounded-card border border-line bg-structure p-[3px] shadow-card">
        <div className="rounded-inner border border-line bg-surface p-3.5 h-full flex flex-col justify-between">
          <div className="flex items-center justify-between text-muted mb-1.5">
            <span className="text-[11px] font-semibold uppercase tracking-[0.06em]">Unscored</span>
            <AlertTriangle className={`w-4 h-4 ${unscored > 0 ? "text-bad" : "text-muted"}`} />
          </div>
          <div className={`text-2xl font-bold font-mono tabular-nums ${unscored > 0 ? "text-bad" : "text-ink"}`}>
            {unscored}
          </div>
          <div className="text-[11px] text-muted mt-1">Event lỗi, không bao giờ thành Normal</div>
        </div>
      </div>

      {/* Incident Briefs Ready Card */}
      <div className="rounded-card border border-line bg-structure p-[3px] shadow-card">
        <div className="rounded-inner border border-line bg-surface p-3.5 h-full flex flex-col justify-between">
          <div className="flex items-center justify-between text-muted mb-1.5">
            <span className="text-[11px] font-semibold uppercase tracking-[0.06em]">Briefs Đã Sẵn Sàng</span>
            <ShieldCheck className="w-4 h-4 text-good" />
          </div>
          <div className="text-2xl font-bold font-mono text-good tabular-nums">{readyBriefs}</div>
          <div className="text-[11px] text-muted mt-1">Tổng hợp bởi LLM / RAG worker</div>
        </div>
      </div>

      {/* System Health Card */}
      <div className={`rounded-card border p-[3px] shadow-card ${isDegraded ? "border-bad-bd bg-bad-bg" : "border-line bg-structure"}`}>
        <div className="rounded-inner border border-line bg-surface p-3.5 h-full flex flex-col justify-between">
          <div className="flex items-center justify-between text-muted mb-1.5">
            <span className="text-[11px] font-semibold uppercase tracking-[0.06em]">Sức Khỏe Hệ Thống</span>
            <HeartPulse className={`w-4 h-4 ${isDegraded ? "text-bad" : "text-good"}`} />
          </div>
          <div className={`text-sm font-bold font-mono ${isDegraded ? "text-bad" : "text-good"}`}>
            {isDegraded ? "Degraded" : "Healthy"} · ML {mlLoaded ? "OK" : "FAIL"}
          </div>
          <div className="text-[11px] text-muted mt-1 font-mono">
            Queue {queueDepth}
            {oldestAge != null ? ` (${oldestAge.toFixed(1)}s)` : ""} · Brief Err {terminalErrors}
          </div>
        </div>
      </div>
    </div>
  );
};
