import React from "react";
import { BookOpen, Eye, X } from "lucide-react";
import type { Alert } from "../types";

interface BriefFailedNoticeProps {
  alert: Alert | null;
  onViewFlow: (alert: Alert) => void;
  onClose: () => void;
}

// Alert brief failed nhưng API không có BriefResult (vd job hết hạn, hết lượt thử, hàng đợi đầy).
// Chỉ nêu trạng thái thật; không dựng nội dung brief, không đổi priority/score.
export const BriefFailedNotice: React.FC<BriefFailedNoticeProps> = ({ alert, onViewFlow, onClose }) => {
  if (!alert) return null;
  return (
    <div role="dialog" aria-modal="true" aria-label="Incident Brief" className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-black/40 backdrop-blur-sm">
      <div className="rounded-card border border-line bg-structure p-[3px] shadow-pop w-full max-w-lg">
        <div className="rounded-inner border border-line bg-surface">
          <div className="flex items-start justify-between gap-3 px-4 sm:px-5 py-3.5 border-b border-line">
            <div className="flex items-start gap-2 min-w-0">
              <BookOpen className="w-5 h-5 mt-0.5 shrink-0 text-accent" />
              <div className="min-w-0">
                <h3 className="text-base font-bold text-ink">Investigation Brief</h3>
                <p className="text-xs text-muted break-all">Event: {alert.event_id}</p>
              </div>
            </div>
            <button type="button" onClick={onClose} aria-label="Đóng Incident Brief"
              className="p-1 rounded-ctl text-muted hover:text-ink hover:bg-structure-2 shrink-0">
              <X className="w-4 h-4" />
            </button>
          </div>
          <div className="p-4 sm:p-5">
            <div role="alert" className="rounded-ctl border border-bad-bd bg-bad-bg p-3 text-sm text-bad">
              <p className="font-semibold">Tạo brief thất bại. Alert vẫn được giữ để xem xét.</p>
              <p className="text-xs font-mono break-all mt-1">Mã lỗi: không có (không tải được BriefResult cho alert này)</p>
              <p className="text-xs mt-1">Không có nội dung brief để dựa vào. Analyst cần xem trực tiếp dữ liệu flow của alert.</p>
            </div>
          </div>
          <div className="px-5 py-3 border-t border-line bg-structure flex justify-end gap-2">
            <button type="button" onClick={() => onViewFlow(alert)}
              className="flex items-center gap-1.5 rounded-ctl border border-line bg-surface hover:bg-structure-2 px-3 py-1.5 text-sm font-semibold text-ink">
              <Eye className="w-4 h-4" />Xem chi tiết flow
            </button>
            <button type="button" onClick={onClose}
              className="rounded-ctl bg-accent hover:bg-accent/90 text-white px-4 py-1.5 text-sm font-semibold shadow-sm">
              Đóng
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
