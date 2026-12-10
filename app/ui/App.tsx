import React, { useState, useEffect, useRef } from "react";
import { Layout } from "./shell/Layout";
import { Header } from "./shell/Header";
import { StatCards } from "./shell/StatCards";
import { AlertTable } from "./alerts/AlertTable";
import { FlowDetailsModal } from "./alerts/FlowDetailsModal";
import { BriefFailedNotice } from "./alerts/BriefFailedNotice";
import { ActionDialog } from "./actions/ActionDialog";
import { IncidentBrief } from "./brief/IncidentBrief";
import { LoginPanel } from "./shell/LoginPanel";
import { RunEventsPanel } from "./runs/RunEventsPanel";
import { MonitoringPanel } from "./monitoring/MonitoringPanel";
import { BriefFailureToasts } from "./shell/BriefFailureToasts";
import {
  BRIEF_TOAST_CONFIG,
  EMPTY_TOAST_STATE,
  addFailures,
  addInitialSummary,
  detectFailedTransitions,
  dismissToast,
  expireToast,
  type BriefStatusSnapshot,
  type BriefToastState,
} from "./shell/briefToastModel";
import {
  AuthRequiredError,
  fetchSession,
  login,
  logout,
  fetchAlert,
  fetchAlertsPage,
  fetchAlertCounts,
  fetchHealth,
  fetchReady,
  fetchMetrics,
  fetchAlertBrief,
  submitAnalystAction,
  sendSimulatedEvent,
} from "./api";
import type { AlertCounts, SessionInfo } from "./api";
import { ALERT_PAGE_SIZE, loadAlertWindow } from "./alerts/paging";
import type { Alert, BriefResult, MetricsSnapshot, ReadinessStatus, SystemHealth } from "./types";

