import React from "react";
import { AlertTriangle, Info } from "lucide-react";
import { degradedBanner, detectorNotice } from "./detectorHealth";
import type { DetectorHealth } from "./detectorHealth";

interface DegradedBannerProps {
  health: DetectorHealth | null | undefined;
}

// Banner cố định (không có nút đóng) khi monitor báo detector suy giảm trên đúng model đang chạy (F13).
// Runbook: deployment/RUNBOOK.md, mục "Sức khỏe model". Không đổi priority/score; chỉ hiển thị.
// Trạng thái không dùng được (thiếu file, file cũ, model khác) hiện một dòng trung tính, không màu đỏ.
export const DegradedBanner: React.FC<DegradedBannerProps> = ({ health }) => {
  const model = degradedBanner(health);
  if (!model) {
    const notice = detectorNotice(health);
    if (!notice) return null;
    return (
      <div
        role="status"
        data-testid="detector-status-notice"
        data-kind={notice.kind}
        className="border-b border-line bg-chip-bg text-ink px-6 py-1.5 text-xs"
      >
        <div className="max-w-[1400px] mx-auto flex flex-wrap items-start gap-x-3 gap-y-1">
          <Info className="w-3.5 h-3.5 mt-0.5 shrink-0 text-muted" aria-hidden="true" />
          <span data-testid="detector-status-notice-text">{notice.text}</span>
          {notice.lastRun ? <span className="text-muted">{notice.lastRun}</span> : null}
        </div>
      </div>
    );
  }
  return (
    <div
      role="alert"
      data-testid="detector-degraded-banner"
      className="sticky top-0 z-40 border-b border-bad-bd bg-bad-bg text-bad px-6 py-2 text-sm"
    >
      <div className="max-w-[1400px] mx-auto flex flex-wrap items-start gap-x-3 gap-y-1">
        <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" aria-hidden="true" />
        <strong data-testid="detector-degraded-title">{model.title}</strong>
        <span>{model.reason}</span>
        <span data-testid="detector-degraded-last-run">{model.lastRun}</span>
        <span>{model.guidance}</span>
        {model.runbookUrl ? (
          <a
            href={model.runbookUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="underline font-semibold"
            data-testid="detector-degraded-runbook"
          >
            Runbook chế độ suy giảm
          </a>
        ) : (
          <span data-testid="detector-degraded-runbook">Runbook: deployment/RUNBOOK.md, mục "Sức khỏe model"</span>
        )}
      </div>
    </div>
  );
};
