import React, { useEffect, useRef } from "react";
import { Link2, TriangleAlert, X } from "lucide-react";
import { describeSource, locateCitedSpan, type BriefClaim, type CitedSpan } from "./briefClaims";
import type { SourceState } from "./sourceApi";

interface ClaimSpanProps {
  claim: BriefClaim;
  active: boolean;
  panelId: string;
  onActivate: (claim: BriefClaim) => void;
  onClear: () => void;
  children: React.ReactNode;
}

/**
 * Claim có citation: focus bằng bàn phím hoặc bấm để mở đối chiếu nguồn. Gạch chân chấm khi
 * chưa chọn, gạch chân liền và viền khi đang chọn, để không chỉ dựa vào màu.
 */
export const ClaimSpan: React.FC<ClaimSpanProps> = ({ claim, active, panelId, onActivate, onClear, children }) => (
  <span
    role="button"
    tabIndex={0}
    data-claim-id={claim.id}
    aria-expanded={active}
    aria-controls={active ? panelId : undefined}
    aria-describedby={active ? panelId : undefined}
    onFocus={() => onActivate(claim)}
    onClick={() => onActivate(claim)}
    onKeyDown={event => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onActivate(claim); }
      if (event.key === "Escape") { event.stopPropagation(); onClear(); }
    }}
    className={`cursor-pointer rounded-sm underline underline-offset-4 decoration-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
      active ? "decoration-solid decoration-accent bg-accent-soft outline outline-2 outline-accent" : "decoration-dotted decoration-muted"}`}
  >
    {children}
  </span>
);

function spanNote(span: CitedSpan): { text: string; warn: boolean } {
  switch (span.kind) {
    case "quote":
      return { text: "Câu được cite (khớp nguyên văn quote của claim) được đánh dấu trong thẻ.", warn: false };
    case "quote_missing":
      return { text: "Quote của claim KHÔNG có trong thẻ này. Citation có thể trỏ sai thẻ; đối chiếu lại trước khi dùng.", warn: true };
    case "overlap":
      return { text: `BriefResult v1 không gửi quote theo claim. Câu được đánh dấu là câu trùng nhiều từ nhất với claim (${span.shared.length}/${span.claimTokens} từ: ${span.shared.join(", ")}); chỉ là gợi ý, cần tự đối chiếu.`, warn: false };
    case "no_match":
      return { text: "BriefResult v1 không gửi quote theo claim và không tìm được câu nào trùng ít nhất 2 từ với claim (claim và nguồn có thể khác ngôn ngữ). Hiển thị toàn bộ đoạn được cite để tự đối chiếu.", warn: false };
  }
}

const HighlightedSource: React.FC<{ text: string; span: CitedSpan }> = ({ text, span }) => {
  const box = useRef<HTMLQuoteElement>(null);
  const hasMark = span.kind === "quote" || span.kind === "overlap";
  useEffect(() => {
    const mark = box.current?.querySelector("mark");
    if (box.current && mark) box.current.scrollTop = Math.max(0, mark.offsetTop - box.current.offsetTop - 24);
  }, [text, hasMark]);
  return (
    <blockquote ref={box} data-testid="citation-source-text"
      className="max-h-64 overflow-y-auto whitespace-pre-wrap break-words border-l-2 border-line-strong pl-3 text-ink">
      {hasMark ? <>
        {text.slice(0, span.start)}
        <mark data-testid="cited-span" className="rounded-sm bg-warn-bg px-0.5 font-semibold text-ink underline decoration-2 underline-offset-2">
          <span className="sr-only">[Bắt đầu câu được cite] </span>{text.slice(span.start, span.end)}<span className="sr-only"> [Kết thúc câu được cite]</span>
        </mark>
        {text.slice(span.end)}
      </> : text}
    </blockquote>
  );
};

interface ClaimEvidenceProps {
  claim: BriefClaim;
  panelId: string;
  briefReferences: string[];
  getSource: (sourceId: string) => SourceState | undefined;
  loadSource: (sourceId: string) => void;
  /** Link mở tài liệu .md (development) qua viewer của backend. */
  documentHref: (sourceId: string) => string;
  onClose: () => void;
}

