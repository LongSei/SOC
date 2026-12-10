import React, { useEffect, useRef, useState } from "react";
import { CircleX, X } from "lucide-react";
import { BRIEF_TOAST_CONFIG, toastMessage, type BriefToast } from "./briefToastModel";

interface BriefFailureToastsProps {
  toasts: BriefToast[];
  onViewAlert: (alertId: string, toastId: string) => void;
  onDismiss: (toastId: string) => void;
  onExpire: (toastId: string) => void;
}

// Vùng thông báo không chặn thao tác: không phủ màn hình, không lấy focus, đọc lịch sự (polite).
export const BriefFailureToasts: React.FC<BriefFailureToastsProps> = ({ toasts, onViewAlert, onDismiss, onExpire }) => (
  <div role="status" aria-live="polite" aria-label="Thông báo brief lỗi"
    className="fixed bottom-4 right-4 z-[60] flex flex-col gap-2 w-[min(24rem,calc(100vw-2rem))] pointer-events-none">
    {toasts.map(toast => (
      <ToastItem key={toast.id} toast={toast} onViewAlert={onViewAlert} onDismiss={onDismiss} onExpire={onExpire} />
    ))}
  </div>
);

const ToastItem: React.FC<{ toast: BriefToast } & Omit<BriefFailureToastsProps, "toasts">> = ({
  toast, onViewAlert, onDismiss, onExpire,
}) => {
  const [paused, setPaused] = useState(false);
  const expire = useRef(onExpire);
  expire.current = onExpire;
  useEffect(() => {
    if (paused) return;
    // Hẹn giờ lại từ đầu khi bỏ hover/focus hoặc khi toast gộp được cập nhật.
    const timer = window.setTimeout(() => expire.current(toast.id), BRIEF_TOAST_CONFIG.autoHideMs);
    return () => window.clearTimeout(timer);
  }, [paused, toast.id, toast.updatedAt]);

  return (
    <div data-testid="brief-failure-toast" data-kind={toast.kind}
      onMouseEnter={() => setPaused(true)} onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)} onBlur={() => setPaused(false)}
      className="pointer-events-auto rounded-ctl border border-bad-bd bg-surface shadow-pop p-3 text-sm text-ink">
      <div className="flex items-start gap-2">
        <CircleX className="w-4 h-4 mt-0.5 shrink-0 text-bad" aria-hidden="true" />
        <p className="flex-1 min-w-0 break-words">{toastMessage(toast)}</p>
        <button type="button" onClick={() => onDismiss(toast.id)} aria-label="Đóng thông báo"
          className="p-0.5 rounded-ctl text-muted hover:text-ink hover:bg-structure-2 shrink-0">
          <X className="w-4 h-4" />
        </button>
      </div>
      {toast.kind === "single" && (
        <div className="mt-2 flex justify-end">
          <button type="button" onClick={() => onViewAlert(toast.alertId, toast.id)}
            className="rounded-ctl border border-line bg-surface hover:bg-structure-2 px-2.5 py-1 text-xs font-semibold text-ink">
            Xem alert
          </button>
        </div>
      )}
    </div>
  );
};
