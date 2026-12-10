import React, { useEffect, useState } from "react";
import { RefreshCw, Search, ChevronDown, ChevronRight, FileText } from "lucide-react";
import { fetchRuns, fetchRunEvents } from "../api";
import { PriorityBadge } from "../alerts/PriorityBadge";
import type { RunEventItem, RunSummary } from "../types";

interface RunEventsPanelProps {
  onOpenBriefByAlertId: (alertId: string) => void;
}

const STATE_BADGE: Record<string, { label: string; cls: string }> = {
  brief_ready: { label: "Brief Ready", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  brief_pending: { label: "Brief Pending", cls: "bg-amber-50 text-amber-700 border-amber-200" },
  brief_failed: { label: "Brief Failed", cls: "bg-red-50 text-red-700 border-red-200" },
  brief_not_requested: { label: "No Brief", cls: "bg-slate-50 text-slate-700 border-slate-200" },
  not_flagged: { label: "Not Flagged", cls: "bg-sky-50 text-sky-700 border-sky-200" },
  unscored: { label: "Unscored", cls: "bg-rose-50 text-rose-700 border-rose-200" },
  processing: { label: "Processing", cls: "bg-slate-100 text-slate-600 border-slate-200" },
};

export function RunEventsPanel({ onOpenBriefByAlertId }: RunEventsPanelProps) {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string>("");
  const [customRunId, setCustomRunId] = useState<string>("");
  const [events, setEvents] = useState<RunEventItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [stateFilter, setStateFilter] = useState<string>("ALL");
  const [searchEvent, setSearchEvent] = useState<string>("");
  const [expandedEventId, setExpandedEventId] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const loadRuns = async () => {
    try {
      const list = await fetchRuns(50);
      setRuns(list);
      if (!selectedRunId && list.length > 0) {
        setSelectedRunId(list[0].run_id);
        setCustomRunId(list[0].run_id);
      }
    } catch (err) {
      console.error("Failed to fetch runs:", err);
    }
  };

  const loadEvents = async (runId: string, cursor: string | null = null, append = false) => {
    if (!runId.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetchRunEvents(runId.trim(), { limit: 100, cursor });
      setEvents((prev) => (append ? [...prev, ...res.items] : res.items));
      setNextCursor(res.next_cursor);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Lỗi tải danh sách event");
      if (!append) setEvents([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadRuns();
  }, []);

  useEffect(() => {
    if (selectedRunId) {
      setExpandedEventId(null);
      loadEvents(selectedRunId, null, false);
    }
  }, [selectedRunId]);

  const filteredEvents = events.filter((ev) => {
    if (stateFilter !== "ALL" && ev.state !== stateFilter) return false;
    if (searchEvent && !ev.event_id.toLowerCase().includes(searchEvent.toLowerCase())) return false;
    return true;
  });

  const summary = events.reduce(
    (acc, ev) => {
      acc.total += 1;
      if (ev.alert_id) acc.alerts += 1;
      if (ev.state === "not_flagged") acc.notFlagged += 1;
      if (ev.state === "unscored") acc.unscored += 1;
      if (ev.state === "brief_failed") acc.briefFailed += 1;
      return acc;
    },
    { total: 0, alerts: 0, notFlagged: 0, unscored: 0, briefFailed: 0 }
  );

  const handleApplyCustomRun = (e: React.FormEvent) => {
    e.preventDefault();
    if (!customRunId.trim()) return;
    setSelectedRunId(customRunId.trim());
  };

  return (
    <div className="space-y-4">
      {/* Run selector & summary */}
      <div className="bg-surface border border-line rounded-xl p-4 shadow-sm space-y-4">
        <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-3">
          <div className="flex flex-col sm:flex-row gap-3 flex-1">
            <div className="flex-1 max-w-md">
              <label className="block text-xs font-medium text-muted mb-1">Chọn Run ID đã ingest</label>
              <select
                value={runs.some((r) => r.run_id === selectedRunId) ? selectedRunId : ""}
                onChange={(e) => {
                  setSelectedRunId(e.target.value);
                  setCustomRunId(e.target.value);
                }}
                className="w-full px-3 py-2 bg-page border border-line rounded-lg text-sm text-ink focus:outline-none focus:ring-2 focus:ring-blue-500/30"
              >
                {runs.length === 0 && <option value="">Chưa có run nào</option>}
                {runs.map((r) => (
                  <option key={r.run_id} value={r.run_id}>
                    {r.run_id} ({r.total_events} events • {r.alert_count} alerts
                    {r.unscored_count > 0 ? ` • ${r.unscored_count} unscored` : ""})
                  </option>
                ))}
              </select>
            </div>

            <form onSubmit={handleApplyCustomRun} className="flex items-end gap-2">
              <div>
                <label className="block text-xs font-medium text-muted mb-1">Hoặc nhập Run ID</label>
                <input
                  type="text"
                  value={customRunId}
                  onChange={(e) => setCustomRunId(e.target.value)}
                  placeholder="vd: demo-run-ui"
                  className="px-3 py-2 bg-page border border-line rounded-lg text-sm text-ink w-48 focus:outline-none focus:ring-2 focus:ring-blue-500/30"
                />
              </div>
              <button
                type="submit"
                className="px-3 py-2 text-sm font-medium bg-ink text-white rounded-lg hover:opacity-90"
              >
                Xem Run
              </button>
            </form>
          </div>

          <button
            type="button"
            onClick={() => {
              loadRuns();
              if (selectedRunId) loadEvents(selectedRunId, null, false);
            }}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-medium border border-line rounded-lg bg-page hover:bg-slate-100 disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            Tải lại
          </button>
        </div>

        {/* Summary pills */}
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 text-xs">
          <div className="bg-page border border-line rounded-lg px-3 py-2">
            <span className="text-muted block">Events đã tải</span>
            <span className="text-base font-bold text-ink">{summary.total}</span>
          </div>
          <div className="bg-page border border-line rounded-lg px-3 py-2">
            <span className="text-muted block">Tạo Alert</span>
            <span className="text-base font-bold text-ink">{summary.alerts}</span>
          </div>
          <div className="bg-page border border-line rounded-lg px-3 py-2">
            <span className="text-muted block">Not Flagged</span>
            <span className="text-base font-bold text-sky-700">{summary.notFlagged}</span>
          </div>
          <div className="bg-page border border-line rounded-lg px-3 py-2">
            <span className="text-muted block">Unscored</span>
            <span className="text-base font-bold text-rose-700">{summary.unscored}</span>
          </div>
          <div className="bg-page border border-line rounded-lg px-3 py-2">
            <span className="text-muted block">Brief Failed</span>
            <span className="text-base font-bold text-red-700">{summary.briefFailed}</span>
          </div>
        </div>
      </div>

      {/* Events table */}
      <div className="bg-surface border border-line rounded-xl shadow-sm overflow-hidden">
        <div className="p-4 border-b border-line flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="relative flex-1 max-w-xs">
            <Search className="w-4 h-4 text-muted absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={searchEvent}
              onChange={(e) => setSearchEvent(e.target.value)}
              placeholder="Lọc theo event_id..."
              className="w-full pl-9 pr-3 py-1.5 bg-page border border-line rounded-lg text-sm text-ink"
            />
          </div>
          <select
            value={stateFilter}
            onChange={(e) => setStateFilter(e.target.value)}
            className="px-3 py-1.5 bg-page border border-line rounded-lg text-xs font-medium text-ink"
          >
            <option value="ALL">Tất cả trạng thái</option>
            <option value="brief_ready">Brief Ready</option>
            <option value="brief_pending">Brief Pending</option>
            <option value="brief_failed">Brief Failed</option>
            <option value="not_flagged">Not Flagged</option>
            <option value="unscored">Unscored</option>
            <option value="processing">Processing</option>
          </select>
        </div>

        {error && <div className="p-4 text-sm text-red-600 bg-red-50">{error}</div>}

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-line bg-page/60 text-xs font-semibold text-muted uppercase tracking-wider">
                <th className="py-3 px-4">#</th>
                <th className="py-3 px-4">Event ID</th>
                <th className="py-3 px-4">Thời gian nhận</th>
                <th className="py-3 px-4">Trạng thái</th>
                <th className="py-3 px-4">ML Score / Binary</th>
                <th className="py-3 px-4">Priority</th>
                <th className="py-3 px-4">Alert</th>
                <th className="py-3 px-4 text-right">Features</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line text-sm">
              {filteredEvents.length === 0 ? (
                <tr>
                  <td colSpan={8} className="py-10 text-center text-muted">
                    {loading
                      ? "Đang tải danh sách event..."
                      : selectedRunId
                        ? `Không có event nào khớp cho run "${selectedRunId}".`
                        : "Chọn một Run ID để xem các event."}
                  </td>
                </tr>
              ) : (
                filteredEvents.map((ev, idx) => {
                  const badge = STATE_BADGE[ev.state] ?? {
                    label: ev.state,
                    cls: "bg-slate-50 text-slate-700 border-slate-200",
                  };
                  const isExpanded = expandedEventId === ev.event_id;
                  return (
                    <React.Fragment key={ev.event_id}>
                      <tr className="hover:bg-page/40">
                        <td className="py-2.5 px-4 font-mono text-xs text-muted">{idx + 1}</td>
                        <td className="py-2.5 px-4 font-mono text-xs font-medium text-ink">{ev.event_id}</td>
                        <td className="py-2.5 px-4 text-xs text-muted whitespace-nowrap">
                          {new Date(ev.received_at_ms).toLocaleString("vi-VN")}
                        </td>
                        <td className="py-2.5 px-4">
                          <span className={`inline-block px-2 py-0.5 text-xs font-medium rounded-full border ${badge.cls}`}>
                            {badge.label}
                          </span>
                        </td>
                        <td className="py-2.5 px-4 font-mono text-xs">
                          {ev.prediction ? (
                            ev.prediction.status === "success" && ev.prediction.score !== null ? (
                              <span>
                                {ev.prediction.score.toFixed(4)} (bin={ev.prediction.binary_prediction})
                              </span>
                            ) : (
                              <span className="text-rose-700">
                                {ev.prediction.error_code || ev.prediction.status}
                              </span>
                            )
                          ) : (
                            <span className="text-muted">N/A</span>
                          )}
                        </td>
                        <td className="py-2.5 px-4">
                          {ev.priority ? (
                            <PriorityBadge priority={ev.priority} />
                          ) : (
                            <span className="text-xs text-muted">-</span>
                          )}
                        </td>
                        <td className="py-2.5 px-4">
                          {ev.alert_id ? (
                            <button
                              type="button"
                              onClick={() => onOpenBriefByAlertId(ev.alert_id!)}
                              className="inline-flex items-center gap-1 text-xs font-mono text-blue-700 hover:underline"
                            >
                              <FileText className="w-3.5 h-3.5" />
                              {ev.alert_id}
                            </button>
                          ) : (
                            <span className="text-xs text-muted">-</span>
                          )}
                        </td>
                        <td className="py-2.5 px-4 text-right">
                          <button
                            type="button"
                            onClick={() => setExpandedEventId(isExpanded ? null : ev.event_id)}
                            className="inline-flex items-center gap-1 px-2 py-1 text-xs border border-line rounded hover:bg-page"
                          >
                            {isExpanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                            JSON
                          </button>
                        </td>
                      </tr>
                      {isExpanded && (
                        <tr className="bg-page/70">
                          <td colSpan={8} className="px-4 py-3">
                            <pre className="text-xs font-mono text-ink overflow-x-auto max-h-48 whitespace-pre-wrap">
                              {JSON.stringify(ev.features, null, 2)}
                            </pre>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {nextCursor && (
          <div className="p-3 border-t border-line text-center">
            <button
              type="button"
              onClick={() => loadEvents(selectedRunId, nextCursor, true)}
              disabled={loading}
              className="px-4 py-1.5 text-xs font-medium border border-line rounded-lg bg-page hover:bg-slate-100 disabled:opacity-50"
            >
              {loading ? "Đang tải..." : "Tải thêm events"}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
