import React from "react";
import { ShieldAlert, RefreshCw, Send, CheckCircle2, AlertTriangle, LogOut } from "lucide-react";
import type { ReadinessStatus, SystemHealth } from "../types";

interface HeaderProps {
  health: SystemHealth | null;
  ready?: ReadinessStatus | null;
  sessionLabel?: string;
  onLogout?: () => void;
  onRefresh: () => void;
  onSimulate: () => void;
  isSimulating: boolean;
}

export const Header: React.FC<HeaderProps> = ({
  health,
  ready,
  sessionLabel,
  onLogout,
  onRefresh,
  onSimulate,
  isSimulating,
}) => {
  // Luồng thật: backend kiểm schema Event của A -> event giả (features tự đặt) sẽ bị 422 và không
  // được phép đưa vào model thật. Gửi event thật bằng simulator A (trang prototype).
  const realFlow = !!health?.event_schema_validation;
  const worker = typeof health?.brief_worker === "object" ? health.brief_worker : null;
  const failedChecks = ready && !ready.ready
    ? Object.entries(ready.checks || {})
        .filter(([, ok]) => !ok)
        .map(([name]) => name)
    : [];
  return (
    <header className="border-b border-line bg-surface px-5 py-3 flex flex-wrap items-center justify-between gap-3 sticky top-0 z-30 shadow-subtle">
      <div className="flex items-center gap-3">
        <div className="flex items-center justify-center w-8 h-8 rounded-inner bg-accent-soft text-accent border border-accent/30 font-bold">
          <ShieldAlert className="w-5 h-5" />
        </div>
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-base font-bold text-ink tracking-tight">SOC Copilot</h1>
            <span className="text-[10px] font-mono px-2 py-0.5 rounded-ctl bg-structure text-structure-ink border border-line uppercase font-semibold">
              {health?.version || "v1.0.0"}
            </span>
          </div>
          <p className="text-[11.5px] text-muted font-normal">Intelligent Network Intrusion Detection & Incident Triage — UNSW-NB15</p>
        </div>
      </div>

      <div className="flex items-center gap-2.5">
        {ready && !ready.ready ? (
          <div
            className="hidden sm:flex items-center gap-1.5 px-2.5 py-1 rounded-ctl bg-bad-bg border border-bad-bd text-bad text-xs font-mono"
            title={failedChecks.join(", ")}
          >
            <AlertTriangle className="w-3.5 h-3.5 text-bad" />
            <span>Degraded ({failedChecks.length > 0 ? failedChecks.join(", ") : "not ready"})</span>
          </div>
        ) : health ? (
          <div className="hidden sm:flex items-center gap-1.5 px-2.5 py-1 rounded-ctl bg-good-bg border border-good-bd text-good text-xs font-mono">
            <CheckCircle2 className="w-3.5 h-3.5 text-good" />
            <span>Backend: Healthy ({health.policy_version})</span>
          </div>
        ) : null}
        {health && health.ml_adapter ? (
          <div
            className="hidden md:flex items-center gap-1.5 px-2.5 py-1 rounded-ctl bg-structure border border-line text-muted text-xs font-mono"
            title="Model B và chế độ worker brief D đang chạy trên backend"
          >
            <span>
              ML {health.ml_adapter === "bundle" ? health.model_version : "mock"} · brief{" "}
              {worker?.mode ?? "mock"}
              {worker && !worker.llm_real ? " (chưa LLM thật)" : ""}
            </span>
          </div>
        ) : null}
        {health ? null : (
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-ctl bg-bad-bg border border-bad-bd text-bad text-xs font-mono">
            <AlertTriangle className="w-3.5 h-3.5 text-bad" />
            <span>Connecting...</span>
          </div>
        )}

        {!realFlow ? (
          <button
            onClick={onSimulate}
            disabled={isSimulating}
            className="flex items-center gap-1.5 h-8 px-3 rounded-ctl border border-line bg-surface hover:bg-structure text-ink text-xs font-medium transition disabled:opacity-50 shadow-sm"
            title="Gửi sự kiện mô phỏng (mock) để kiểm tra"
          >
            <Send className={`w-3.5 h-3.5 text-accent ${isSimulating ? "animate-pulse" : ""}`} />
            <span>Gửi Test Event</span>
          </button>
        ) : null}

        <button
          onClick={onRefresh}
          className="flex items-center gap-1.5 h-8 px-3 rounded-ctl bg-accent text-white hover:opacity-95 text-xs font-semibold shadow-sm transition"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>Làm mới</span>
        </button>

        {sessionLabel && onLogout ? (
          <button
            onClick={onLogout}
            className="hidden sm:flex items-center gap-1.5 h-8 px-2.5 rounded-ctl border border-line bg-surface hover:bg-structure text-muted hover:text-ink text-xs transition"
            title={`Phiên hiện tại: ${sessionLabel} (bấm để đăng xuất)`}
          >
            <span className="font-mono text-[11px]">{sessionLabel}</span>
            <LogOut className="w-3.5 h-3.5" />
          </button>
        ) : null}
      </div>
    </header>
  );
};
