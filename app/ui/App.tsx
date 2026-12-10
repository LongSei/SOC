import React, { useState, useEffect } from "react";
import { Layout } from "./shell/Layout";
import { Header } from "./shell/Header";
import { StatCards } from "./shell/StatCards";
import { AlertTable } from "./alerts/AlertTable";
import { FlowDetailsModal } from "./alerts/FlowDetailsModal";
import { ActionDialog } from "./actions/ActionDialog";
import { IncidentBrief } from "./brief/IncidentBrief";
import { LoginPanel } from "./shell/LoginPanel";
import { RunEventsPanel } from "./runs/RunEventsPanel";
import { MonitoringPanel } from "./monitoring/MonitoringPanel";
import {
  AuthRequiredError,
  fetchSession,
  login,
  logout,
  fetchAlerts,
  fetchAlert,
  fetchHealth,
  fetchReady,
  fetchMetrics,
  fetchAlertBrief,
  submitAnalystAction,
  sendSimulatedEvent,
} from "./api";
import type { SessionInfo } from "./api";
import type { Alert, BriefResult, MetricsSnapshot, ReadinessStatus, SystemHealth } from "./types";

export function App() {
  const [alerts, setAlerts] = useState<Alert[]>([]);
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

  const loadData = async () => {
    try {
      const [alertsData, healthData, readyData, metricsData] = await Promise.all([
        fetchAlerts({ limit: 200 }),
        fetchHealth().catch(() => null),
        fetchReady().catch(() => null),
        fetchMetrics().catch(() => null),
      ]);
      setAlerts(alertsData);
      if (healthData) setHealth(healthData);
      if (readyData) setReady(readyData);
      if (metricsData) setMetrics(metricsData);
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
    loadData();
    const timer = setInterval(loadData, 5000);
    return () => clearInterval(timer);
  }, [session]);

  const handleLogin = async (token: string) => {
    setSession(await login(token));
  };

  const handleLogout = async () => {
    await logout();
    setAlerts([]);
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
    const existing = alerts.find((a) => a.alert_id === alertId);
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
            <StatCards alerts={alerts} ready={ready} metrics={metrics} />
            <AlertTable
              alerts={alerts}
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
      />
    </div>
  );
}
export default App;
