import React, { useEffect, useRef, useState } from "react";
import { CircleX, X } from "lucide-react";
import { BRIEF_TOAST_CONFIG, toastMessage, type BriefToast } from "./briefToastModel";

interface BriefFailureToastsProps {
  toasts: BriefToast[];
  onViewAlert: (alertId: string, toastId: string) => void;
  onDismiss: (toastId: string) => void;
  onExpire: (toastId: string) => void;
  /**
   * Chiều cao vùng an toàn cần chừa ở cuối trang (px): chiều cao chồng toast + khoảng cách mép dưới.
   * 0 khi không có toast. App dùng để thêm khoảng trống cuối trang, nên nút cuối bảng (ví dụ "Tải thêm")
   * luôn cuộn được lên trên chồng toast thay vì bị che.
   */
  onSafeAreaChange?: (px: number) => void;
}

/** Khoảng cách mép dưới của vùng toast (bottom-4) cộng khoảng hở giữa toast và nội dung phía trên. */
export const TOAST_SAFE_AREA_GAP_PX = 16 + 12;

// Vùng thông báo không chặn thao tác: không phủ màn hình, không lấy focus, đọc lịch sự (polite).
export const BriefFailureToasts: React.FC<BriefFailureToastsProps> = ({
  toasts, onViewAlert, onDismiss, onExpire, onSafeAreaChange,
}) => {
  const region = useRef<HTMLDivElement>(null);
  const report = useRef(onSafeAreaChange);
  report.current = onSafeAreaChange;
  useEffect(() => {
    const el = region.current;
    if (!el) return;
    const update = () => {
      const height = el.getBoundingClientRect().height;
      report.current?.(height > 0 ? Math.ceil(height) + TOAST_SAFE_AREA_GAP_PX : 0);
    };
    update();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(update);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  // Vùng toast có chiều cao tối đa theo viewport (màn hình thấp vẫn còn chỗ cho bảng và nút "Tải thêm");
  // khi tràn thì cuộn trong vùng toast, giữ toast mới nhất (ở cuối) trong tầm nhìn.
  useEffect(() => {
    const el = region.current;
    if (el && el.scrollHeight > el.clientHeight) el.scrollTop = el.scrollHeight;
  }, [toasts]);

  return (
    <div ref={region} role="status" aria-live="polite" aria-label="Thông báo brief lỗi"
      className="fixed bottom-4 right-4 z-[60] flex flex-col gap-2 w-[min(24rem,calc(100vw-2rem))] max-h-[min(40vh,30rem)] overflow-y-auto overscroll-contain pointer-events-none">
      {toasts.map(toast => (
        <ToastItem key={toast.id} toast={toast} onViewAlert={onViewAlert} onDismiss={onDismiss} onExpire={onExpire} />
      ))}
    </div>
  );
};

const ToastItem: React.FC<{ toast: BriefToast } & Omit<BriefFailureToastsProps, "toasts" | "onSafeAreaChange">> = ({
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
      {toast.kind === "single" && toast.viewError && (
        <p data-testid="brief-toast-view-error" className="mt-2 text-xs text-bad break-words">{toast.viewError}</p>
      )}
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
