import React, { useState } from "react";
import { AlertRow } from "./AlertRow";
import { Filter, Search } from "lucide-react";
import type { Alert } from "../types";
import { isBinaryReview, REVIEW_REQUIRED_LABEL, SCORE_HINT } from "./policyDisplay";
import { truncationLabel } from "./paging";

interface AlertTableProps {
  alerts: Alert[];
  policyVersion?: string;
  // Tổng số alert theo backend (X-Total-Count); null nếu chưa biết.
  total: number | null;
  onLoadMore: () => void;
  isLoadingMore: boolean;
  onViewFlow: (alert: Alert) => void;
  onViewBrief: (alert: Alert) => void;
  onAction: (alert: Alert, action: "acknowledge" | "escalate" | "false_positive" | "close") => void;
}

export const AlertTable: React.FC<AlertTableProps> = ({
  alerts,
  policyVersion,
  total,
  onLoadMore,
  isLoadingMore,
  onViewFlow,
  onViewBrief,
  onAction,
}) => {
  // binary-review: chỉ có gắn cờ cần xem xét (Medium) và Unscored; High/Critical/Low chưa bật.
  const binaryReview = isBinaryReview(policyVersion) || alerts.some((a) => isBinaryReview(a.policy_version));
  const truncated = truncationLabel(alerts.length, total);
  const [searchTerm, setSearchTerm] = useState("");
  const [priorityFilter, setPriorityFilter] = useState<string>("ALL");
  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [showBeyondTop50, setShowBeyondTop50] = useState(false);

  // Thứ hạng tính từ thứ tự API (priority rồi score giảm dần) trước khi lọc.
  const rankMap = new Map(alerts.map((a, idx) => [a.alert_id, idx + 1]));
  const priorityCounts = alerts.reduce<Record<string, number>>((acc, a) => {
    acc[a.priority] = (acc[a.priority] || 0) + 1;
    return acc;
  }, {});

  const filtered = alerts.filter((a) => {
    if (priorityFilter !== "ALL" && a.priority !== priorityFilter) return false;
    if (statusFilter !== "ALL" && a.case_status !== statusFilter) return false;
    if (searchTerm) {
      const q = searchTerm.toLowerCase();
      return (
        a.alert_id.toLowerCase().includes(q) ||
        a.event_id.toLowerCase().includes(q) ||
        a.run_id.toLowerCase().includes(q)
      );
    }
    return true;
  });

  const isUnfiltered = priorityFilter === "ALL" && statusFilter === "ALL" && !searchTerm;
  const hiddenBeyondTop50 = isUnfiltered && !showBeyondTop50 && filtered.length > 50 ? filtered.length - 50 : 0;
  const visibleRows = hiddenBeyondTop50 > 0 ? filtered.slice(0, 50) : filtered;
  const priorityPills: Array<{ key: string; label: string; activeCls: string }> = [
    { key: "ALL", label: "Tất cả", activeCls: "bg-ink text-white border-ink" },
    { key: "Critical", label: "Critical", activeCls: "bg-bad-bg text-bad border-bad-bd" },
    { key: "High", label: "High", activeCls: "bg-warn-bg text-warn border-warn-bd" },
    { key: "Medium", label: "Medium", activeCls: "bg-amber-50 text-amber-800 border-amber-300" },
    { key: "Low", label: "Low", activeCls: "bg-structure text-ink border-line" },
    { key: "Unscored", label: "Unscored", activeCls: "bg-rose-50 text-rose-700 border-rose-300" },
  ];

  return (
    <div className="rounded-card border border-line bg-structure p-[3px] shadow-card">
      <div className="rounded-inner border border-line bg-surface overflow-hidden">
        {/* Table Toolbar */}
        <div className="p-3 border-b border-line bg-surface flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-muted absolute left-2.5 top-2.5" />
              <input
                type="text"
                placeholder="Tìm Alert ID, Event ID..."
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                className="pl-8 pr-3 h-8 rounded-ctl border border-line bg-surface text-xs text-ink placeholder-muted focus:outline-none focus:border-accent w-48 sm:w-64"
              />
            </div>

            <div className="flex items-center gap-1.5">
              <Filter className="w-3.5 h-3.5 text-muted" />
              <select
                value={priorityFilter}
                onChange={(e) => setPriorityFilter(e.target.value)}
                className="h-8 px-2.5 rounded-ctl border border-line bg-surface text-xs text-ink focus:outline-none focus:border-accent"
              >
                <option value="ALL">Mọi Priority</option>
                {binaryReview ? (
                  <option value="Medium">{REVIEW_REQUIRED_LABEL} (Medium)</option>
                ) : (
                  <>
                    <option value="Critical">Critical</option>
                    <option value="High">High</option>
                    <option value="Medium">Medium</option>
                    <option value="Low">Low</option>
                  </>
                )}
                <option value="Unscored">Unscored</option>
              </select>

              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="h-8 px-2.5 rounded-ctl border border-line bg-surface text-xs text-ink focus:outline-none focus:border-accent"
              >
                <option value="ALL">Mọi Case Status</option>
                <option value="open">Open</option>
                <option value="acknowledged">Acknowledged</option>
                <option value="investigating">Investigating</option>
                <option value="escalated">Escalated</option>
                <option value="false_positive">False Positive</option>
                <option value="closed">Closed</option>
              </select>
            </div>
          </div>

          <div className="text-xs text-muted text-right">
            <div>
              Hiển thị <span className="font-mono font-semibold text-ink">{visibleRows.length}</span> / {alerts.length} cảnh báo đã tải
            </div>
            {truncated && (
              <div data-testid="alert-truncation" className="text-warn font-semibold">
                {truncated} (bộ lọc chỉ áp dụng trên alert đã tải)
              </div>
            )}
          </div>
        </div>

        {/* Priority Quick-Filter Pills + ML Note */}
        <div className="px-3 py-2 border-b border-line bg-structure-2/30 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            {priorityPills.map((p) => {
              const count = p.key === "ALL" ? alerts.length : (priorityCounts[p.key] ?? 0);
              const active = priorityFilter === p.key;
              return (
                <button
                  key={p.key}
                  type="button"
                  onClick={() => setPriorityFilter(p.key)}
                  className={`px-2.5 py-1 rounded-ctl text-[11px] font-medium border transition ${
                    active
                      ? `${p.activeCls} font-semibold shadow-sm`
                      : "bg-surface text-muted border-line hover:text-ink"
                  }`}
                >
                  {p.label} <span className="font-mono ml-0.5">({count})</span>
                </button>
              );
            })}
          </div>
          <span className="text-[11px] text-muted">
            Score dùng để xếp hạng (không phải xác suất tuyệt đối); ưu tiên Top 50.
          </span>
        </div>

        {/* Table Body */}
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-structure text-structure-ink text-[11px] font-semibold uppercase tracking-[0.06em] border-b border-line">
              <tr>
                <th className="py-2.5 px-3">#</th>
                <th className="py-2.5 px-3.5">Alert ID</th>
                <th className="py-2.5 px-3.5">Event / Run</th>
                <th className="py-2.5 px-3.5">Priority</th>
                <th className="py-2.5 px-3.5" title={SCORE_HINT}>ML Score</th>
                <th className="py-2.5 px-3.5">Case Status</th>
                <th className="py-2.5 px-3.5">Incident Brief</th>
                <th className="py-2.5 px-3.5 text-right">Thao Tác Triage</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {visibleRows.length > 0 ? (
                visibleRows.map((alert, index) => {
                  const rank = rankMap.get(alert.alert_id) ?? index + 1;
                  const prevRank = index > 0 ? (rankMap.get(visibleRows[index - 1].alert_id) ?? index) : 0;
                  const showTop50Divider = index > 0 && prevRank <= 50 && rank > 50;
                  return (
                    <React.Fragment key={alert.alert_id}>
                      {showTop50Divider ? (
                        <tr className="bg-accent-soft/40 border-y border-accent/30">
                          <td colSpan={8} className="py-1.5 px-3.5 text-center text-[11px] font-semibold text-accent">
                            Trên đây: 50 alert analyst xem trong ngày (K = 50)
                          </td>
                        </tr>
                      ) : null}
                      <AlertRow
                        rank={rank}
                        alert={alert}
                        onViewFlow={onViewFlow}
                        onViewBrief={onViewBrief}
                        onAction={onAction}
                      />
                    </React.Fragment>
                  );
                })
              ) : (
                <tr>
                  <td colSpan={8} className="py-10 text-center text-muted">
                    Không có cảnh báo nào phù hợp với bộ lọc hiện tại.
                  </td>
                </tr>
              )}
              {hiddenBeyondTop50 > 0 ? (
                <tr className="bg-accent-soft/30 border-t border-accent/30">
                  <td colSpan={8} className="py-2 px-3.5 text-center">
                    <button
                      type="button"
                      onClick={() => setShowBeyondTop50(true)}
                      className="text-xs font-semibold text-accent hover:underline"
                    >
                      Trên đây: 50 alert analyst xem trong ngày (K = 50) — Xem thêm {hiddenBeyondTop50} alert khác
                    </button>
                  </td>
                </tr>
              ) : isUnfiltered && showBeyondTop50 && filtered.length > 50 ? (
                <tr className="bg-structure/50 border-t border-line">
                  <td colSpan={8} className="py-2 px-3.5 text-center">
                    <button
                      type="button"
                      onClick={() => setShowBeyondTop50(false)}
                      className="text-xs font-medium text-muted hover:text-ink hover:underline"
                    >
                      Thu gọn về Top 50 (K = 50)
                    </button>
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>

        {truncated && (
          <div className="p-3 border-t border-line flex items-center justify-between text-xs text-muted">
            <span>{truncated}</span>
            <button
              type="button"
              onClick={onLoadMore}
              disabled={isLoadingMore}
              className="h-8 px-3 rounded-ctl border border-line bg-surface text-ink font-semibold hover:border-accent disabled:opacity-50"
            >
              {isLoadingMore ? "Đang tải..." : "Tải thêm"}
            </button>
          </div>
        )}
      </div>
    </div>
  );
};
