import React, { useState } from "react";
import { X, CheckCircle, AlertOctagon, XCircle, ShieldAlert } from "lucide-react";
import type { Alert } from "../types";

interface ActionDialogProps {
  alert: Alert | null;
  actionType: "acknowledge" | "escalate" | "false_positive" | "close" | null;
  onClose: () => void;
  onSubmit: (
    alertId: string,
    action: "acknowledge" | "escalate" | "false_positive" | "close",
    reason: string
  ) => Promise<void>;
}

export const ActionDialog: React.FC<ActionDialogProps> = ({
  alert,
  actionType,
  onClose,
  onSubmit,
}) => {
  const [reason, setReason] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  if (!alert || !actionType) return null;

  const actionLabels: Record<
    string,
    { title: string; color: string; btnColor: string; icon: any }
  > = {
    acknowledge: {
      title: "Tiếp Nhận Xử Lý (Acknowledge)",
      color: "text-accent",
      btnColor: "bg-accent hover:bg-accent/90",
      icon: CheckCircle,
    },
    escalate: {
      title: "Chuyển Cấp Điều Tra (Escalate)",
      color: "text-warn",
      btnColor: "bg-amber-600 hover:bg-amber-700",
      icon: ShieldAlert,
    },
    false_positive: {
      title: "Đánh Dấu Cảnh Báo Sai (False Positive)",
      color: "text-bad",
      btnColor: "bg-rose-600 hover:bg-rose-700",
      icon: AlertOctagon,
    },
    close: {
      title: "Đóng Hồ Sơ Cảnh Báo (Close Case)",
      color: "text-good",
      btnColor: "bg-emerald-600 hover:bg-emerald-700",
      icon: XCircle,
    },
  };

  const meta = actionLabels[actionType] || {
    title: "Hành động Analyst",
    color: "text-ink",
    btnColor: "bg-accent hover:bg-accent/90",
    icon: CheckCircle,
  };
  const Icon = meta.icon;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSubmitting(true);
    try {
      await onSubmit(
        alert.alert_id,
        actionType,
        reason || "Thao tác bởi chuyên viên SOC trên giao diện Dashboard"
      );
      onClose();
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40 backdrop-blur-sm">
      <div className="rounded-card border border-line bg-structure p-[3px] shadow-pop w-full max-w-lg overflow-hidden animate-in fade-in zoom-in-95 duration-150">
        <div className="rounded-inner border border-line bg-surface overflow-hidden">
          <div className="flex items-center justify-between px-5 py-3.5 border-b border-line bg-structure text-structure-ink">
            <div className="flex items-center gap-2">
              <Icon className={`w-5 h-5 ${meta.color}`} />
              <h3 className="text-sm font-bold text-ink">{meta.title}</h3>
            </div>
            <button
              onClick={onClose}
              className="p-1 rounded-ctl text-muted hover:text-ink hover:bg-structure-2 transition"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          <form onSubmit={handleSubmit} className="p-5 space-y-4">
            <div className="bg-page p-3.5 rounded-ctl border border-line text-xs font-mono space-y-1.5">
              <div className="flex justify-between items-center">
                <span className="text-muted">Target Alert:</span>
                <span className="text-accent font-bold">{alert.alert_id}</span>
              </div>
              <div className="flex justify-between items-center">
                <span className="text-muted">Event / Flow:</span>
                <span className="text-ink">{alert.event_id}</span>
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-ink mb-1.5">
                Lý do thực hiện & Ghi chú giám sát (Lưu vào Audit Log):
              </label>
              <textarea
                required
                rows={3}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="Nhập căn cứ xử lý sự kiện (ví dụ: đã kiểm tra firewall, xác minh IP nội bộ...)"
                className="w-full rounded-ctl bg-surface border border-line px-3 py-2 text-xs text-ink placeholder-muted/60 focus:outline-none focus:border-accent focus:ring-1 focus:ring-accent transition font-sans"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-line">
              <button
                type="button"
                onClick={onClose}
                className="rounded-ctl border border-line bg-surface px-4 py-2 text-xs font-semibold text-ink hover:bg-page transition shadow-sm"
              >
                Hủy
              </button>
              <button
                type="submit"
                disabled={isSubmitting}
                className={`rounded-ctl ${meta.btnColor} text-white px-4 py-2 text-xs font-semibold shadow-sm transition disabled:opacity-50`}
              >
                {isSubmitting ? "Đang ghi nhận..." : "Xác nhận hành động"}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
};
