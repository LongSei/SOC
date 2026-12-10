import React from "react";
import { AlertTriangle } from "lucide-react";
import { degradedBanner } from "./detectorHealth";
import type { DetectorHealth } from "./detectorHealth";

interface DegradedBannerProps {
  health: DetectorHealth | null | undefined;
}

// Banner cố định (không có nút đóng) khi monitor báo detector suy giảm (F13). Runbook: deployment/RUNBOOK.md,
// mục "Sức khỏe model". Không đổi priority/score; chỉ hiển thị.
export const DegradedBanner: React.FC<DegradedBannerProps> = ({ health }) => {
  const model = degradedBanner(health);
  if (!model) return null;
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
