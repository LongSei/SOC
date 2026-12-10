import React from "react";
import { PriorityBadge } from "./PriorityBadge";
import { FileText, CircleX } from "lucide-react";
import type { Alert } from "../types";
import { isBinaryReview, SCORE_HINT } from "./policyDisplay";

interface AlertRowProps {
  rank: number;
  alert: Alert;
  onViewFlow: (alert: Alert) => void;
  onViewBrief: (alert: Alert) => void;
  onAction: (alert: Alert, action: "acknowledge" | "escalate" | "false_positive" | "close") => void;
}

export const AlertRow: React.FC<AlertRowProps> = ({ rank, alert, onViewFlow, onViewBrief, onAction }) => {
  const binaryReview = isBinaryReview(alert.policy_version);
  return (
    <tr className="hover:bg-structure-2/40 transition border-b border-line bg-surface">
      <td className="py-2.5 px-3 font-mono text-xs text-muted tabular-nums">
        #{rank}
      </td>

      <td className="py-2.5 px-3.5 font-mono font-semibold text-xs text-accent">
        {alert.alert_id}
      </td>

      <td className="py-2.5 px-3.5">
        <button
          type="button"
          onClick={() => onViewFlow(alert)}
          className="text-left group"
          title="Bấm để xem chi tiết flow"
        >
          <div className="font-mono text-xs text-ink font-medium group-hover:text-accent group-hover:underline">
            {alert.event_id}
          </div>
          <div className="font-mono text-[10.5px] text-muted">{alert.run_id}</div>
        </button>
      </td>

      <td className="py-2.5 px-3.5">
        <PriorityBadge priority={alert.priority} policyVersion={alert.policy_version} />
      </td>

      <td className="py-2.5 px-3.5 font-mono text-xs font-semibold tabular-nums">
        {alert.score !== null ? (
          <span
            title={SCORE_HINT}
            className={binaryReview ? "text-ink" : alert.score >= 0.75 ? "text-bad" : alert.score >= 0.45 ? "text-warn" : "text-muted"}
          >
            {alert.score.toFixed(4)}
          </span>
        ) : (
          <span className="text-muted">N/A</span>
        )}
      </td>

      <td className="py-2.5 px-3.5">
        <span className="px-2 py-0.5 rounded-ctl text-[10.5px] font-mono uppercase bg-structure text-structure-ink border border-line font-medium">
          {alert.case_status}
        </span>
      </td>

      <td className="py-2.5 px-3.5">
        {alert.brief_status === "ready" ? (
          <button
            onClick={() => onViewBrief(alert)}
            className="flex items-center gap-1 h-6 px-2 rounded-ctl text-[11px] font-medium bg-good-bg border border-good-bd text-good hover:bg-good-bd/30 transition"
          >
            <FileText className="w-3 h-3" />
            <span>Xem Brief</span>
          </button>
        ) : alert.brief_status === "failed" ? (
          // Brief lỗi vẫn mở được panel để xem mã lỗi; alert, priority và score giữ nguyên.
          <button
            onClick={() => onViewBrief(alert)}
            className="flex items-center gap-1 h-6 px-2 rounded-ctl text-[11px] font-mono font-semibold bg-bad-bg border border-bad-bd text-bad hover:bg-bad-bd/30 transition"
            title="Tạo brief thất bại. Bấm để xem mã lỗi; alert vẫn được giữ để xem xét."
          >
            <CircleX className="w-3 h-3" />
            <span>Failed</span>
          </button>
        ) : alert.brief_status === "pending" ? (
          <span className="text-xs text-warn font-mono">Đang tạo</span>
        ) : (
          <span className="text-xs text-muted font-mono">None</span>
        )}
      </td>

      <td className="py-2.5 px-3.5 text-right">
        <div className="flex items-center justify-end gap-1.5">
          <button
            type="button"
            onClick={() => onAction(alert, "acknowledge")}
            className="h-7 px-2.5 border border-line bg-surface hover:bg-structure text-ink text-[11px] font-medium rounded-ctl transition shadow-sm"
          >
            Xác nhận
          </button>

          <select
            aria-label={`Thao tác khác cho ${alert.alert_id}`}
            value=""
            onChange={(e) => {
              const val = e.target.value as "escalate" | "false_positive" | "close" | "";
              if (val) onAction(alert, val);
            }}
            className="h-7 px-2 border border-line bg-surface hover:bg-structure text-ink text-[11px] font-medium rounded-ctl transition shadow-sm cursor-pointer focus:outline-none focus:border-accent"
          >
            <option value="">Xử lý ▾</option>
            <option value="escalate">Chuyển cấp</option>
            <option value="false_positive">False Positive</option>
            <option value="close">Đóng case</option>
          </select>
        </div>
      </td>
    </tr>
  );
};
