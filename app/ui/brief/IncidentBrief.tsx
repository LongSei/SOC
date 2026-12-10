import React from "react";
import { BookOpen, CheckSquare, FileText, ExternalLink, Info, X } from "lucide-react";
import type { BriefResult } from "../types";
import { SourceReference } from "./SourceReference";
import { splitBriefSummary, summaryParts } from "./briefPresentation";

// Encode source paths as one segment; source text is always rendered as plain React text.
const referenceHref = (ref: string): string => {
  const hash = ref.indexOf("#");
  const file = hash >= 0 ? ref.slice(0, hash) : ref;
  const anchor = hash >= 0 ? ref.slice(hash + 1) : "";
  return `/api/v1/references/${encodeURIComponent(file)}${anchor ? `#${encodeURIComponent(anchor)}` : ""}`;
};

interface IncidentBriefProps {
  brief: BriefResult | null;
  isLoading: boolean;
  onClose: () => void;
}

export const IncidentBrief: React.FC<IncidentBriefProps> = ({ brief, isLoading, onClose }) => {
  if (isLoading) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/40 backdrop-blur-sm">
        <div role="status" className="rounded-card border border-line bg-surface p-8 shadow-pop max-w-md w-full text-center">
          <div className="animate-spin w-8 h-8 border-4 border-accent border-t-transparent rounded-full mx-auto mb-4" />
          <p className="text-sm font-semibold text-ink">Đang tải Incident Brief từ RAG/LLM Store...</p>
        </div>
      </div>
    );
  }
  if (!brief) return null;

  const isMock = /(^|[-_])(mock|stub|fake|fault)([-_]|$)/i.test(brief.model_version || "");
  const generationLabel = isMock ? "MOCK / STUB — chưa gọi LLM thật"
    : brief.model_version?.startsWith("gemini-") ? "LLM — Gemini (theo model version)"
    : "Chưa xác định nguồn sinh brief";
  const failed = brief.status === "failure";
  // Only known core statements are separated. Failure and legacy/unknown prose remain intact.
  const summary = failed ? { core: null, body: brief.summary } : splitBriefSummary(brief.summary);

  return (
    <div role="dialog" aria-modal="true" aria-label="Incident Brief" className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-black/40 backdrop-blur-sm">
      <div className="rounded-card border border-line bg-structure p-[3px] shadow-pop w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden">
        <div className="rounded-inner border border-line bg-surface flex flex-col min-h-0">
          <div className="flex items-start justify-between gap-3 px-4 sm:px-5 py-3.5 border-b border-line">
            <div className="flex items-start gap-2 min-w-0">
              <BookOpen className="w-5 h-5 mt-0.5 shrink-0 text-accent" />
              <div className="min-w-0">
                <h3 className="text-base font-bold text-ink">Investigation Brief</h3>
                <p className="text-xs text-muted break-all">Event: {brief.event_id}</p>
              </div>
            </div>
            <button type="button" onClick={onClose} aria-label="Đóng Incident Brief"
              className="p-1 rounded-ctl text-muted hover:text-ink hover:bg-structure-2 shrink-0">
              <X className="w-4 h-4" />
            </button>
          </div>

          <div className="p-4 sm:p-5 overflow-y-auto min-h-0 space-y-5">
            <div className="text-xs text-muted space-y-1">
              <p className={isMock ? "font-semibold text-warn" : ""}>{generationLabel}</p>
              {isMock && <p>Nội dung giả lập để kiểm tích hợp, không dùng làm kết luận điều tra.</p>}
            </div>

            {failed && (
              <div role="alert" className="rounded-ctl border border-bad-bd bg-bad-bg p-3 text-sm text-bad">
                <p className="font-semibold">Tạo brief thất bại. Alert vẫn được giữ để xem xét.</p>
                <p className="text-xs font-mono break-all mt-1">Mã lỗi: {brief.error_code || "Không có mã lỗi"}</p>
                <p className="text-xs mt-1">Không có nội dung brief để dựa vào. Analyst cần xem trực tiếp dữ liệu flow của alert (nút Xem chi tiết flow trên bảng alert).</p>
              </div>
            )}

            <section aria-label="Tóm tắt sự kiện" data-testid="brief-summary" className="space-y-3">
              {summary.core && (
                <div data-testid="brief-core-status" className="bg-info-bg border border-info-bd p-4 rounded-ctl">
                  <h4 className="text-xs font-semibold text-info uppercase tracking-wider mb-2">Trạng thái xem xét</h4>
                  <p className="text-sm sm:text-base font-semibold text-ink leading-relaxed">{summary.core}</p>
                </div>
              )}
              {summary.body && (
                <div>
                  <h4 className="text-xs font-semibold text-muted uppercase tracking-wider flex items-center gap-1.5 mb-2">
                    <FileText className="w-4 h-4 shrink-0" />
                    {summary.core ? "Quan sát chính" : "Tóm tắt sự kiện"}
                  </h4>
                  <p data-testid="brief-observations" className="text-sm text-ink leading-relaxed whitespace-pre-wrap break-words">
                    {summaryParts(summary.body).map((part, index) => part.emphasized
                      ? <strong key={index} className="font-semibold">{part.text}</strong>
                      : <React.Fragment key={index}>{part.text}</React.Fragment>)}
                  </p>
                </div>
              )}
            </section>

            {!failed && brief.checklist.length > 0 && (
              <section aria-label="Checklist xác minh" data-testid="brief-checklist">
                <h4 className="text-xs font-semibold text-muted uppercase tracking-wider flex items-center gap-1.5 mb-2">
                  <CheckSquare className="w-4 h-4 shrink-0" />Checklist xác minh
                </h4>
                <p className="text-xs text-muted mb-3">Giữ điều kiện áp dụng của từng bước. Dấu tích chỉ hỗ trợ theo dõi trong lần mở này.</p>
                <ol className="space-y-2">
                  {brief.checklist.map((item, idx) => (
                    <li key={`${brief.job_id}:${idx}`}>
                      <label className="flex items-start gap-3 p-3 rounded-ctl bg-page border border-line cursor-pointer text-sm text-ink">
                        <input type="checkbox" className="mt-1 shrink-0 rounded border-line text-accent accent-blue-600" />
                        <span className="text-muted text-xs mt-0.5 shrink-0" aria-hidden="true">{idx + 1}.</span>
                        <span data-testid="brief-checklist-text" className="min-w-0 leading-relaxed whitespace-pre-wrap break-words">{item}</span>
                      </label>
                    </li>
                  ))}
                </ol>
              </section>
            )}

            {brief.uncertainty && (
              <section aria-label="Thiếu dữ kiện và giới hạn" data-testid="brief-uncertainty" className="bg-page border border-line p-3.5 rounded-ctl">
                <h4 className="text-xs font-semibold text-muted flex items-center gap-1.5 mb-2">
                  <Info className="w-4 h-4 shrink-0" />Thiếu dữ kiện & giới hạn kết luận
                </h4>
                <p className="text-sm text-ink leading-relaxed whitespace-pre-wrap break-words">{brief.uncertainty}</p>
              </section>
            )}

            {brief.source_references?.length > 0 && (
              <section aria-label="Nguồn tham chiếu">
                <h4 className="text-xs font-semibold text-muted uppercase tracking-wider flex items-center gap-1.5 mb-2">
                  <ExternalLink className="w-4 h-4 shrink-0" />Nguồn tham chiếu
                </h4>
                <ul className="space-y-2 text-xs font-mono">
                  {brief.source_references.map((ref, idx) => (
                    <li key={idx}>
                      {ref.split("#")[0].endsWith(".md") ? (
                        <a href={referenceHref(ref)} target="_blank" rel="noopener noreferrer"
                          className="text-accent underline break-all">{ref}</a>
                      ) : (
                        <SourceReference key={`${brief.job_id}:${brief.corpus_version}:${ref}`} sourceId={ref}
                          corpusVersion={brief.corpus_version} indexVersion={brief.index_version} />
                      )}
                    </li>
                  ))}
                </ul>
              </section>
            )}

            <details className="border-t border-line pt-3 text-xs text-muted">
              <summary className="cursor-pointer font-semibold py-1">Phiên bản & thông tin truy vết</summary>
              <dl className="mt-3 space-y-2 font-mono break-all">
                {[
                  ["Job", brief.job_id], ["Alert", brief.alert_id], ["Run", brief.run_id], ["Event", brief.event_id],
                  ["Model", brief.model_version], ["Schema", brief.schema_version], ["Prompt", brief.prompt_version],
                  ["Corpus", brief.corpus_version], ["Index", brief.index_version],
                ].map(([label, value]) => (
                  <div key={label}><dt className="inline font-semibold">{label}: </dt><dd className="inline">{value || "N/A"}</dd></div>
                ))}
              </dl>
            </details>
          </div>

          <div className="px-5 py-3 border-t border-line bg-structure flex justify-end shrink-0">
            <button type="button" onClick={onClose}
              className="rounded-ctl bg-accent hover:bg-accent/90 text-white px-4 py-1.5 text-sm font-semibold shadow-sm">
              Đóng Brief
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
