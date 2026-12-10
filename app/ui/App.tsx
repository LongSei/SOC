import React, { useState, useEffect } from "react";
import { Layout } from "./shell/Layout";
import { Header } from "./shell/Header";
import { StatCards } from "./shell/StatCards";
import { AlertTable } from "./alerts/AlertTable";
import { FlowDetailsModal } from "./alerts/FlowDetailsModal";
import { BriefFailedNotice } from "./alerts/BriefFailedNotice";
import { ActionDialog } from "./actions/ActionDialog";
import { IncidentBrief } from "./brief/IncidentBrief";
import { LoginPanel } from "./shell/LoginPanel";
import {
  AuthRequiredError,
  fetchSession,
  login,
  logout,
  fetchAlerts,
  fetchHealth,
  fetchAlertBrief,
  submitAnalystAction,
  sendSimulatedEvent,
} from "./api";
import type { SessionInfo } from "./api";
import type { Alert, BriefResult, SystemHealth } from "./types";

export function App() {
  const [alerts, setAlerts] = useState<Alert[]>([]);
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

  const loadData = async () => {
    try {
      const [alertsData, healthData] = await Promise.all([
        fetchAlerts({ limit: 200 }),
        fetchHealth().catch(() => null),
      ]);
      setAlerts(alertsData);
      if (healthData) setHealth(healthData);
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

  if (session === undefined) {
    return <div className="min-h-screen bg-page" />;
  }
  if (session === null) {
    return <LoginPanel onLogin={handleLogin} />;
  }
  const canAct = session.roles.includes("analyst");

  return (
    <div className="min-h-screen bg-page text-ink font-sans">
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
        <StatCards alerts={alerts} policyVersion={health?.policy_mode ?? health?.policy_version} />
        <AlertTable
          alerts={alerts}
          policyVersion={health?.policy_mode ?? health?.policy_version}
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
        alert={briefAlert}
        onClose={() => {
          setBriefAlert(null);
          setBriefData(null);
        }}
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
    </div>
  );
}
export default App;
