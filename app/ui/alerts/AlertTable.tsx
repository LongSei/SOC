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

  // Thứ hạng tính từ thứ tự API (priority rồi score giảm dần) trước khi lọc.
  const rankMap = new Map(alerts.map((a, idx) => [a.alert_id, idx + 1]));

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
              Hiển thị <span className="font-mono font-semibold text-ink">{filtered.length}</span> / {alerts.length} cảnh báo đã tải
            </div>
            {truncated && (
              <div data-testid="alert-truncation" className="text-warn font-semibold">
                {truncated} (bộ lọc chỉ áp dụng trên alert đã tải)
              </div>
            )}
          </div>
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
              {filtered.length > 0 ? (
                filtered.map((alert, index) => {
                  const rank = rankMap.get(alert.alert_id) ?? index + 1;
                  const prevRank = index > 0 ? (rankMap.get(filtered[index - 1].alert_id) ?? index) : 0;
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
