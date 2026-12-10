import React from "react";
import { AlertTriangle, Database, Activity, ShieldCheck } from "lucide-react";
import type { Alert } from "../types";
import type { AlertCounts } from "../api";
import { isBinaryReview, REVIEW_REQUIRED_LABEL } from "../alerts/policyDisplay";

interface StatCardsProps {
  // Số đếm từ GET /api/v1/alerts/count; null khi chưa tải được (hiện "-", không đoán từ trang đang xem).
  counts: AlertCounts | null;
  // Alert đã tải chỉ dùng để nhận diện policy binary-review, không dùng để đếm.
  alerts: Alert[];
  policyVersion?: string;
}

export const StatCards: React.FC<StatCardsProps> = ({ counts, alerts, policyVersion }) => {
  const total = counts ? counts.total : "-";
  // binary-review không có bậc High/Critical: thẻ đếm alert gắn cờ cần xem xét thay vì luôn bằng 0.
  const binaryReview = isBinaryReview(policyVersion) || alerts.some((a) => isBinaryReview(a.policy_version));
  const criticalHigh = counts
    ? binaryReview
      ? counts.by_priority["Medium"] ?? 0
      : (counts.by_priority["Critical"] ?? 0) + (counts.by_priority["High"] ?? 0)
    : "-";
  const readyBriefs = counts ? counts.by_brief_status["ready"] ?? 0 : "-";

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
          <div className="text-[11px] text-muted mt-1">Đã lưu trữ trong Application State</div>
        </div>
      </div>

      {/* Critical / High Alerts Card */}
      <div className="rounded-card border border-line bg-structure p-[3px] shadow-card">
        <div className="rounded-inner border border-line bg-surface p-3.5 h-full flex flex-col justify-between">
          <div className="flex items-center justify-between text-muted mb-1.5">
            <span className="text-[11px] font-semibold uppercase tracking-[0.06em]">
              {binaryReview ? `${REVIEW_REQUIRED_LABEL} (binary-review)` : "Nguy Cấp (Critical / High)"}
            </span>
            <AlertTriangle className="w-4 h-4 text-bad" />
          </div>
          <div className="text-2xl font-bold font-mono text-bad tabular-nums">{criticalHigh}</div>
          <div className="text-[11px] text-muted mt-1">
            {binaryReview ? "Triage nhị phân: model gắn cờ; High/Critical chưa bật" : "Cần ưu tiên xem xét trước"}
          </div>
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

      {/* Storage & Engine Card */}
      <div className="rounded-card border border-line bg-structure p-[3px] shadow-card">
        <div className="rounded-inner border border-line bg-surface p-3.5 h-full flex flex-col justify-between">
          <div className="flex items-center justify-between text-muted mb-1.5">
            <span className="text-[11px] font-semibold uppercase tracking-[0.06em]">Database Engine</span>
            <Database className="w-4 h-4 text-accent" />
          </div>
          <div className="text-sm font-bold text-ink mt-0.5">SQLite (WAL Mode)</div>
          <div className="text-[11px] text-accent mt-1 font-medium">Sẵn sàng kết nối Supabase</div>
        </div>
      </div>
    </div>
  );
};
