import React, { useState } from "react";
import { MessageSquareText, X } from "lucide-react";
import type { Alert } from "../types";
import { AlertTable } from "./AlertTable";
import { runAlertFilter, translateQuestion, type NlTranslation } from "./nlApi";
import {
  filterToChips,
  isEmptyFilter,
  removeChip,
  setNumber,
  type AlertFilter,
  type FilterChip,
} from "./nlFilter";

interface NlAlertSearchProps {
  policyVersion?: string;
  onViewFlow: (alert: Alert) => void;
  onViewBrief: (alert: Alert) => void;
  onAction: (alert: Alert, action: "acknowledge" | "escalate" | "false_positive" | "close") => void;
}

// Tìm cảnh báo bằng câu hỏi tự nhiên (issue #195). Bước 1 chỉ dịch câu hỏi thành bộ lọc; analyst
// xem, xóa hoặc sửa chip rồi bấm "Áp dụng" mới chạy truy vấn (chỉ đọc). Không chạy ngầm.
export const NlAlertSearch: React.FC<NlAlertSearchProps> = ({ policyVersion, onViewFlow, onViewBrief, onAction }) => {
  const [question, setQuestion] = useState("");
  const [translation, setTranslation] = useState<NlTranslation | null>(null);
  const [filter, setFilter] = useState<AlertFilter | null>(null);
  const [numberError, setNumberError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<{ items: Alert[]; total: number; filter: AlertFilter } | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);

  const reset = () => {
    setTranslation(null);
    setFilter(null);
    setResults(null);
    setError(null);
    setNumberError(null);
  };

  const handleTranslate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!question.trim()) return;
    setBusy(true);
    reset();
    try {
      const t = await translateQuestion(question.trim());
      setTranslation(t);
      setFilter(t.filter);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không dịch được câu hỏi");
    } finally {
      setBusy(false);
    }
  };

  const handleApply = async () => {
    if (!filter) return;
    setBusy(true);
    setError(null);
    try {
      const res = await runAlertFilter(filter);
      setResults({ items: res.items, total: res.total, filter: res.filter });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không chạy được bộ lọc");
    } finally {
      setBusy(false);
    }
  };

  const handleLoadMore = async () => {
    if (!results) return;
    setLoadingMore(true);
    try {
      const res = await runAlertFilter(results.filter, results.items.length);
      setResults({ ...results, items: [...results.items, ...res.items], total: res.total });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không tải thêm được");
    } finally {
      setLoadingMore(false);
    }
  };

  const editFilter = (next: AlertFilter) => {
    setFilter(next);
    setResults(null); // bộ lọc đổi: kết quả cũ không còn khớp
  };

  const handleNumber = (chip: FilterChip, raw: string) => {
    if (!filter || chip.kind !== "number") return;
    const next = setNumber(filter, chip.field, raw);
    if (next === null) {
      setNumberError(`${chip.label}: giá trị ngoài miền cho phép`);
      return;
    }
    setNumberError(null);
    editFilter(next);
  };

  const chips = filter ? filterToChips(filter) : [];
  const fallback = translation?.translator.fallback_reason;

  return (
    <div className="rounded-card border border-line bg-structure p-[3px] shadow-card mb-4" data-testid="nl-alert-search">
      <div className="rounded-inner border border-line bg-surface p-3 space-y-3">
        <form onSubmit={handleTranslate} className="flex flex-wrap items-center gap-2">
          <MessageSquareText className="w-4 h-4 text-muted" aria-hidden="true" />
          <input
            type="text"
            value={question}
            maxLength={300}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Hỏi bằng câu tự nhiên, ví dụ: cảnh báo UDP ưu tiên cao chưa có tóm tắt trong 1 giờ qua"
            aria-label="Câu hỏi tìm cảnh báo"
            className="flex-1 min-w-[16rem] h-8 px-3 rounded-ctl border border-line bg-surface text-xs text-ink placeholder-muted focus:outline-none focus:border-accent"
          />
          <button type="submit" disabled={busy || !question.trim()}
            className="h-8 px-3 rounded-ctl border border-line bg-surface text-xs text-ink font-semibold hover:border-accent disabled:opacity-50">
            {busy && !filter ? "Đang dịch..." : "Dịch thành bộ lọc"}
          </button>
          {(translation || error) && (
            <button type="button" onClick={reset} className="h-8 px-2 text-xs text-muted underline">Xóa</button>
          )}
        </form>

        {error && <div role="alert" className="text-xs text-bad">{error}</div>}

        {translation && filter && (
          <div className="space-y-2 text-xs">
            <div className="text-muted">
              Bộ dịch: {translation.translator.mode === "llm" ? "LLM (chỉ dịch bộ lọc)" : "bộ luật từ khóa"}
              {fallback && <span className="text-warn"> (LLM không dùng được: {fallback})</span>}
            </div>
            {translation.needs_clarification && (
              <div role="status" className="rounded-ctl border border-warn-bd bg-warn-bg p-2 text-warn">
                <p className="font-semibold">Cần làm rõ trước khi chạy</p>
                {translation.clarification && <p>{translation.clarification}</p>}
                <p>Bộ lọc dưới đây chỉ gồm phần đã hiểu. Kiểm lại trước khi áp dụng.</p>
              </div>
            )}
            <div className="flex flex-wrap items-center gap-1.5" aria-label="Bộ lọc đã dịch">
              {chips.length === 0 && <span className="text-muted">Không có điều kiện lọc (mọi alert).</span>}
              {chips.map((chip) => (
                <span key={chip.id} className="inline-flex items-center gap-1 h-7 pl-2 pr-1 rounded-ctl border border-line bg-structure-2 text-ink">
                  <span>{chip.label}</span>
                  {chip.kind === "number" && (
                    <input
                      type="number"
                      defaultValue={chip.value}
                      step={chip.field === "score_min" || chip.field === "score_max" ? 0.05 : 1}
                      onBlur={(e) => handleNumber(chip, e.target.value)}
                      aria-label={`Sửa ${chip.label}`}
                      className="w-16 h-5 px-1 rounded border border-line bg-surface font-mono"
                    />
                  )}
                  <button type="button" aria-label={`Bỏ ${chip.label}`} onClick={() => editFilter(removeChip(filter, chip))}
                    className="p-0.5 rounded text-muted hover:text-ink">
                    <X className="w-3 h-3" />
                  </button>
                </span>
              ))}
            </div>
            {numberError && <div className="text-bad">{numberError}</div>}
            <p className="text-muted">{translation.explanation}</p>
            <div className="flex items-center gap-2">
              <button type="button" onClick={handleApply} disabled={busy || numberError !== null}
                className="h-8 px-3 rounded-ctl border border-accent bg-surface text-ink font-semibold hover:bg-accent-soft disabled:opacity-50">
                Áp dụng bộ lọc
              </button>
              {isEmptyFilter(filter) && <span className="text-warn">Bộ lọc rỗng sẽ trả mọi alert.</span>}
            </div>
          </div>
        )}
      </div>

      {results && (
        <div className="mt-[3px]">
          <AlertTable
            alerts={results.items}
            policyVersion={policyVersion}
            total={results.total}
            onLoadMore={handleLoadMore}
            isLoadingMore={loadingMore}
            onViewFlow={onViewFlow}
            onViewBrief={onViewBrief}
            onAction={onAction}
          />
        </div>
      )}
    </div>
  );
};