/** Thẻ nguồn của một claim: loại thẻ, mã thẻ và câu được cite, đủ mọi citation của claim. */
export const ClaimEvidence: React.FC<ClaimEvidenceProps> = ({ claim, panelId, briefReferences, getSource, loadSource, documentHref, onClose }) => {
  // Khóa theo id + citation, không theo object, để lỗi tải không gây vòng tải lại mỗi lần render.
  const citationKey = JSON.stringify([claim.id, claim.citations.map(c => c.sourceId)]);
  useEffect(() => {
    for (const citation of claim.citations) {
      if (describeSource(citation.sourceId).kind !== "development_doc") loadSource(citation.sourceId);
    }
  }, [citationKey, loadSource]);

  const total = claim.citations.length;
  return (
    <div id={panelId} role="region" aria-live="polite" aria-label={`Nguồn được cite cho claim (${total} citation)`}
      data-testid="claim-evidence" data-claim-id={claim.id}
      className="mt-2 rounded-ctl border-2 border-accent bg-surface p-3 text-xs font-sans text-ink space-y-3">
      <div className="flex items-start justify-between gap-2">
        <p className="font-semibold flex items-center gap-1.5">
          <Link2 className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
          Đối chiếu claim với nguồn: {total} citation
        </p>
        <button type="button" onClick={onClose} aria-label="Ẩn đối chiếu nguồn"
          className="p-0.5 rounded-ctl text-muted hover:text-ink hover:bg-structure-2 shrink-0">
          <X className="w-3.5 h-3.5" aria-hidden="true" />
        </button>
      </div>
      <ol className="space-y-3">
        {claim.citations.map((citation, index) => {
          const descriptor = describeSource(citation.sourceId);
          const state = descriptor.kind === "development_doc" ? undefined : getSource(citation.sourceId);
          const listed = briefReferences.includes(citation.sourceId);
          const span = state?.status === "ready" ? locateCitedSpan(state.source.text, claim.text, citation.quote) : null;
          const note = span ? spanNote(span) : null;
          return (
            <li key={`${claim.id}:${index}`} data-testid="claim-citation" data-source-id={citation.sourceId}
              data-source-kind={descriptor.kind} data-span={span?.kind ?? ""}
              className="space-y-1.5 border-t border-line pt-2 first:border-t-0 first:pt-0">
              <p className="flex flex-wrap gap-x-3 gap-y-0.5">
                <span className="font-semibold">Citation {index + 1}/{total}</span>
                <span>Loại thẻ: <span data-testid="citation-kind" className="font-semibold">{descriptor.kindLabel}</span></span>
                <span className="min-w-0 break-all">Mã thẻ: <code data-testid="citation-id" className="font-mono">{citation.sourceId}</code></span>
              </p>
              {descriptor.note && <p className="text-muted">{descriptor.note}</p>}
              {!listed && (
                <p data-testid="citation-unlisted" className="flex items-start gap-1.5 font-semibold text-warn">
                  <TriangleAlert className="w-3.5 h-3.5 mt-0.5 shrink-0" aria-hidden="true" />
                  Cảnh báo: mã thẻ này không có trong danh sách nguồn (source_references) của brief.
                </p>
              )}
              {citation.quote && (
                <p>Quote của claim: <q data-testid="citation-quote" className="italic">{citation.quote}</q></p>
              )}
              {descriptor.kind === "development_doc" && (
                <p>Không tải nội dung tài liệu .md vào đây; <a href={documentHref(citation.sourceId)} target="_blank"
                  rel="noopener noreferrer" className="text-accent underline">mở tài liệu để đối chiếu</a>.</p>
              )}
              {state?.status === "loading" && <p>Đang tải thẻ nguồn…</p>}
              {state?.status === "error" && (
                <p data-testid="citation-error" className="flex items-start gap-1.5 text-bad">
                  <TriangleAlert className="w-3.5 h-3.5 mt-0.5 shrink-0" aria-hidden="true" />{state.message}
                </p>
              )}
              {state?.status === "ready" && span && note && <>
                <p className="font-semibold">{state.source.title}</p>
                <p className="text-muted">{[state.source.publisher, state.source.revision, state.source.section,
                  state.source.page && `PDF trang ${state.source.page}`].filter(Boolean).join(" · ")}</p>
                <p data-testid="citation-span-note" className={note.warn ? "flex items-start gap-1.5 font-semibold text-warn" : "text-muted"}>
                  {note.warn && <TriangleAlert className="w-3.5 h-3.5 mt-0.5 shrink-0" aria-hidden="true" />}
                  {note.text}
                </p>
                <HighlightedSource text={state.source.text} span={span} />
              </>}
            </li>
          );
        })}
      </ol>
    </div>
  );
};
