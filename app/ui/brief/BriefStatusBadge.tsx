import React from "react";
import { Bot, CircleHelp, CircleMinus, CircleX, Cog, FlaskConical, Hourglass } from "lucide-react";
import { STATUS_DISCLAIMER, type BriefOrigin, type BriefStatusView } from "./briefStatus";

// Màu chỉ bổ trợ: mỗi trạng thái có biểu tượng và nhãn chữ riêng. Không dùng màu "tốt"
// để tránh hiểu nhầm brief đã được xác minh.
const TONE: Record<BriefOrigin, { icon: React.ElementType; className: string }> = {
  llm: { icon: Bot, className: "border-info-bd bg-info-bg text-info" },
  deterministic: { icon: Cog, className: "border-line-strong bg-page text-ink" },
  mock: { icon: FlaskConical, className: "border-warn-bd bg-warn-bg text-warn" },
  failure: { icon: CircleX, className: "border-bad-bd bg-bad-bg text-bad" },
  unknown: { icon: CircleHelp, className: "border-warn-bd bg-warn-bg text-warn" },
  pending: { icon: Hourglass, className: "border-line-strong bg-page text-muted" },
  none: { icon: CircleMinus, className: "border-line-strong bg-page text-muted" },
};

function reasonText(status: BriefStatusView): string {
  if (status.reason) return `${status.reason.label} (${status.reason.code})`;
  if (status.origin === "failure") return "Không có mã lỗi";
  if (status.origin === "deterministic") return "Không có dữ liệu (BriefResult v1 chưa có trường lý do fallback)";
  return "Không áp dụng";
}

function guardText(status: BriefStatusView): string {
  const { guard } = status;
  if (!guard.available || guard.dropped === null) return "Không có dữ liệu";
  return guard.proposed !== null ? `${guard.dropped} trên ${guard.proposed} claim đề xuất` : `${guard.dropped} claim`;
}

export const BriefStatusBadge: React.FC<{ status: BriefStatusView }> = ({ status }) => {
  const tone = TONE[status.origin];
  const Icon = tone.icon;
  const rows: [string, string, string][] = [
    ["Lý do lỗi / fallback", reasonText(status), "brief-reason"],
    ["Claim bị guard loại", guardText(status), "brief-guard"],
    ["Tạo lúc", status.createdAt ?? "Không có", "brief-created"],
    ["Prompt", status.promptVersion ?? "Không có", "brief-prompt"],
    ["Model", status.modelVersion ?? "Không có", "brief-model"],
  ];
  return (
    <section aria-label="Trạng thái brief" data-testid="brief-status" className="rounded-ctl border border-line bg-page p-3 space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold text-muted">Nguồn sinh brief:</span>
        <span data-testid="brief-origin" data-origin={status.origin}
          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${tone.className}`}>
          <Icon className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
          <span>{status.originLabel}</span>
        </span>
      </div>
      <p data-testid="brief-trust" className="text-xs text-ink">{status.trustNote}</p>
      {/* Chưa có BriefResult: không có lý do/guard/version để liệt kê. */}
      {status.originBasis !== "alert" && <>
      <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-1 text-xs">
        {rows.map(([label, value, testId]) => (
          <div key={label} className="min-w-0">
            <dt className="inline font-semibold text-muted">{label}: </dt>
            <dd data-testid={testId} className="inline break-words">{value}</dd>
          </div>
        ))}
      </dl>
      {status.guard.byReason.length > 0 && (
        <ul data-testid="brief-guard-reasons" aria-label="Claim bị loại theo lý do" className="text-xs text-muted list-disc pl-5">
          {status.guard.byReason.map(([reason, n]) => <li key={reason}><code>{reason}</code>: {n}</li>)}
        </ul>
      )}
      <p className="text-[11px] text-muted">{status.guard.note}</p>
      </>}
      {status.originBasis === "model_version" && (
        <p className="text-[11px] text-muted">Nguồn sinh suy từ model_version; BriefResult v1 chưa có trường ghi rõ brief do LLM hay tất định.</p>
      )}
      <p className="text-[11px] text-muted">{STATUS_DISCLAIMER}</p>
    </section>
  );
};
