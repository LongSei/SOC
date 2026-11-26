import React from "react";
import { AlertTriangle, BookOpen, CheckSquare, FileText, ExternalLink, Info, X } from "lucide-react";
import type { BriefResult } from "../types";
import { SourceReference } from "./SourceReference";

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

  const isFailure = brief.status === "failure";

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40 backdrop-blur-sm">
      <div className="rounded-card border border-line bg-structure p-[3px] shadow-pop w-full max-w-2xl max-h-[85vh] flex flex-col overflow-hidden animate-in fade-in zoom-in-95 duration-150">
        <div className="rounded-inner border border-line bg-surface flex flex-col max-h-[calc(85vh-6px)] overflow-hidden">
          <div className="flex items-center justify-between px-5 py-3.5 border-b border-line bg-structure text-structure-ink">
            <div className="flex items-center gap-2">
              <BookOpen className="w-5 h-5 text-accent" />
              <div>
                <h3 className="text-sm font-bold text-ink">Incident Brief & Playbook Checklist</h3>
                <p className="text-[11px] text-muted font-mono">Job: {brief.job_id} • Alert: {brief.alert_id}</p>
              </div>
            </div>
            <button
              onClick={onClose}
              className="p-1 rounded-ctl text-muted hover:text-ink hover:bg-structure-2 transition"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          <div className="p-5 overflow-y-auto space-y-4">
            {/* Fallback Status Banner */}
            {isFailure && (
              <div role="alert" className="bg-amber-50 border border-amber-300 p-3.5 rounded-ctl flex items-start gap-2.5">
                <AlertTriangle className="w-4 h-4 text-amber-600 mt-0.5 shrink-0" />
                <div className="text-xs text-amber-900 space-y-1">
                  <p className="font-semibold">
                    Fallback an toàn — Không thể tạo Brief có căn cứ ({brief.error_code || "ERR_UNKNOWN"})
                  </p>
                  <p className="text-[11px] text-amber-800">
                    Alert và mức ưu tiên ML vẫn được giữ nguyên. Cần xem xét thủ công các đặc trưng luồng mạng và nhật ký liên quan.
                  </p>
                </div>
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

            {/* Uncertainty & Limitations */}
            {brief.uncertainty && (
              <div className="bg-page border border-line p-3.5 rounded-ctl">
                <h4 className="text-xs font-semibold text-muted uppercase tracking-wider flex items-center gap-1.5 mb-1.5">
                  <Info className="w-3.5 h-3.5 text-muted" />
                  Giới Hạn & Độ Không Chắc Chắn
                </h4>
                <p className="text-xs text-ink leading-relaxed font-sans">{brief.uncertainty}</p>
              </div>
            )}

            {/* Checklist */}
            <div>
              <h4 className="text-xs font-semibold text-muted uppercase tracking-wider flex items-center gap-1.5 mb-2.5">
                <CheckSquare className="w-4 h-4 text-good" />
                Checklist Điều Tra Theo Playbook
              </h4>
              {brief.checklist.length === 0 ? (
                <p className="text-xs text-muted italic">
                  Không có bước đề xuất tự động từ playbook trong lần xử lý này.
                </p>
              ) : (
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
              )}
            </div>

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
                      <SourceReference key={`${brief.job_id}:${brief.corpus_version}:${ref}`} sourceId={ref}
                        corpusVersion={brief.corpus_version} indexVersion={brief.index_version} />
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {/* Traceability Metadata */}
            <div className="pt-2 border-t border-line text-[10px] font-mono text-muted flex flex-wrap gap-x-4 gap-y-1">
              <span>model: {brief.model_version || "N/A"}</span>
              <span>prompt: {brief.prompt_version || "N/A"}</span>
              <span>corpus: {brief.corpus_version || "N/A"}</span>
              <span>index: {brief.index_version || "N/A"}</span>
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
