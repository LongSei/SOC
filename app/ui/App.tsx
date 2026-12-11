import React, { useState, useEffect, useLayoutEffect, useRef } from "react";
import { Layout } from "./shell/Layout";
import { Header } from "./shell/Header";
import { StatCards } from "./shell/StatCards";
import { AlertTable } from "./alerts/AlertTable";
import { FlowDetailsModal } from "./alerts/FlowDetailsModal";
import { BriefFailedNotice } from "./alerts/BriefFailedNotice";
import { ActionDialog } from "./actions/ActionDialog";
import { IncidentBrief } from "./brief/IncidentBrief";
import { LoginPanel } from "./shell/LoginPanel";
import { DegradedBanner } from "./shell/DegradedBanner";
import { BriefFailureToasts } from "./shell/BriefFailureToasts";
import {
  BRIEF_TOAST_CONFIG,
  EMPTY_TOAST_STATE,
  addFailures,
  addInitialSummary,
  backendPollMs,
  detectFailedTransitions,
  dismissToast,
  expireToast,
  initialFailedSummary,
  markViewError,
  nextPollMark,
  VIEW_ALERT_ERROR,
  type BriefStatusSnapshot,
  type BriefToastState,
} from "./shell/briefToastModel";
import {
  AuthRequiredError,
  fetchSession,
  login,
  logout,
  fetchAlertsPage,
  fetchAlertCounts,
  fetchAlert,
  fetchHealth,
  fetchAlertBrief,
  submitAnalystAction,
  sendSimulatedEvent,
} from "./api";
import type { AlertCounts, SessionInfo } from "./api";
import { ALERT_PAGE_SIZE, loadAlertWindow } from "./alerts/paging";
import type { Alert, BriefResult, SystemHealth } from "./types";