export function App() {
  const [alerts, setAlerts] = useState<Alert[]>([]);
  // Tổng số alert theo backend (X-Total-Count) và số đếm cho thẻ; null khi chưa có.
  const [alertTotal, setAlertTotal] = useState<number | null>(null);
  const [alertCounts, setAlertCounts] = useState<AlertCounts | null>(null);
  // Số alert muốn tải (tăng theo "Tải thêm"); ref để vòng poll 5 s đọc giá trị mới nhất.
  const wantedRef = useRef(ALERT_PAGE_SIZE);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [ready, setReady] = useState<ReadinessStatus | null>(null);
  const [metrics, setMetrics] = useState<MetricsSnapshot | null>(null);
  const [selectedFlowAlert, setSelectedFlowAlert] = useState<Alert | null>(null);

  // Action Dialog State
  const [actionAlert, setActionAlert] = useState<Alert | null>(null);
  const [actionType, setActionType] = useState<
    "acknowledge" | "escalate" | "false_positive" | "close" | null
  >(null);

  // Brief Modal State
  const [briefAlert, setBriefAlert] = useState<Alert | null>(null);
  const [briefData, setBriefData] = useState<BriefResult | null>(null);
  const [isLoadingBrief, setIsLoadingBrief] = useState(false);

  const [isSimulating, setIsSimulating] = useState(false);
  const [activeTab, setActiveTab] = useState<"alerts" | "runs" | "monitoring">("alerts");
  // undefined: đang kiểm tra phiên; null: cần đăng nhập.
  const [session, setSession] = useState<SessionInfo | null | undefined>(undefined);

  // Toast brief lỗi: so brief_status giữa các lần polling. Chỉ đọc; không retry, không đổi alert.
  const [toastState, setToastState] = useState<BriefToastState>(EMPTY_TOAST_STATE);
  const briefSnapshot = useRef<BriefStatusSnapshot | null>(null);
  const alertsRef = useRef<Alert[]>([]);

  const notifyBriefFailures = async (alertsData: Alert[]) => {
    const change = detectFailedTransitions(briefSnapshot.current, alertsData);
    briefSnapshot.current = change.snapshot;
    if (change.initialFailed !== null) {
      const count = change.initialFailed;
      setToastState((state) => addInitialSummary(state, count, Date.now()));
      return;
    }
    if (change.newlyFailed.length === 0) return;
    // Mã lỗi lấy từ BriefResult (chỉ đọc). Giới hạn số lần gọi; quá ngưỡng thì toast gộp không cần mã.
    const lookup = change.newlyFailed.slice(0, BRIEF_TOAST_CONFIG.burstThreshold);
    const codes = await Promise.all(
      lookup.map((id) => fetchAlertBrief(id).then((b) => b?.error_code ?? null).catch(() => null))
    );
    const failures = change.newlyFailed.map((alertId, i) => ({ alertId, errorCode: codes[i] ?? null }));
    setToastState((state) => addFailures(state, failures, Date.now()));
  };

  const loadData = async () => {
    try {
      const [page, counts, healthData, readyData, metricsData] = await Promise.all([
        loadAlertWindow(
          (offset, limit) => fetchAlertsPage({ offset, limit }),
          wantedRef.current
        ),
        fetchAlertCounts().catch(() => null),
        fetchHealth().catch(() => null),
        fetchReady().catch(() => null),
        fetchMetrics().catch(() => null),
      ]);
      const alertsData = page.items;
      setAlerts(alertsData);
      alertsRef.current = alertsData;
      setAlertTotal(page.total);
      setAlertCounts(counts);
      if (healthData) setHealth(healthData);
      if (readyData) setReady(readyData);
      if (metricsData) setMetrics(metricsData);
      notifyBriefFailures(alertsData).catch((err) => console.error("Error checking brief failures:", err));
    } catch (err) {
      if (err instanceof AuthRequiredError) {
        setSession(null);
        return;
      }
      console.error("Error loading dashboard data:", err);
    }
  };

  useEffect(() => {
    fetchSession()
      .then(setSession)
      .catch(() => setSession(null));
  }, []);

  useEffect(() => {
    if (!session) return;
    // Phiên mới: lần tải đầu chỉ hiện toast tổng cho alert đã failed sẵn.
    briefSnapshot.current = null;
    setToastState(EMPTY_TOAST_STATE);
    loadData();
    const timer = setInterval(loadData, 5000);
    return () => clearInterval(timer);
  }, [session]);

  const handleLogin = async (token: string) => {
    setSession(await login(token));
  };

  const handleLoadMore = async () => {
    wantedRef.current += ALERT_PAGE_SIZE;
    setIsLoadingMore(true);
    try {
      await loadData();
    } finally {
      setIsLoadingMore(false);
    }
  };

  const handleLogout = async () => {
    await logout();
    setAlerts([]);
    setAlertTotal(null);
    setAlertCounts(null);
    wantedRef.current = ALERT_PAGE_SIZE;
    setSession(null);
  };

  const handleSimulate = async () => {
    setIsSimulating(true);
    try {
      await sendSimulatedEvent();
      await loadData();
    } catch (err) {
      alert("Lỗi khi gửi sự kiện mô phỏng!");
    } finally {
      setIsSimulating(false);
    }
  };

  const handleOpenAction = (
    alert: Alert,
    type: "acknowledge" | "escalate" | "false_positive" | "close"
  ) => {
    setActionAlert(alert);
    setActionType(type);
  };

  const handleActionSubmit = async (
    alertId: string,
    action: "acknowledge" | "escalate" | "false_positive" | "close",
    reason: string
  ) => {
    await submitAnalystAction(alertId, action, reason);
    await loadData();
  };

  const handleOpenBrief = async (alert: Alert) => {
    setBriefAlert(alert);
    setIsLoadingBrief(true);
    try {
      const data = await fetchAlertBrief(alert.alert_id);
      setBriefData(data);
    } catch (err) {
      console.error(err);
      setBriefData(null);
    } finally {
      setIsLoadingBrief(false);
    }
  };

  const handleOpenBriefByAlertId = async (alertId: string) => {
    const existing = alertsRef.current.find((a) => a.alert_id === alertId) || alerts.find((a) => a.alert_id === alertId);
    if (existing) {
      await handleOpenBrief(existing);
      return;
    }
    try {
      const fetched = await fetchAlert(alertId);
      await handleOpenBrief(fetched);
    } catch (err) {
      console.error(err);
    }
  };

  const handleToastViewAlert = (alertId: string, toastId: string) => {
    setToastState((state) => dismissToast(state, toastId, Date.now()));
    const target = alertsRef.current.find((a) => a.alert_id === alertId);
    if (target) handleOpenBrief(target);
  };

  const closeBriefAndShowFlow = () => {
    const target = briefAlert;
    setBriefAlert(null);
    setBriefData(null);
    if (target) setSelectedFlowAlert(target);
  };
  // onShowFlow là prop tùy chọn của IncidentBrief ở PR #137 (vùng D). Truyền qua spread để branch này
  // vẫn build khi #137 chưa merge; sau khi merge, TypeScript kiểm kiểu prop như bình thường.
  const incidentBriefFlowProps = briefAlert ? { onShowFlow: closeBriefAndShowFlow } : {};
  if (session === undefined) {
    return <div className="min-h-screen bg-page" />;
  }
  if (session === null) {
    return <LoginPanel onLogin={handleLogin} />;
  }
  const canAct = session.roles.includes("analyst");
  const sessionLabel = `${session.user_id} (${canAct ? "analyst" : "reader"}${session.auth_mode === "dev-open" ? ", dev-open" : ""})`;

  return (
    <div className="min-h-screen bg-page text-ink font-sans">
      <Header
        health={health}
        ready={ready}
        sessionLabel={sessionLabel}
        onLogout={handleLogout}
        onRefresh={loadData}
        onSimulate={handleSimulate}
        isSimulating={isSimulating}
      />

      <Layout>
        <div className="flex items-center gap-2 mb-5 border-b border-line">
          <button
            type="button"
            onClick={() => setActiveTab("alerts")}
            className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px transition-colors ${
              activeTab === "alerts"
                ? "border-ink text-ink"
                : "border-transparent text-muted hover:text-ink"
            }`}
          >
            Alert Triage (Top 50)
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("runs")}
            className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px transition-colors ${
              activeTab === "runs"
                ? "border-ink text-ink"
                : "border-transparent text-muted hover:text-ink"
            }`}
          >
            Events theo Run ID
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("monitoring")}
            className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px transition-colors ${
              activeTab === "monitoring"
                ? "border-ink text-ink"
                : "border-transparent text-muted hover:text-ink"
            }`}
          >
            Giám sát Hệ thống
          </button>
        </div>

        {activeTab === "alerts" ? (
          <>
            <StatCards
              counts={alertCounts}
              alerts={alerts}
              ready={ready}
              metrics={metrics}
              policyVersion={health?.policy_mode ?? health?.policy_version}
            />
            <AlertTable
              alerts={alerts}
              policyVersion={health?.policy_mode ?? health?.policy_version}
              total={alertTotal}
              onLoadMore={handleLoadMore}
              isLoadingMore={isLoadingMore}
              onViewFlow={(alert) => setSelectedFlowAlert(alert)}
              onViewBrief={handleOpenBrief}
              onAction={(alert, type) => {
                if (!canAct) {
                  window.alert("Tài khoản reader không thực hiện action được.");
                  return;
                }
                handleOpenAction(alert, type);
              }}
            />
          </>
        ) : activeTab === "runs" ? (
          <RunEventsPanel onOpenBriefByAlertId={handleOpenBriefByAlertId} />
        ) : (
          <MonitoringPanel ready={ready} metrics={metrics} alerts={alerts} onRefreshParent={loadData} />
        )}
      </Layout>

      {/* Modals & Drawers */}
      <FlowDetailsModal
        alert={selectedFlowAlert}
        onClose={() => setSelectedFlowAlert(null)}
      />

      <ActionDialog
        alert={actionAlert}
        actionType={actionType}
        onClose={() => {
          setActionAlert(null);
          setActionType(null);
        }}
        onSubmit={handleActionSubmit}
      />

      <IncidentBrief
        brief={briefData}
        isLoading={isLoadingBrief}
        onClose={() => {
          setBriefAlert(null);
          setBriefData(null);
        }}
        {...incidentBriefFlowProps}
      />

      {/* Brief failed mà API không có BriefResult: vẫn mở panel, nêu trạng thái thật. */}
      <BriefFailedNotice
        alert={briefAlert?.brief_status === "failed" && !briefData && !isLoadingBrief ? briefAlert : null}
        onViewFlow={(alert) => {
          setBriefAlert(null);
          setSelectedFlowAlert(alert);
        }}
        onClose={() => setBriefAlert(null)}
      />

      <BriefFailureToasts
        toasts={toastState.toasts}
        onViewAlert={handleToastViewAlert}
        onDismiss={(id) => setToastState((state) => dismissToast(state, id, Date.now()))}
        onExpire={(id) => setToastState((state) => expireToast(state, id))}
      />
    </div>
  );
}
export default App;
