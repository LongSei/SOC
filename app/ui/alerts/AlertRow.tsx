import React from "react";
import { PriorityBadge } from "./PriorityBadge";
import { FileText, Eye, CircleX } from "lucide-react";
import type { Alert } from "../types";
import { isBinaryReview, SCORE_HINT } from "./policyDisplay";

interface AlertRowProps {
  alert: Alert;
  onViewFlow: (alert: Alert) => void;
  onViewBrief: (alert: Alert) => void;
  onAction: (alert: Alert, action: "acknowledge" | "escalate" | "false_positive" | "close") => void;
}

export const AlertRow: React.FC<AlertRowProps> = ({ alert, onViewFlow, onViewBrief, onAction }) => {
  const binaryReview = isBinaryReview(alert.policy_version);
  return (
    <tr className="hover:bg-structure-2/40 transition border-b border-line bg-surface">
      <td className="py-2.5 px-3.5 font-mono font-semibold text-xs text-accent">
        {alert.alert_id}
      </td>

      <td className="py-2.5 px-3.5">
        <div className="font-mono text-xs text-ink font-medium">{alert.event_id}</div>
        <div className="font-mono text-[10.5px] text-muted">{alert.run_id}</div>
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
          // Bản xem trước tích hợp: mở panel để thấy huy hiệu "Đang tạo" (chưa có BriefResult).
          <button
            onClick={() => onViewBrief(alert)}
            className="flex items-center gap-1 h-6 px-2 rounded-ctl text-[11px] font-mono bg-structure border border-line text-muted hover:text-ink transition"
            title="Brief đang tạo. Alert đã lưu và xem được trước khi brief xong."
          >
            <span>Đang tạo</span>
          </button>
        ) : (
          <span className="text-xs text-muted font-mono">None</span>
        )}
      </td>

      <td className="py-2.5 px-3.5 text-right">
        <div className="flex items-center justify-end gap-1">
          <button
            onClick={() => onViewFlow(alert)}
            className="h-7 w-7 flex items-center justify-center rounded-ctl border border-line bg-surface hover:bg-structure text-muted hover:text-ink transition shadow-sm"
            title="Xem chi tiết flow"
          >
            <Eye className="w-3.5 h-3.5" />
          </button>

          <button
            onClick={() => onAction(alert, "acknowledge")}
            className="h-7 px-2 border border-line bg-surface hover:bg-structure text-ink text-[11px] font-medium rounded-ctl transition shadow-sm"
          >
            Xác nhận
          </button>

          <button
            onClick={() => onAction(alert, "escalate")}
            className="h-7 px-2 border border-warn-bd bg-warn-bg text-warn hover:bg-warn-bd/40 text-[11px] font-medium rounded-ctl transition shadow-sm"
          >
            Chuyển cấp
          </button>

          <button
            onClick={() => onAction(alert, "false_positive")}
            className="h-7 px-2 border border-bad-bd bg-bad-bg text-bad hover:bg-bad-bd/40 text-[11px] font-medium rounded-ctl transition shadow-sm"
          >
            False Pos
          </button>

          <button
            onClick={() => onAction(alert, "close")}
            className="h-7 px-2 border border-good-bd bg-good-bg text-good hover:bg-good-bd/40 text-[11px] font-medium rounded-ctl transition shadow-sm"
          >
            Đóng
          </button>
        </div>
      </td>
    </tr>
  );
};