export function App() {
  const [alerts, setAlerts] = useState<Alert[]>([]);
  // Tổng số alert theo backend (X-Total-Count) và số đếm cho thẻ; null khi chưa có.
  const [alertTotal, setAlertTotal] = useState<number | null>(null);
  const [alertCounts, setAlertCounts] = useState<AlertCounts | null>(null);
  // Số alert muốn tải (tăng theo "Tải thêm"); ref để vòng poll 5 s đọc giá trị mới nhất.
  const wantedRef = useRef(ALERT_PAGE_SIZE);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [health, setHealth] = useState<SystemHealth | null>(null);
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
  // undefined: đang kiểm tra phiên; null: cần đăng nhập.
  const [session, setSession] = useState<SessionInfo | null | undefined>(undefined);

  // Toast brief lỗi: so brief_status giữa các lần polling. Chỉ đọc; không retry, không đổi alert.
  const [toastState, setToastState] = useState<BriefToastState>(EMPTY_TOAST_STATE);
  const briefSnapshot = useRef<BriefStatusSnapshot | null>(null);
  // Mốc thời gian theo đồng hồ backend (timestamp_ms của /api/v1/status) của lần polling trước: alert lần đầu
  // thấy đã failed chỉ bật toast khi được tạo sau mốc này, nên alert cũ hiện ra qua "Tải thêm" không bị coi là
  // vừa lỗi. Không trộn đồng hồ client với created_at_ms của backend.
  const lastPollMs = useRef<number | null>(null);
  const alertsRef = useRef<Alert[]>([]);
  // Vùng an toàn cuối trang bằng chiều cao chồng toast, để nút "Tải thêm" cuộn được lên trên toast.
  const [toastSafeArea, setToastSafeArea] = useState(0);
  const prevSafeArea = useRef(0);

  const notifyBriefFailures = async (alertsData: Alert[], counts: AlertCounts | null, pollMs: number | null) => {
    const sinceMs = lastPollMs.current;
    // Lần polling này không có mốc backend (status lỗi hoặc thiếu timestamp_ms): giữ nguyên mốc cũ.
    lastPollMs.current = nextPollMark(sinceMs, pollMs);
    const change = detectFailedTransitions(briefSnapshot.current, alertsData, { sinceMs });
    briefSnapshot.current = change.snapshot;
    if (change.initialFailed !== null) {
      // Số tổng theo backend (/alerts/count) khi có; không thì ghi rõ chỉ trong các alert đã tải.
      const summary = initialFailedSummary(change.initialFailed, counts ? counts.by_brief_status?.["failed"] ?? 0 : null);
      setToastState((state) => addInitialSummary(state, summary, Date.now()));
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
      const [page, counts, healthData] = await Promise.all([
        loadAlertWindow(
          (offset, limit) => fetchAlertsPage({ offset, limit }),
          wantedRef.current
        ),
        fetchAlertCounts().catch(() => null),
        fetchHealth().catch(() => null),
      ]);
      const alertsData = page.items;
      setAlerts(alertsData);
      alertsRef.current = alertsData;
      setAlertTotal(page.total);
      setAlertCounts(counts);
      if (healthData) setHealth(healthData);
      notifyBriefFailures(alertsData, counts, backendPollMs(healthData)).catch((err) => console.error("Error checking brief failures:", err));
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
    lastPollMs.current = null;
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

  const handleToastViewAlert = async (alertId: string, toastId: string) => {
    // Alert có thể đã rời cửa sổ đã tải (alert mới đẩy xuống trang sau): đọc lại đúng alert theo ID.
    let target = alertsRef.current.find((a) => a.alert_id === alertId) ?? null;
    if (!target) {
      try {
        target = await fetchAlert(alertId);
      } catch (err) {
        if (err instanceof AuthRequiredError) {
          setSession(null);
          return;
        }
        console.error("Error loading alert from toast:", err);
        // Giữ toast và báo ngắn trên toast, không đóng rồi im lặng.
        setToastState((state) => markViewError(state, toastId, VIEW_ALERT_ERROR, Date.now()));
        return;
      }
    }
    // Chỉ đóng toast khi đã có alert để mở.
    setToastState((state) => dismissToast(state, toastId, Date.now()));
    handleOpenBrief(target);
  };

  // Khi vùng an toàn tăng lúc người dùng đang ở cuối trang (ví dụ vừa cuộn tới nút "Tải thêm"),
  // cuộn thêm đúng phần tăng để nút vẫn nằm trên chồng toast.
  useLayoutEffect(() => {
    const delta = toastSafeArea - prevSafeArea.current;
    prevSafeArea.current = toastSafeArea;
    if (delta <= 0) return;
    const doc = document.documentElement;
    if (window.innerHeight + window.scrollY >= doc.scrollHeight - delta - 4) window.scrollBy(0, delta);
  }, [toastSafeArea]);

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

  return (
    <div className="min-h-screen bg-page text-ink font-sans">
      <DegradedBanner health={health?.detector_health} />
      <div className="flex justify-end items-center gap-3 px-6 pt-2 text-xs text-muted">
        <span>
          {session.user_id} ({canAct ? "analyst" : "reader"}
          {session.auth_mode === "dev-open" ? ", dev-open" : ""})
        </span>
        <button onClick={handleLogout} className="underline">
          Đăng xuất
        </button>
      </div>
      <Header
        health={health}
        onRefresh={loadData}
        onSimulate={handleSimulate}
        isSimulating={isSimulating}
      />

      <Layout>
        <StatCards
          counts={alertCounts}
          alerts={alerts}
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
        <div aria-hidden="true" data-testid="toast-safe-area" style={{ height: toastSafeArea }} />
      </Layout>

      {/* Modals & Drawers */}
      <FlowDetailsModal
        alert={selectedFlowAlert}
        onClose={() => setSelectedFlowAlert(null)}
        onAuthRequired={() => {
          // Như loadData: 401 thì về màn đăng nhập; đóng modal để sau đăng nhập không mở lại view cũ.
          setSelectedFlowAlert(null);
          setSession(null);
        }}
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
        onSafeAreaChange={setToastSafeArea}
      />
    </div>
  );
}
export default App;
