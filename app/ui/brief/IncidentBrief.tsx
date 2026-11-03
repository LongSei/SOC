import React from "react";
import { BookOpen, CheckSquare, AlertCircle, FileText, ExternalLink, X } from "lucide-react";
import type { BriefResult } from "../types";

interface IncidentBriefProps {
  brief: BriefResult | null;
  isLoading: boolean;
  onClose: () => void;
}

export const IncidentBrief: React.FC<IncidentBriefProps> = ({ brief, isLoading, onClose }) => {
  if (isLoading) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40 backdrop-blur-sm">
        <div className="rounded-card border border-line bg-structure p-[3px] shadow-pop max-w-md w-full animate-in fade-in zoom-in-95 duration-150">
          <div className="rounded-inner border border-line bg-surface p-8 text-center">
            <div className="animate-spin w-8 h-8 border-4 border-accent border-t-transparent rounded-full mx-auto mb-4" />
            <p className="text-sm font-semibold text-ink">Đang tải Incident Brief từ RAG/LLM Store...</p>
          </div>
        </div>
      </div>
    );
  }

  if (!brief) return null;

  const isMock = /(^|[-_])(mock|stub|fake|fault)([-_]|$)/i.test(brief.model_version || "");
  const generationLabel = isMock
    ? "MOCK / STUB — chưa gọi LLM thật"
    : brief.model_version?.startsWith("gemini-")
      ? "LLM — Gemini (theo model version)"
      : "Chưa xác định nguồn sinh brief";
  const failed = brief.status === "failure";

  return (
    <div role="dialog" aria-modal="true" aria-label="Incident Brief" className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40 backdrop-blur-sm">
      <div className="rounded-card border border-line bg-structure p-[3px] shadow-pop w-full max-w-2xl max-h-[85vh] flex flex-col overflow-hidden animate-in fade-in zoom-in-95 duration-150">
        <div className="rounded-inner border border-line bg-surface flex flex-col max-h-[calc(85vh-6px)] overflow-hidden">
          <div className="flex items-center justify-between px-5 py-3.5 border-b border-line bg-structure text-structure-ink">
            <div className="flex items-center gap-2">
              <BookOpen className="w-5 h-5 text-accent" />
              <div>
                <h3 className="text-sm font-bold text-ink">Incident Brief & Playbook Checklist</h3>
                <p className="text-[11px] text-muted font-mono">Job: {brief.job_id} • Alert: {brief.alert_id}</p>
                <p className="text-[11px] text-muted font-mono break-all">Run: {brief.run_id} • Event: {brief.event_id}</p>
              </div>
            </div>
            <button
              onClick={onClose}
              aria-label="Đóng Incident Brief"
              className="p-1 rounded-ctl text-muted hover:text-ink hover:bg-structure-2 transition"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          <div className="p-5 overflow-y-auto space-y-4">
            <div className="rounded-ctl border border-warn-bd bg-warn-bg p-3 text-xs text-ink space-y-1">
              <p className="font-semibold">{generationLabel}</p>
              <p className="font-mono break-all">Model: {brief.model_version || "N/A"} • Schema: {brief.schema_version}</p>
              {isMock && <p>Nội dung giả lập để kiểm tích hợp, không dùng làm kết luận điều tra.</p>}
            </div>
            {failed && (
              <div role="alert" className="rounded-ctl border border-bad-bd bg-bad-bg p-3 text-xs text-bad">
                <p className="font-semibold">Tạo brief thất bại. Alert vẫn được giữ để xem xét.</p>
                <p className="font-mono">Mã lỗi: {brief.error_code || "Không có mã lỗi"}</p>
              </div>
            )}
            {/* Summary Box */}
            <div className="bg-info-bg border border-info-bd p-4 rounded-ctl">
              <h4 className="text-xs font-semibold text-info uppercase tracking-wider flex items-center gap-1.5 mb-2">
                <FileText className="w-4 h-4 text-info" />
                Tóm Tắt Sự Kiện (Incident Summary)
              </h4>
              <p className="text-xs text-ink leading-relaxed font-sans">{brief.summary}</p>
            </div>

            {/* Checklist */}
            {!failed && <div>
              <h4 className="text-xs font-semibold text-muted uppercase tracking-wider flex items-center gap-1.5 mb-2.5">
                <CheckSquare className="w-4 h-4 text-good" />
                Checklist Điều Tra Theo Playbook
              </h4>
              <div className="space-y-2">
                {brief.checklist.map((item, idx) => (
                  <label
                    key={idx}
                    className="flex items-start gap-2.5 p-2.5 rounded-ctl bg-page border border-line hover:border-structure-line cursor-pointer transition text-xs text-ink"
                  >
                    <input type="checkbox" className="mt-0.5 rounded border-line text-accent focus:ring-0 accent-blue-600" />
                    <span className="font-sans leading-normal">{item}</span>
                  </label>
                ))}
              </div>
            </div>}

            {/* References */}
            {brief.source_references && brief.source_references.length > 0 && (
              <div>
                <h4 className="text-xs font-semibold text-muted uppercase tracking-wider flex items-center gap-1.5 mb-2">
                  <ExternalLink className="w-3.5 h-3.5 text-accent" />
                  Căn Cứ & Tài Liệu Tham Chiếu
                </h4>
                <ul className="space-y-1.5 text-xs font-mono">
                  {brief.source_references.map((ref, idx) => (
                    <li key={idx} className="bg-page px-3 py-1.5 rounded-ctl border border-line flex items-center justify-between text-accent">
                      <span>{ref}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {/* Uncertainty & Provenance */}
            <div className="pt-3 border-t border-line text-[11px] text-muted flex flex-wrap justify-between items-center gap-2">
              <div className="flex items-center gap-1.5">
                <AlertCircle className="w-3.5 h-3.5 text-warn" />
                <span>{brief.uncertainty || "Đánh giá sơ bộ bởi LLM worker."}</span>
              </div>
              <div className="font-mono text-[10px] text-muted">
                Prompt: {brief.prompt_version || "N/A"} • Corpus: {brief.corpus_version || "N/A"}
              </div>
            </div>
          </div>

          <div className="px-5 py-3 border-t border-line bg-structure flex justify-end">
            <button
              onClick={onClose}
              className="rounded-ctl bg-accent hover:bg-accent/90 text-white px-4 py-1.5 text-xs font-semibold shadow-sm transition"
            >
              Đã xem xét
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
